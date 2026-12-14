"""Sync Gateway's old-revision copies, dropped after the read (D-11).

Sync Gateway keeps a replaced revision's body under the key
``_sync:rev:<id>:...``, with the document's own ``type`` and ``owner``, so
frame's statements end ``AND meta().id NOT LIKE "_sync:rev%"``. Couchbase
answers any top-level predicate on ``META().id`` with a second scan, over
``#primary``, intersected with the secondary index, and D-11 forbids a plan
that reads ``#primary`` (found by the EXPLAIN gate on staging, 2026-12-14).
``SUBSTR(META().id, ...)`` plans the same way. The statements here therefore
select the id and leave the predicate out, and :func:`without_rev_copies`
applies it to the rows. No such statement has a ``LIMIT``, so the rows left
are frame's.

A filter inside a ``USE KEYS (SELECT RAW META().id ...)`` subquery is not
affected: those plan on their secondary index alone.
"""

from __future__ import annotations

from typing import Any, Final

# For a ``SELECT {keyspace}.*`` statement, whose rows hold the body's own
# ``id`` (or none) and not the key: ``META().id AS _ow_doc_id``.
DOC_ID_ALIAS: Final = "_ow_doc_id"

_REST: Final = "sync:rev"


def is_rev_copy(doc_id: Any) -> bool:
    """``doc_id LIKE "_sync:rev%"``; LIKE's ``_`` is any one character."""
    return isinstance(doc_id, str) and doc_id.startswith(_REST, 1)


def without_rev_copies(rows: list[Any], id_key: str = "id") -> list[Any]:
    """``rows`` without the old-revision copies, in order.

    ``id_key`` names the row member holding ``META().id``. A
    :data:`DOC_ID_ALIAS` member is removed from the rows kept: frame's rows
    never had it.
    """
    kept: list[Any] = []
    for row in rows:
        if not isinstance(row, dict):
            kept.append(row)
            continue
        if is_rev_copy(row.get(id_key)):
            continue
        if id_key == DOC_ID_ALIAS:
            row = {key: value for key, value in row.items() if key != DOC_ID_ALIAS}
        kept.append(row)
    return kept
