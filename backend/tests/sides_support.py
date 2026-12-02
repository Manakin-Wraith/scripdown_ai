"""Chainable in-memory supabase-py stand-in for the sides tests.

MockTable/MockSupabase follow tests/test_call_sheet_service.py, plus a
configurable storage stub (download/upload) for the 'scripts' bucket.
"""
from types import SimpleNamespace


class MockTable:
    def __init__(self, name, store, select_counts=None):
        self.name = name
        self.store = store
        self.select_counts = select_counts if select_counts is not None else {}
        self._filters = {}
        self._payload = None
        self._op = None
        self._order = None
        self._limit = None

    def select(self, *_a, **_k):
        self.select_counts[self.name] = self.select_counts.get(self.name, 0) + 1
        self._op = "select"; return self

    def insert(self, data):
        self._op = "insert"; self._payload = data; return self

    def eq(self, col, val):
        self._filters[col] = val; return self

    def in_(self, col, values):
        self._filters[col] = ("__in__", set(values)); return self

    def order(self, col, desc=False):
        self._order = (col, desc); return self

    def limit(self, n):
        self._limit = n; return self

    def _rows(self):
        return self.store.setdefault(self.name, [])

    def _match(self, r):
        for k, v in self._filters.items():
            if isinstance(v, tuple) and v and v[0] == "__in__":
                if r.get(k) not in v[1]:
                    return False
            elif r.get(k) != v:
                return False
        return True

    def execute(self):
        if self._op == "insert":
            row = dict(self._payload)
            row.setdefault("id", f"{self.name}-{len(self._rows()) + 1}")
            self._rows().append(row)
            return SimpleNamespace(data=[row])
        rows = [r for r in self._rows() if self._match(r)]
        if self._order:
            col, desc = self._order
            rows = sorted(rows, key=lambda r: (r.get(col) is None, r.get(col)), reverse=desc)
        if self._limit is not None:
            rows = rows[: self._limit]
        return SimpleNamespace(data=rows)


class MockBucket:
    """Storage bucket stub. Tests set `files` (path -> bytes) or `error`."""

    def __init__(self):
        self.files = {}
        self.error = None
        self.uploads = []

    def download(self, path):
        if self.error:
            raise self.error
        return self.files.get(path)

    def upload(self, path, data, file_options=None):
        if self.error:
            raise self.error
        self.uploads.append((path, data, file_options))
        self.files[path] = data


class MockStorage:
    def __init__(self):
        self.buckets = {}

    def from_(self, bucket):
        return self.buckets.setdefault(bucket, MockBucket())


class MockSupabase:
    def __init__(self, store=None):
        self.store = store if store is not None else {}
        self.storage = MockStorage()
        self.select_counts = {}  # table name -> number of select queries run

    def table(self, name):
        return MockTable(name, self.store, self.select_counts)
