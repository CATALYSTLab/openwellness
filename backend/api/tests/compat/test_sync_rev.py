"""Sync Gateway's old-revision copies, dropped in Python and not in N1QL (D-11).

frame's statements end ``AND meta().id NOT LIKE "_sync:rev%"``. Any predicate
on ``META().id`` makes Couchbase add a ``#primary`` index scan to the plan,
which D-11 forbids (opserver 11-LIVE-EVIDENCE.md, E18).
"""

from __future__ import annotations

import re
from typing import Any

import pytest


@pytest.mark.parametrize(
    ("doc_id", "expected"),
    [
        ("_sync:rev:abc:34:2-def", True),
        ("_sync:rev", True),
        ("_sync:revision", True),
        # LIKE's "_" is any one character, so frame drops these too.
        ("xsync:rev:abc", True),
        ("\nsync:rev:abc", True),
        ("_sync:re", False),
        ("sync:rev:abc", False),
        ("a_sync:rev:abc", False),
        ("_SYNC:REV:abc", False),
        ("5a0c3e2b9f1d4c0012345678", False),
        ("", False),
        (None, False),
    ],
)
def test_is_rev_copy_is_the_like_pattern(doc_id: Any, expected: bool) -> None:
    from openwellness_api.compat.shared.sync_rev import is_rev_copy

    assert is_rev_copy(doc_id) is expected


def test_without_rev_copies_keeps_the_order_and_the_rows() -> None:
    from openwellness_api.compat.shared.sync_rev import without_rev_copies

    rows = [{"id": "b"}, {"id": "_sync:rev:b:1-x"}, {"id": "a"}, {"other": 1}, None]

    assert without_rev_copies(rows) == [{"id": "b"}, {"id": "a"}, {"other": 1}, None]


def test_without_rev_copies_by_alias_removes_the_alias_and_reads_no_body_id() -> None:
    from openwellness_api.compat.shared.sync_rev import DOC_ID_ALIAS, without_rev_copies

    rows = [
        {"id": "_sync:rev:body", "name": "kept", DOC_ID_ALIAS: "s1"},
        {"id": "s2", "name": "dropped", DOC_ID_ALIAS: "_sync:rev:s2:1-x"},
    ]

    assert without_rev_copies(rows, DOC_ID_ALIAS) == [{"id": "_sync:rev:body", "name": "kept"}]


_USE_KEYS = re.compile(r"\bUSE\s+KEYS\s*\(", re.IGNORECASE)
_ID_FILTER = re.compile(r"meta\(\)\.id\s+(NOT\s+)?LIKE", re.IGNORECASE)


def _outside_key_subqueries(statement: str) -> str:
    """``statement`` without each ``USE KEYS (...)`` subquery, cut at its balanced closing parenthesis."""
    kept, at = [], 0
    for opening in _USE_KEYS.finditer(statement):
        if opening.start() < at:
            continue
        kept.append(statement[at : opening.start()])
        depth, at = 1, opening.end()
        while at < len(statement) and depth:
            depth += {"(": 1, ")": -1}.get(statement[at], 0)
            at += 1
    kept.append(statement[at:])
    return "".join(kept)


def _filters_by_document_id(statement: str) -> bool:
    return bool(_ID_FILTER.search(_outside_key_subqueries(statement)))


@pytest.mark.parametrize(
    ("statement", "filters"),
    [
        ('SELECT * FROM k WHERE type="Weight" AND meta().id NOT LIKE "_sync:rev%"', True),
        ('SELECT RAW d FROM k d USE KEYS (SELECT RAW meta().id FROM k WHERE meta().id NOT LIKE "_sync:rev%")', False),
        (
            'SELECT * FROM k USE KEYS (SELECT RAW meta().id FROM k WHERE type="Weight") '
            'WHERE meta().id NOT LIKE "_sync:rev%"',
            True,
        ),
        ('SELECT * FROM k use keys (SELECT RAW meta().id FROM k WHERE (a = 1)) WHERE b = 2', False),
        ('SELECT * FROM k USE KEYS (\n  SELECT RAW meta().id FROM k\n)\nWHERE META().id LIKE "x%"', True),
    ],
)
def test_the_guard_skips_only_the_key_subquery(statement: str, filters: bool) -> None:
    assert _filters_by_document_id(statement) is filters


def test_no_statement_filters_by_document_id_outside_a_key_subquery() -> None:
    """Inside ``USE KEYS (SELECT RAW ...)`` the filter plans on a secondary index alone (E18)."""
    from openwellness_api.compat.shared import n1ql_explain

    offenders = [name for _, name, statement in n1ql_explain.collect() if _filters_by_document_id(statement)]

    assert offenders == []
