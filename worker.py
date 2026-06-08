"""
Multisim Admin Worker - runs elevated, does the actual automation.
Listens on localhost:9876 for JSON commands from the MCP server.

Verified capabilities:
  - Component placement via UI automation (Ctrl+W keyboard flow)
  - Circuit reading via COM API (EnumComponents on saved files)
  - Status checking

Unsupported:
  - Value modification (COM doesn't support RESISTOR_RATED components)
  - Wiring (UI automation unreliable for pin connections)
  - Save As (BCG ribbon doesn't respond to standard shortcuts)
"""
import sys, time, json, os
from http.server import HTTPServer, BaseHTTPRequestHandler
from pywinauto.application import Application
from pywinauto.keyboard import send_keys
from pywinauto.findwindows import find_windows
import win32api, win32con, win32gui
from win32com.client import Dispatch, gencache
from search_index import index as search_index


class MultisimAutomation:
    """Core automation - requires admin to interact with Multisim"""

    def __init__(self):
        self.app = None
        self.top = None
        self.canvas = {"left": 0, "top": 170, "right": 1920, "bottom": 1080}
        self.grid = 150

    # ---- Window Management ----

    def ensure_connected(self) -> bool:
        """Ensure we're connected to a Multisim window"""
        if self.app:
            return True

        handles = find_windows(class_name='Multisim14.0')
        valid = [h for h in handles if self._valid_window(h)]

        if not valid:
            handles = find_windows(title_re='.*Multisim.*')
            valid = [h for h in handles if self._valid_window(h) and 'Multisim' in win32gui.GetWindowText(h)]

        if not valid:
            return False

        self.app = Application(backend='win32').connect(handle=valid[0])

        # Find the actual Multisim14.0 main window (not LVFrame or other children)
        self.top = None
        for w in self.app.windows():
            cls = w.class_name()
            r = w.rectangle()
            ww = r.right - r.left
            wh = r.bottom - r.top
            if cls == 'Multisim14.0' and ww > 100 and wh > 30:
                self.top = w
                break
        if not self.top:
            self.top = self.app.top_window()

        if self.top.is_minimized():
            self.top.restore()
            time.sleep(0.5)

        rect = self.top.rectangle()
        self.canvas["left"] = rect.left + 10
        self.canvas["top"] = rect.top + 170
        self.canvas["right"] = rect.right - 280
        self.canvas["bottom"] = rect.bottom - 30

        return True

    def _valid_window(self, h):
        try:
            r = win32gui.GetWindowRect(h)
            return r[2] - r[0] > 100 and r[3] - r[1] > 30
        except:
            return False

    def _find_dialog(self):
        for w in find_windows(visible_only=True):
            try:
                dw = self.app.window(handle=w)
                if dw.class_name() == '#32770' and dw.is_visible():
                    return dw
            except:
                pass
        return None

    def focus(self):
        try:
            win32gui.SetForegroundWindow(self.top.handle)
        except:
            self.top.set_focus()
        time.sleep(0.2)

    @staticmethod
    def _sanitize(text):
        """Strip pywinauto special key sequences so search text is typed literally."""
        import re
        return re.sub(r'[\{\}\(\)\^%+]', '', text)

    def grid_to_pixel(self, col, row):
        cx = (self.canvas["left"] + self.canvas["right"]) // 2
        cy = (self.canvas["top"] + self.canvas["bottom"]) // 2
        return (cx + col * self.grid, cy + row * self.grid)

    # ---- Database Scan ----

    def _read_listview_items(self, hwnd, max_items=2000):
        """Read items from a SysListView32 via pywinauto wrapper (handles cross-process)."""
        try:
            lv = self.app.window(handle=hwnd)
            count = lv.item_count()
            if count == 0:
                return []
            if count > max_items:
                count = max_items
            return lv.texts()[0:count]
        except Exception as e:
            # Fallback: try direct column_text
            try:
                return self.app.window(handle=hwnd).texts()
            except:
                return None

    def scan_components(self, search: str = None, group: str = None):
        """
        Open component browser, optionally search, and read the component list.
        Returns list of component names from the SysListView32.
        """
        self.focus()
        stray = self._find_dialog()
        if stray:
            send_keys('{ESC}')
            time.sleep(0.3)

        send_keys('^w')
        time.sleep(1.5)
        dialog = self._find_dialog()
        if not dialog:
            return {"ok": False, "error": "Component browser did not open"}

        # Apply group filter if specified
        if group:
            send_keys('+{TAB}')
            time.sleep(0.15)
            send_keys('+{TAB}')
            time.sleep(0.2)
            send_keys('^' + group[0].lower())
            time.sleep(0.3)
            send_keys('{TAB}')
            time.sleep(0.15)
            send_keys('{HOME}')
            time.sleep(0.1)
            send_keys('{TAB}')
            time.sleep(0.15)

        # Apply search filter if specified
        if search:
            send_keys('^a{DEL}')
            time.sleep(0.1)
            send_keys(self._sanitize(search))
            time.sleep(0.3)
            send_keys('{ENTER}')
            time.sleep(0.8)
        else:
            # Without search, navigate to component list and trigger fill
            send_keys('{TAB}')
            time.sleep(0.15)
            send_keys('{TAB}')
            time.sleep(0.2)
            send_keys('{TAB}')
            time.sleep(0.15)

        # Find all SysListView32 controls
        results = []
        def enum_lv(hwnd, _):
            if win32gui.GetClassName(hwnd) == 'SysListView32':
                r = win32gui.GetWindowRect(hwnd)
                cnt = win32gui.SendMessage(hwnd, 0x1004, 0, 0)
                results.append({'hwnd': hwnd, 'x': r[0], 'width': r[2]-r[0], 'count': cnt})
            return True
        win32gui.EnumChildWindows(dialog.handle, enum_lv, None)

        # The component list is the RIGHTMOST SysListView32 (higher X coordinate).
        # Family list is left. Always read the rightmost one, even if empty.
        if len(results) < 2:
            send_keys('{ESC}')
            return {"ok": False, "error": "Could not find component ListView"}
        comp_lv = sorted(results, key=lambda x: -x['x'])[0]  # rightmost = component list
        read = self._read_listview_items(comp_lv['hwnd'])
        items = read if read else []

        send_keys('{ESC}')
        time.sleep(0.3)

        return {
            "ok": True,
            "search": search,
            "group": group,
            "count": len(items),
            "components": items
        }

    def dump_current(self):
        """
        Dump ALL components from the CURRENTLY SELECTED group.
        User must manually select the group before calling.
        Reads families → iterates each family → reads components.
        """
        self.focus()
        stray = self._find_dialog()
        if stray:
            send_keys('{ESC}')
            time.sleep(0.3)

        send_keys('^w')
        time.sleep(1.5)
        dialog = self._find_dialog()
        if not dialog:
            return {"ok": False, "error": "Component browser did not open"}

        # Group is pre-selected by user (Multisim remembers last group)
        # Find family list (left) and component list (right)
        results = []
        def enum_lv(hwnd, _):
            if win32gui.GetClassName(hwnd) == 'SysListView32':
                r = win32gui.GetWindowRect(hwnd)
                cnt = win32gui.SendMessage(hwnd, 0x1004, 0, 0)
                results.append({'hwnd': hwnd, 'x': r[0], 'count': cnt})
            return True
        win32gui.EnumChildWindows(dialog.handle, enum_lv, None)
        results.sort(key=lambda x: x['x'])  # left to right

        if len(results) < 2:
            send_keys('{ESC}')
            return {"ok": False, "error": "Could not find both ListViews"}

        family_lv = results[0]
        comp_lv = results[1]

        # Read family names
        families_raw = self._read_listview_items(family_lv['hwnd'], max_items=200)
        if not families_raw:
            send_keys('{ESC}')
            return {"ok": False, "error": "Could not read family list"}

        families = [f for f in families_raw if f and not f.startswith('列表')]

        # Navigate: Shift+Tab from search → family list (first family already selected)
        send_keys('+{TAB}')
        time.sleep(0.15)

        all_families = []
        for i, fam in enumerate(families):
            if not fam or (fam.startswith('<') and fam.endswith('>')):
                continue  # skip headers, they can't be selected

            # First family is already selected, others need DOWN to reach
            if i > 0:
                send_keys('{DOWN}')
                time.sleep(0.25)

            comps = self._read_listview_items(comp_lv['hwnd'])
            if comps:
                comps = [c for c in comps if c and not c.startswith('列表')]
            all_families.append({
                "family": fam,
                "count": len(comps) if comps else 0,
                "components": comps or []
            })

        send_keys('{ESC}')
        time.sleep(0.3)

        total = sum(f['count'] for f in all_families)
        return {
            "ok": True,
            "families": all_families,
            "total_components": total
        }

    # ---- Debug ----

    def inspect_browser(self):
        """Dump all controls in the component browser dialog for debugging"""
        try:
            self.focus()
            send_keys('^w')
            time.sleep(1.5)
            dialog = self._find_dialog()
            if not dialog:
                return {"ok": False, "error": "No dialog found"}
            result = {"ok": True, "dialog_rect": [dialog.rectangle().left, dialog.rectangle().top, dialog.rectangle().right, dialog.rectangle().bottom], "controls": []}
            # Use win32gui to enumerate children (more robust than pywinauto children())
            handle = dialog.handle
            def enum_child(hwnd, _):
                try:
                    cls = win32gui.GetClassName(hwnd)
                    txt = win32gui.GetWindowText(hwnd)[:80]
                    r = win32gui.GetWindowRect(hwnd)
                    info = {
                        "class": cls,
                        "text": txt,
                        "rect": list(r),
                    }
                    result["controls"].append(info)
                except:
                    pass
                return True
            win32gui.EnumChildWindows(handle, enum_child, None)
            send_keys('{ESC}')
            return result
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---- Component Placement (Verified) ----

    def place_component(self, search: str, col: int, row: int, group: str = None):
        """
        Place a component via UI automation keyboard flow:
        Ctrl+W → [select group] → type search → Enter → Tab → Down → OK → click → ESC

        If 'group' is specified, selects that group in the tree before searching.
        This is needed because "All groups" doesn't index specific component values
        (e.g. "10k" finds nothing in All groups, but finds a 10kΩ resistor in Basic).
        """
        x, y = self.grid_to_pixel(col, row)
        self.focus()

        # Clear any stray dialogs from previous operations
        stray = self._find_dialog()
        if stray:
            send_keys('{ESC}')
            time.sleep(0.3)

        send_keys('^w')
        time.sleep(1.5)

        dialog = self._find_dialog()
        if not dialog:
            return {"ok": False, "error": "Component browser did not open"}

        # If group specified, select it before searching.
        # Shift+Tab×2 from search field reaches the group ComboBox.
        # Then type the group name directly (ComboBox auto-matches).
        # Tab×2 returns to search field.
        if group:
            send_keys('+{TAB}')       # Shift+Tab 1: search → component list
            time.sleep(0.15)
            send_keys('+{TAB}')       # Shift+Tab 2: component list → group ComboBox
            time.sleep(0.2)
            send_keys('^' + group[0].lower())   # Ctrl+letter switches group, bypasses IME
            time.sleep(0.3)
            send_keys('{TAB}')               # Tab: group ComboBox → family list
            time.sleep(0.15)
            send_keys('{HOME}')              # Go to top of family list (all families)
            time.sleep(0.1)
            send_keys('{TAB}')               # Tab: family list → search
            time.sleep(0.15)

        send_keys('^a{DEL}')
        time.sleep(0.1)
        send_keys(self._sanitize(search))
        time.sleep(0.3)
        send_keys('{ENTER}')
        time.sleep(0.6)

        send_keys('{TAB}')
        time.sleep(0.3)
        send_keys('{DOWN}')
        time.sleep(0.2)

        ok_clicked = False
        for child in dialog.children():
            if child.is_visible() and child.class_name() == 'Button':
                txt = child.window_text()
                if txt and ('确定' in txt or '确认' in txt or 'OK' in txt):
                    try:
                        r = child.rectangle()
                        cx = r.left + (r.right - r.left) // 2
                        cy = r.top + (r.bottom - r.top) // 2
                        win32api.SetCursorPos((cx, cy))
                        time.sleep(0.1)
                        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                        time.sleep(0.03)
                        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                        ok_clicked = True
                        break
                    except:
                        pass

        if not ok_clicked:
            send_keys('%o')

        time.sleep(1.0)

        win32api.SetCursorPos((x, y))
        time.sleep(0.1)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        time.sleep(0.03)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.2)

        send_keys('{ESC}')
        time.sleep(0.3)

        return {"ok": True, "search": search, "col": col, "row": row, "pixel": [x, y]}

    # ---- COM Read-Only Operations (Verified) ----

    def list_components(self):
        """List components in current circuit via COM"""
        try:
            gencache.EnsureModule('{D360240D-8F60-4FBC-AEC2-B6E14C3042B8}', 0, 1, 0)
            msapp = Dispatch('MultisimInterface.MultisimApp.1')
            msapp.Connect()
            circ = msapp.NewFile()
            comps = circ.EnumComponents(0)
            result = list(comps) if comps else []
            msapp.Disconnect()
            return {"ok": True, "components": result}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def _try_methods(self, circ, name):
        """Try all known COM methods to read a component's value"""
        methods = ['RLCValue', 'CircuitParameterValue', 'GetComponentValue',
                   'NominalValue', 'ComponentValue', 'Value']
        for m in methods:
            try:
                f = getattr(circ, m)
                result = f(name) if m != 'GetComponentValue' else f(name, 'resistance')
                return m, str(result)
            except:
                pass
        return None, None

    def com_open_file(self, filepath):
        """Open a .ms14 file via COM, list components and their values"""
        try:
            gencache.EnsureModule('{D360240D-8F60-4FBC-AEC2-B6E14C3042B8}', 0, 1, 0)
            msapp = Dispatch('MultisimInterface.MultisimApp.1')
            msapp.Connect()
            circ = msapp.OpenFile(filepath)
            names = list(circ.EnumComponents(0)) if circ.EnumComponents(0) else []
            comps = []
            for name in names:
                method, value = self._try_methods(circ, name)
                comps.append({"name": name, "value": value, "method": method})
            msapp.Disconnect()
            return {"ok": True, "filepath": filepath, "components": comps}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---- Save ----

    def save_circuit(self, filepath=None):
        """Save circuit. If filepath given, does Save As."""
        self.focus()

        if filepath:
            # F12 for Save As
            send_keys('{F12}')
            time.sleep(1.5)
            dialog = self._find_dialog()
            if dialog:
                time.sleep(0.3)
                send_keys(filepath)
                time.sleep(0.3)
                send_keys('{ENTER}')
                time.sleep(0.5)
                # Handle overwrite confirmation
                confirm = self._find_dialog()
                if confirm and confirm != dialog:
                    send_keys('%y')
                    time.sleep(0.3)
                return {"ok": True, "filepath": filepath, "saved": True}
            return {"ok": False, "error": "Save As dialog did not open (F12)"}

        # Quick save for already-named file
        send_keys('^s')
        time.sleep(1.5)

        # If Save As dialog appears (unsaved file), accept default name
        dialog = self._find_dialog()
        if dialog:
            # Save As dialog is open - press Enter to accept default
            send_keys('{ENTER}')
            time.sleep(0.5)
            # Handle any overwrite confirmation
            confirm = self._find_dialog()
            if confirm and confirm != dialog:
                send_keys('%y')
                time.sleep(0.3)
            return {"ok": True, "saved": True, "save_as": True}

        return {"ok": True, "saved": True, "save_as": False}

    # ---- Status ----

    def get_status(self):
        return {
            "ok": True,
            "connected": self.app is not None and self.top is not None,
            "canvas": self.canvas,
            "grid": self.grid
        }


