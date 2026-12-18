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

The base PageData readers' statements (11-20, ``pages/model_queries.py``),
stellar's two (11-14, ``pages/studies/slot1_b.py``) and fitToThriveMind's
four (11-15, ``pages/studies/slot2_a.py``) are answered
only when the statement equals the constant with ``{keyspace}`` filled
(exact text, never a substring): the stored documents of the statement's
``type`` and bound ``owner`` inside the bound range (inclusive at both
ends), in the statement's ``ORDER BY``, shaped as the statement's
``SELECT`` list shapes them. Any other statement raises
``AssertionError``.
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


def _exact_statements() -> dict[str, str]:
    """Filled statement text -> constant name, for the constants answered by exact text."""
    import importlib

    found: dict[str, str] = {}
    for module_name, names in _EXACT:
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError:
            continue
        for name in names:
            text = getattr(module, name, None)
            if isinstance(text, str):
                found[text.replace("{keyspace}", f"`{BUCKET}`")] = name
    return found


_EXACT: list[tuple[str, tuple[str, ...]]] = [
    (
        "openwellness_api.compat.coachapp.pages.model_queries",
        (
            "N1QL_SESSIONS",
            "N1QL_SESSIONS_BY_TYPE",
            "N1QL_FITBIT_HEART_RECORDS",
            "N1QL_FITBIT_SLEEP",
            "N1QL_SURVEY_RESULTS",
        ),
    ),
    ("openwellness_api.compat.coachapp.summary", ("N1QL_WEIGHTS", "N1QL_FITBIT_WEIGHTS")),
    # stellar's own statements (11-14, D-26 slot 1).
    ("openwellness_api.compat.coachapp.pages.studies.slot1_b", ("N1QL_GOALS_BY_TYPE", "N1QL_CIGARETTES")),
    # fitToThriveMind's own statements (11-15, D-26 slot 2).
    (
        "openwellness_api.compat.coachapp.pages.studies.slot2_a",
        (
            "N1QL_CONDITIONS_FOR_PARTICIPANT",
            "N1QL_LAST_POST",
            "N1QL_LAST_POST_IN_CONVO",
            "N1QL_CONVERSATIONS",
        ),
    ),
]


def _in_range(value: Any, lo: Any, hi: Any) -> bool:
    try:
        return bool(lo <= value <= hi)
    except TypeError:
        return False


