"""
Fuzzy search index over the Multisim Master Database.
Loads all JSON dumps from database/ and builds an in-memory index.
Also tracks recently used components.
"""
import json
import os
import re
from collections import OrderedDict

DB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'database')
RECENT_FILE = os.path.join(DB_DIR, 'recent.json')
MAX_RECENT = 10


class SearchIndex:
    """Fuzzy search over Multisim component database."""

    def __init__(self):
        self.components = {}       # normalized_name -> list of {group, family, name}
        self.groups = {}           # group_name -> {family_name -> [names]}
        self.total = 0
        self._recent = []          # list of {group, family, name}
        self._load_all()
        self._load_recent()

    # ---- Loading ----

    def _load_all(self):
        """Load all JSON database files."""
        if not os.path.isdir(DB_DIR):
            print(f"[search_index] Database dir not found: {DB_DIR}")
            return

        for fname in sorted(os.listdir(DB_DIR)):
            if not fname.endswith('.json') or fname == 'recent.json':
                continue
            group = fname[:-5]  # strip .json
            self.groups.setdefault(group, OrderedDict())
            try:
                with open(os.path.join(DB_DIR, fname), 'r', encoding='utf-8-sig') as f:
                    data = json.load(f)
            except Exception as e:
                print(f"[search_index] Failed to load {fname}: {e}")
                continue

            families = data.get('families', [])
            for fam in families:
                fname_fam = fam.get('family', '')
                self.groups[group][fname_fam] = []
                for name in fam.get('components', []):
                    if not name:
                        continue
                    self.groups[group][fname_fam].append(name)
                    key = self._normalize(name)
                    if key not in self.components:
                        self.components[key] = []
                    self.components[key].append({
                        'group': group,
                        'family': fname_fam,
                        'name': name
                    })
                    self.total += 1

        print(f"[search_index] Loaded {self.total} components across {len(self.groups)} groups")

    def _normalize(self, name: str) -> str:
        """Normalize component name for case-insensitive matching."""
        return name.strip().lower()

    def _load_recent(self):
        """Load recently used components from disk."""
        try:
            if os.path.exists(RECENT_FILE):
                with open(RECENT_FILE, 'r', encoding='utf-8') as f:
                    self._recent = json.load(f)
        except Exception:
            self._recent = []

    def _save_recent(self):
        """Persist recently used components to disk."""
        try:
            os.makedirs(DB_DIR, exist_ok=True)
            with open(RECENT_FILE, 'w', encoding='utf-8') as f:
                json.dump(self._recent, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[search_index] Failed to save recent: {e}")

    # ---- Search ----

    def search(self, query: str, limit: int = 20) -> list:
        """
        Fuzzy search for components matching the query.
        Returns list of {group, family, name, score} sorted by relevance.
        """
        if not query or len(query.strip()) < 1:
            return []

        q = query.strip().lower()
        results = {}  # key -> {group, family, name, score}

        # Strategy 1: normalized exact match (highest score)
        if q in self.components:
            for entry in self.components[q]:
                k = self._result_key(entry)
                results[k] = {**entry, 'score': 100}

        # Strategy 2: prefix match on normalized name
        for norm_name, entries in self.components.items():
            if norm_name.startswith(q):
                for entry in entries:
                    k = self._result_key(entry)
                    if k not in results:
                        results[k] = {**entry, 'score': 80}

        # Strategy 3: substring match (if q is at least 2 chars)
        if len(q) >= 2:
            for norm_name, entries in self.components.items():
                if q in norm_name:
                    for entry in entries:
                        k = self._result_key(entry)
                        if k not in results:
                            results[k] = {**entry, 'score': 60}

        # Strategy 4: token match — split on punctuation and match each token
        # e.g. "coupled inductor" matches "COUPLED_INDUCTORS"
        q_tokens = set(re.split(r'[\s_\-\.]+', q))
        q_tokens.discard('')
        if len(q_tokens) >= 1:
            for norm_name, entries in self.components.items():
                name_tokens = set(re.split(r'[\s_\-\.]+', norm_name))
                name_tokens.discard('')
                overlap = q_tokens & name_tokens
                if overlap:
                    for entry in entries:
                        k = self._result_key(entry)
                        if k not in results:
                            results[k] = {**entry, 'score': 40 + len(overlap) * 10}

        # Strategy 5: fuzzy — all query chars appear in order (abbreviation match)
        # e.g. "bjn" matches "BJT_NPN_RATED"
        if len(q) >= 2:
            q_chars = list(q)
            for norm_name, entries in self.components.items():
                if self._seq_match(q_chars, norm_name):
                    for entry in entries:
                        k = self._result_key(entry)
                        if k not in results:
                            results[k] = {**entry, 'score': 30}

        # Sort by score descending, limit
        sorted_results = sorted(results.values(), key=lambda r: -r['score'])[:limit]
        return sorted_results

    def _seq_match(self, q_chars: list, target: str) -> bool:
        """Check if all characters in q_chars appear in order in target."""
        idx = 0
        for ch in target:
            if ch == q_chars[idx]:
                idx += 1
                if idx == len(q_chars):
                    return True
        return False

    def _result_key(self, entry: dict) -> str:
        return f"{entry['group']}|{entry['family']}|{entry['name']}"

    # ---- Groups & Families ----

    def list_groups(self) -> list:
        """List all groups with component counts."""
        result = []
        for group, families in self.groups.items():
            count = sum(len(names) for names in families.values())
            result.append({'group': group, 'families': len(families), 'components': count})
        return result

    def list_families(self, group: str) -> list:
        """List families in a group."""
        group_lower = group.lower()
        for gname, families in self.groups.items():
            if gname.lower() == group_lower:
                return [{'family': fn, 'count': len(names)} for fn, names in families.items()]
        return []

    # ---- Recently Used ----

    def add_recent(self, component_name: str, group: str = None, family: str = None):
        """Record a component as recently used. Moves to top if already present."""
        # Look up group/family if not provided
        if not group or not family:
            results = self.search(component_name)
            if results:
                r = results[0]
                group = group or r['group']
                family = family or r['family']

        entry = {
            'name': component_name,
            'group': group or '',
            'family': family or ''
        }

        # Remove if already in list (by name)
        self._recent = [r for r in self._recent if r['name'] != component_name]
        # Insert at front
        self._recent.insert(0, entry)
        # Trim
        self._recent = self._recent[:MAX_RECENT]
        self._save_recent()

    def get_recent(self) -> list:
        """Get recently used components."""
        return self._recent

    def get_stats(self) -> dict:
        """Get index statistics."""
        return {
            'total_components': self.total,
            'total_groups': len(self.groups),
            'unique_names': len(self.components),
            'recent_count': len(self._recent)
        }


# Singleton
index = SearchIndex()


# Quick test
if __name__ == '__main__':
    idx = SearchIndex()
    print(f"\nStats: {idx.get_stats()}")

    tests = ['resistor', 'coupled', 'inductor', 'capacitor', '10k', 'opamp', 'nand', '555', 'bjn', 'led']
    for t in tests:
        r = idx.search(t, limit=5)
        print(f"\n--- {t} ---")
        for item in r:
            print(f"  [{item['score']}] {item['name']}  ({item['group']}/{item['family']})")