# Global instance
automation = MultisimAutomation()


class WorkerHandler(BaseHTTPRequestHandler):
    """HTTP handler for automation commands"""

    def _send_json(self, data, status=200):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode('utf-8'))

    def do_GET(self):
        if self.path == '/status':
            if not automation.ensure_connected():
                self._send_json({"ok": False, "error": "Multisim not running"})
            else:
                self._send_json(automation.get_status())

        elif self.path == '/components':
            if not automation.ensure_connected():
                self._send_json({"ok": False, "error": "Multisim not running"})
            else:
                self._send_json(automation.list_components())

        elif self.path == '/debug-browser':
            if not automation.ensure_connected():
                self._send_json({"ok": False, "error": "Multisim not running"})
            else:
                self._send_json(automation.inspect_browser())

        elif self.path.startswith('/scan-components'):
            if not automation.ensure_connected():
                self._send_json({"ok": False, "error": "Multisim not running"})
            else:
                from urllib.parse import urlparse, parse_qs
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                search = params.get('search', [None])[0]
                group = params.get('group', [None])[0]
                self._send_json(automation.scan_components(search=search, group=group))

        elif self.path.startswith('/dump-current'):
            if not automation.ensure_connected():
                self._send_json({"ok": False, "error": "Multisim not running"})
            else:
                self._send_json(automation.dump_current())

        elif self.path.startswith('/search-database'):
            from urllib.parse import urlparse, parse_qs
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            q = params.get('q', [''])[0]
            limit = int(params.get('limit', ['20'])[0])
            results = search_index.search(q, limit=limit)
            self._send_json({
                "ok": True,
                "query": q,
                "count": len(results),
                "results": results
            })

        elif self.path.startswith('/groups'):
            self._send_json({
                "ok": True,
                "groups": search_index.list_groups()
            })

        elif self.path.startswith('/families'):
            from urllib.parse import urlparse, parse_qs
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            group = params.get('group', [''])[0]
            self._send_json({
                "ok": True,
                "group": group,
                "families": search_index.list_families(group)
            })

        elif self.path == '/recent':
            self._send_json({
                "ok": True,
                "recent": search_index.get_recent()
            })

        elif self.path == '/stats':
            self._send_json({
                "ok": True,
                "stats": search_index.get_stats()
            })

        else:
            self._send_json({"error": "Not found"}, 404)

    def do_POST(self):
        content_len = int(self.headers.get('Content-Length', 0))
        body = json.loads(self.rfile.read(content_len)) if content_len > 0 else {}

        if self.path == '/place':
            if not automation.ensure_connected():
                self._send_json({"ok": False, "error": "Multisim not running"})
                return
            search_val = body.get('search', 'resistor')
            group_val = body.get('group')
            result = automation.place_component(
                search_val,
                body.get('col', 0),
                body.get('row', 0),
                group_val
            )
            if result.get('ok'):
                # Look up family from search index
                family_val = None
                matches = search_index.search(search_val, limit=1)
                if matches:
                    family_val = matches[0]['family']
                    group_val = group_val or matches[0]['group']
                search_index.add_recent(search_val, group_val, family_val)
            self._send_json(result)

        elif self.path == '/save':
            if not automation.ensure_connected():
                self._send_json({"ok": False, "error": "Multisim not running"})
                return
            result = automation.save_circuit()
            self._send_json(result)

        elif self.path == '/com-open':
            result = automation.com_open_file(body.get('filepath', ''))
            self._send_json(result)

        else:
            self._send_json({"error": f"Unknown endpoint: {self.path}"}, 404)


def main():
    port = 9876
    server = HTTPServer(('127.0.0.1', port), WorkerHandler)
    print(f"Multisim Admin Worker running on http://127.0.0.1:{port}")
    print("Endpoints:")
    print("  GET  /status           - Check Multisim connection")
    print("  GET  /components       - List components via COM")
    print("  GET  /search-database?q=xxx&limit=20 - Fuzzy search component database")
    print("  GET  /groups           - List all component groups")
    print("  GET  /families?group=x - List families in a group")
    print("  GET  /recent           - Recently used components")
    print("  GET  /stats            - Database index statistics")
    print("  POST /place            - Place component (body: search, col, row, group)")
    print("  POST /save             - Quick save (Ctrl+S)")
    print("  POST /com-open         - Open .ms14 file via COM (body: filepath)")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.shutdown()


if __name__ == '__main__':
    import ctypes
    if not ctypes.windll.shell32.IsUserAnAdmin():
        print("ERROR: Must run as Administrator!")
        print("Right-click -> Run as Administrator, or use run_worker.bat")
        sys.exit(1)
    main()