def _num(value: Any) -> Any:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else float("-inf")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _ordered(
    found: list[tuple[str, dict[str, Any], str]], first: str | None, created_desc: bool
) -> list[tuple[str, dict[str, Any], str]]:
    """``ORDER BY [<first>,] createdAt [DESC]`` (a stable sort, last key first)."""
    out = sorted(found, key=lambda item: _num(item[1].get("createdAt")), reverse=created_desc)
    if first is not None:
        out.sort(key=lambda item: _text(item[1].get(first)))
    return out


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
        exact = _exact_statements().get(statement)
        if exact is not None:
            return _Rows(getattr(self, "_answer_" + exact)(params))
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

    # ------------------------------------------------------------------ #
    # The base readers' statements (11-20), by exact text
    # ------------------------------------------------------------------ #

    def _typed(
        self, type_name: str, owner: Any, *, not_sync_rev: bool = True
    ) -> list[tuple[str, dict[str, Any], str]]:
        """The stored documents of ``type_name`` and ``owner`` (and, when the
        statement says so, ``meta().id NOT LIKE "_sync:rev%"``)."""
        return [
            (doc_id, body, rev)
            for doc_id, (body, rev) in self.docs.items()
            if body.get("type") == type_name
            and body.get("owner") == owner
            and not (not_sync_rev and doc_id.startswith("_sync:rev"))
        ]

    def _answer_N1QL_SESSIONS(self, params: dict[str, Any]) -> list[Any]:
        """``timeStartInMS BETWEEN $start AND $end ORDER BY createdAt``; ``{bucket}.*`` rows."""
        found = [
            item
            for item in self._typed("Session", params["owner"], not_sync_rev=False)
            if _in_range(item[1].get("timeStartInMS"), params["start"], params["end"])
        ]
        found.sort(key=lambda item: _num(item[1].get("createdAt")))
        return [dict(body) for _, body, _ in found]

    def _answer_N1QL_SESSIONS_BY_TYPE(self, params: dict[str, Any]) -> list[Any]:
        """``sessionType=$sessionType AND createdAt`` in ``[$start, $end]``, ``createdAt DESC``; with ``_ow_doc_id``."""
        found = [
            item
            for item in self._typed("Session", params["owner"], not_sync_rev=False)
            if item[1].get("sessionType") == params["sessionType"]
            and _in_range(item[1].get("createdAt"), params["start"], params["end"])
        ]
        return [{**body, "_ow_doc_id": doc_id} for doc_id, body, _ in _ordered(found, None, created_desc=True)]

    def _answer_N1QL_FITBIT_HEART_RECORDS(self, params: dict[str, Any]) -> list[Any]:
        """``SELECT meta().id, *``: ``{id, <bucket>: body}``, ``fitbitDate, createdAt DESC``."""
        found = [
            item
            for item in self._typed("FitbitHeartRecord", params["owner"], not_sync_rev=False)
            if _in_range(item[1].get("fitbitDate"), params["start"], params["end"])
        ]
        return [
            {"id": doc_id, BUCKET: dict(body)}
            for doc_id, body, _ in _ordered(found, "fitbitDate", created_desc=True)
        ]

    def _answer_N1QL_FITBIT_SLEEP(self, params: dict[str, Any]) -> list[Any]:
        """``{bucket}.*`` rows with ``_ow_doc_id``, ``fitbitDate, createdAt DESC``."""
        found = [
            item
            for item in self._typed("FitbitSleep", params["owner"], not_sync_rev=False)
            if _in_range(item[1].get("fitbitDate"), params["start"], params["end"])
        ]
        return [
            {**body, "_ow_doc_id": doc_id} for doc_id, body, _ in _ordered(found, "fitbitDate", created_desc=True)
        ]

    def _answer_N1QL_SURVEY_RESULTS(self, params: dict[str, Any]) -> list[Any]:
        """Kind missing or null, ``surveyDate`` between the dates; body, ``id`` and ``_rev``."""
        found = [
            item
            for item in self._typed("SurveyResult", params["owner"], not_sync_rev=False)
            if _in_range(item[1].get("surveyDate"), params["start"], params["end"])
            and item[1].get("kind") is None
        ]
        return [
            {**body, "id": doc_id, "_rev": rev}
            for doc_id, body, rev in _ordered(found, "surveyDate", created_desc=False)
        ]

    def _answer_N1QL_GOALS_BY_TYPE(self, params: dict[str, Any]) -> list[Any]:
        """``kind=$kind AND startDate`` in ``[$start, $end] ORDER BY createdAt ASC``; body, ``id`` and ``_rev``."""
        found = [
            item
            for item in self._typed("Goal", params["owner"], not_sync_rev=False)
            if item[1].get("kind") == params["kind"]
            and _in_range(item[1].get("startDate"), params["start"], params["end"])
        ]
        return [{**body, "id": doc_id, "_rev": rev} for doc_id, body, rev in _ordered(found, None, created_desc=False)]

    def _answer_N1QL_CIGARETTES(self, params: dict[str, Any]) -> list[Any]:
        """Kind 0, ``surveyDate`` between the dates, ``surveyDate, createdAt``; body, ``id`` and ``_rev``."""
        found = [
            item
            for item in self._typed("SurveyResult", params["owner"], not_sync_rev=False)
            if _in_range(item[1].get("surveyDate"), params["start"], params["end"])
            and item[1].get("kind") == 0
            and not isinstance(item[1].get("kind"), bool)
        ]
        return [
            {**body, "id": doc_id, "_rev": rev}
            for doc_id, body, rev in _ordered(found, "surveyDate", created_desc=False)
        ]

    def _answer_N1QL_WEIGHTS(self, params: dict[str, Any]) -> list[Any]:
        """``createdAt`` in ``[$start, $end]``, ``ORDER BY createdAt``; ``{id, <bucket>: body}``."""
        found = [
            item
            for item in self._typed("Weight", params["owner"], not_sync_rev=False)
            if _in_range(item[1].get("createdAt"), params["start"], params["end"])
        ]
        return [{"id": doc_id, BUCKET: dict(body)} for doc_id, body, _ in _ordered(found, None, False)]

    def _answer_N1QL_FITBIT_WEIGHTS(self, params: dict[str, Any]) -> list[Any]:
        """``fitbitDate`` in ``[$startDate, $endDate]``, ``fitbitDate, createdAt``."""
        found = [
            item
            for item in self._typed("FitbitWeight", params["owner"], not_sync_rev=False)
            if _in_range(item[1].get("fitbitDate"), params["startDate"], params["endDate"])
        ]
        return [
            {"id": doc_id, BUCKET: dict(body)}
            for doc_id, body, _ in _ordered(found, "fitbitDate", created_desc=False)
        ]

    # ------------------------------------------------------------------ #
    # fitToThriveMind's statements (11-15), by exact text
    # ------------------------------------------------------------------ #

    def _answer_N1QL_CONDITIONS_FOR_PARTICIPANT(self, params: dict[str, Any]) -> list[Any]:
        """``createdAt`` in ``[$start, $end]``, ``ORDER BY createdAt DESC``; ``SELECT *`` rows."""
        found = [
            item
            for item in self._typed("Condition", params["owner"])
            if _in_range(item[1].get("createdAt"), params["start"], params["end"])
        ]
        return [
            {BUCKET: dict(body), "id": doc_id, "_rev": rev}
            for doc_id, body, rev in _ordered(found, None, created_desc=True)
        ]

    def _posts(self, params: dict[str, Any], conversation: bool) -> list[Any]:
        found = [
            item
            for item in self._typed("Post", params["owner"], not_sync_rev=False)
            if params["channel"] in (item[1].get("channels") or [])
            and (not conversation or item[1].get("conversationId") == params["conversationId"])
        ]
        return [{**body, "id": doc_id, "_rev": rev} for doc_id, body, rev in _ordered(found, None, True)[:1]]

    def _answer_N1QL_LAST_POST(self, params: dict[str, Any]) -> list[Any]:
        """``$channel IN channels``, ``ORDER BY createdAt DESC LIMIT 1``; body, ``id`` and ``_rev``."""
        return self._posts(params, conversation=False)

    def _answer_N1QL_LAST_POST_IN_CONVO(self, params: dict[str, Any]) -> list[Any]:
        """As ``N1QL_LAST_POST``, also ``conversationId=$conversationId``."""
        return self._posts(params, conversation=True)

    def _answer_N1QL_CONVERSATIONS(self, params: dict[str, Any]) -> list[Any]:
        """Every Conversation (any owner) with ``$channel`` in ``channels``, ``ORDER BY kind, createdAt``."""
        found = [
            (doc_id, body, rev)
            for doc_id, (body, rev) in self.docs.items()
            if body.get("type") == "Conversation" and params["channel"] in (body.get("channels") or [])
        ]
        found.sort(key=lambda item: _num(item[1].get("createdAt")))
        found.sort(key=lambda item: _num(item[1].get("kind")))
        return [{**body, "id": doc_id, "_rev": rev} for doc_id, body, rev in found]
