"""
Multisim MCP Server - Proxies requests to Admin Worker (localhost:9876).
The Worker must be running separately as Administrator.
"""
import json, urllib.request, urllib.error, urllib.parse

from mcp.server import Server
from mcp.server.models import InitializationOptions, ServerCapabilities
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

WORKER_URL = "http://127.0.0.1:9876"


def call_worker(method, path, body=None):
    """Make HTTP request to admin worker"""
    url = f"{WORKER_URL}{path}"
    data = json.dumps(body).encode('utf-8') if body else None

    try:
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header('Content-Type', 'application/json')
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.URLError as e:
        return {"ok": False, "error": f"Cannot connect to Worker. Is it running? ({e.reason})"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# MCP Server
server = Server("multisim-mcp")


@server.list_tools()
async def handle_list_tools() -> list[Tool]:
    return [
        Tool(
            name="multisim_place_component",
            description="Place a component on the Multisim schematic. Opens the component browser (Ctrl+W), searches for the component, and places it at the specified grid position. Grid: (0,0) = canvas center, positive col = right, positive row = down, 1 unit ≈ 150 pixels. IMPORTANT: Always use multisim_search_database FIRST to verify the exact component name and which group/family it belongs to. Then pass the verified name as 'search' and the group as 'group'.",
            inputSchema={
                "type": "object",
                "properties": {
                    "search": {
                        "type": "string",
                        "description": "EXACT component name from database. Use multisim_search_database first to find the correct name."
                    },
                    "col": {
                        "type": "integer",
                        "description": "Grid column. 0=center, negative=left, positive=right."
                    },
                    "row": {
                        "type": "integer",
                        "description": "Grid row. 0=center, negative=up, positive=down."
                    },
                    "group": {
                        "type": "string",
                        "description": "Database group for the component. Use multisim_search_database first to find the correct group."
                    }
                },
                "required": ["search", "col", "row"]
            }
        ),
        Tool(
            name="multisim_search_database",
            description="Search the Multisim component database to find exact component names, groups, and families BEFORE placing components. This is the FIRST step for any component placement workflow. Supports fuzzy matching: 'coupled' finds COUPLED_INDUCTORS, 'resistor' finds RESISTOR_RATED, 'nand' finds NAND2~NAND6, 'bjn' finds BJT_NPN_RATED. Returns matched components with group and family info.",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search term. Can be partial, abbreviated, or descriptive. Examples: 'resistor', 'coupled inductor', '10k', 'opamp', 'nand', '555', 'diode', 'bjn'."
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max results to return. Default 10."
                    }
                },
                "required": ["query"]
            }
        ),
        Tool(
            name="multisim_list_groups",
            description="List all 18 component groups in the Multisim database with their component counts. Use this to understand what groups are available.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="multisim_list_families",
            description="List all families within a component group. Useful for browsing available component types.",
            inputSchema={
                "type": "object",
                "properties": {
                    "group": {
                        "type": "string",
                        "description": "Group name. Examples: 'Basic', 'Sources', 'Transistors', 'Diodes'."
                    }
                },
                "required": ["group"]
            }
        ),
        Tool(
            name="multisim_recent_components",
            description="Get the list of recently placed components (last 10). Useful for quickly re-placing commonly used parts.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="multisim_status",
            description="Check if Multisim is connected and ready for automation.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
        Tool(
            name="multisim_list_components",
            description="List all components currently in the Multisim circuit via COM. Note: requires the circuit to have been saved at least once.",
            inputSchema={"type": "object", "properties": {}, "required": []}
        ),
    ]


@server.call_tool()
async def handle_call_tool(name: str, arguments: dict) -> list[TextContent]:
    try:
        if name == "multisim_place_component":
            body = {
                'search': arguments['search'],
                'col': arguments['col'],
                'row': arguments['row']
            }
            if arguments.get('group'):
                body['group'] = arguments['group']
            r = call_worker('POST', '/place', body)
            if r.get('ok'):
                extra = f" [group={arguments['group']}]" if arguments.get('group') else ""
                return [TextContent(type="text",
                    text=f"✓ Placed {arguments['search']}{extra} at grid({arguments['col']},{arguments['row']})")]
            else:
                return [TextContent(type="text",
                    text=f"✗ Error: {r.get('error', 'Unknown')}")]

        elif name == "multisim_list_components":
            r = call_worker('GET', '/components')
            if r.get('ok'):
                comps = r.get('components', [])
                if comps:
                    return [TextContent(type="text",
                        text=f"Components ({len(comps)}):\n" + "\n".join(f"  - {c}" for c in comps))]
                else:
                    return [TextContent(type="text",
                        text="No components found. Circuit may not be saved yet.")]
            else:
                return [TextContent(type="text",
                    text=f"Error: {r.get('error')}")]

        elif name == "multisim_search_database":
            query = arguments.get('query', '')
            limit = arguments.get('limit', 10)
            r = call_worker('GET', f'/search-database?q={urllib.parse.quote(query)}&limit={limit}')
            if r.get('ok'):
                results = r.get('results', [])
                if results:
                    lines = [f"Search results for '{query}' ({len(results)}):"]
                    for item in results:
                        lines.append(f"  [{item['score']}] {item['name']} — {item['group']}/{item['family']}")
                    return [TextContent(type="text", text="\n".join(lines))]
                else:
                    return [TextContent(type="text", text=f"No components found for '{query}'.")]
            else:
                return [TextContent(type="text", text=f"Error: {r.get('error')}")]

        elif name == "multisim_list_groups":
            r = call_worker('GET', '/groups')
            if r.get('ok'):
                groups = r.get('groups', [])
                lines = [f"Component Groups ({len(groups)}):"]
                for g in groups:
                    lines.append(f"  {g['group']}: {g['families']} families, {g['components']} components")
                return [TextContent(type="text", text="\n".join(lines))]
            else:
                return [TextContent(type="text", text=f"Error: {r.get('error')}")]

        elif name == "multisim_list_families":
            group = arguments.get('group', '')
            r = call_worker('GET', f'/families?group={urllib.parse.quote(group)}')
            if r.get('ok'):
                families = r.get('families', [])
                if families:
                    lines = [f"Families in '{group}':"]
                    for f in families:
                        lines.append(f"  {f['family']}: {f['count']} components")
                    return [TextContent(type="text", text="\n".join(lines))]
                else:
                    return [TextContent(type="text", text=f"Group '{group}' not found.")]
            else:
                return [TextContent(type="text", text=f"Error: {r.get('error')}")]

        elif name == "multisim_recent_components":
            r = call_worker('GET', '/recent')
            if r.get('ok'):
                recent = r.get('recent', [])
                if recent:
                    lines = ["Recently used components:"]
                    for i, item in enumerate(recent):
                        lines.append(f"  {i+1}. {item['name']} ({item['group']}/{item['family']})")
                    return [TextContent(type="text", text="\n".join(lines))]
                else:
                    return [TextContent(type="text", text="No recently used components yet.")]
            else:
                return [TextContent(type="text", text=f"Error: {r.get('error')}")]

        elif name == "multisim_status":
            r = call_worker('GET', '/status')
            if r.get('ok'):
                return [TextContent(type="text", text=f"✓ Multisim connected. Canvas ready.")]
            else:
                return [TextContent(type="text",
                    text=f"✗ Not connected: {r.get('error')}. Is Multisim and Worker running?")]

        else:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]

    except Exception as e:
        return [TextContent(type="text", text=f"Error: {str(e)}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream, write_stream,
            InitializationOptions(
                server_name="multisim-mcp",
                server_version="0.1.0",
                capabilities=ServerCapabilities()
            )
        )


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
