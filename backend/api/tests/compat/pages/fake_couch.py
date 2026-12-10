"""A fake Couchbase bucket and cluster for the literal page routes (11-13).

``FakeBucket.view_query`` answers frame's view reads: it keeps the rows whose
full key lies in ``[startkey, endkey]`` (end inclusive, Couchbase's array
collation for the keys used here), sorted by key. With ``group_level`` it
returns one row per key prefix of that length, whose value is the LAST row's
value in key order: a stand-in for the design documents' reduce functions,
which live in Couchbase and not in frame's repository. The tests seed at
most one row per group, so the stand-in never decides a value.

``FakeCluster.query`` answers the two N1QL statements the routes run:
``N1QL_DOCS_BY_ID`` (``USE KEYS $ids``: each stored document with its id and
its Sync Gateway revision) and ``N1QL_USER_SETTINGS`` (the owner's
UserSettings, newest ``createdAt`` first, as ``SELECT *`` rows keyed by the
bucket name).
"""

from __future__ import annotations

from typing import Any

BUCKET = "spring"


class Row:
    def __init__(self, key: list[Any], value: Any, id: str | None) -> None:
        self.key = key
        self.value = value
        self.id = id


class _Rows:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def rows(self) -> list[Any]:
        return self._rows


class FakeBucket:
    name = BUCKET

    def __init__(self) -> None:
        self.views: dict[tuple[str, str], list[Row]] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.fail: tuple[str, str] | None = None

    def add(self, view: tuple[str, str], key: list[Any], value: Any, id: str | None = None) -> None:
        rows = self.views.setdefault(view, [])
        rows.append(Row(key, value, id if id is not None else f"row{len(rows)}"))

    def view_query(self, design: str, view: str, options: Any) -> _Rows:
        opts = dict(options)
        self.calls.append((design, view, opts))
        if self.fail == (design, view):
            raise RuntimeError("view engine down")
        lo, hi = opts["startkey"], opts["endkey"]
        rows = sorted(
            (r for r in self.views.get((design, view), []) if lo <= r.key <= hi),
            key=lambda r: r.key,
        )
        level = opts.get("group_level")
        if level is None:
            return _Rows(rows)
        grouped: dict[tuple[Any, ...], Row] = {}
        for row in rows:
            prefix = tuple(row.key[:level])
            grouped[prefix] = Row(list(prefix), row.value, None)
        return _Rows(list(grouped.values()))


class FakeCluster:
    def __init__(self) -> None:
        # doc id -> (document body, Sync Gateway revision)
        self.docs: dict[str, tuple[dict[str, Any], str]] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail = False

    def put(self, doc_id: str, body: dict[str, Any], rev: str = "1-abc") -> None:
        self.docs[doc_id] = (body, rev)

    def query(self, statement: str, options: Any = None) -> _Rows:
        params = dict(options or {}).get("named_parameters", {})
        self.calls.append((statement, params))
        if self.fail:
            raise RuntimeError("query service down")
        if "USE KEYS $ids" in statement:
            out = []
            for doc_id in params["ids"]:
                if doc_id in self.docs:
                    body, rev = self.docs[doc_id]
                    out.append({"id": doc_id, "rev": rev, "doc": dict(body)})
            return _Rows(out)
        if 'type="UserSettings"' in statement:
            found = [
                (doc_id, body, rev)
                for doc_id, (body, rev) in self.docs.items()
                if body.get("type") == "UserSettings" and body.get("owner") == params["owner"]
            ]
            found.sort(key=lambda item: item[1].get("createdAt", 0), reverse=True)
            return _Rows([{BUCKET: dict(body), "_rev": rev, "id": doc_id} for doc_id, body, rev in found])
        raise AssertionError(f"unexpected statement: {statement}")
