"""mongo-models 3.0.4 ``pagedFind``, ``sortAdapter`` and ``fieldsAdapter``.

Frame pins ``mongo-models`` 3.0.4 (``api/npm-shrinkwrap.json``, integrity
``sha512-IRivu2LF...``); the source was read from that npm tarball.
``pagedFind(filter, page, limit, options)``:

- runs ``count(filter)`` (``countDocuments``) and
  ``find(filter, {...options, limit, skip: (page - 1) * limit})``;
- answers ``{data, pages: {current, prev, hasPrev, next, hasNext, total},
  items: {limit, begin, end, total}}`` with ``begin = page*limit - limit +
  1``, ``end = page*limit``, ``pages.total = Math.ceil(total / limit)``,
  ``next = current + 1``, ``hasNext = next <= pages.total``, ``prev =
  current - 1``, ``hasPrev = prev !== 0``, then ``begin`` and ``end``
  clamped to ``items.total``.

The arithmetic is JavaScript's: ``Math.ceil(n / 0)`` is ``Infinity`` (or
``NaN`` for ``0 / 0``), which ``JSON.stringify`` writes as ``null`` and
which compares false.

frame's ``mongodb`` 3.7.4 driver then shapes the find command
(``lib/collection.js`` ``find``, ``lib/core/wireprotocol/query.js``): a falsy
skip or limit (0) is not sent, so ``limit=0`` returns every document; a
negative limit is sent as its absolute value with ``singleBatch``; a
negative skip reaches the server, which refuses it (hapi's 500).
[ASSUMED, MongoDB 4.0 as on staging] the server reads ``skip`` and
``limit`` with ``numberLong()``, so a fractional value truncates toward
zero; MongoDB 4.4+ refuses a fraction instead (Phase 19 moves to 8.0).
"""

from __future__ import annotations

import math
import re
from typing import Any, Final

__all__ = ["MongoRefuses", "fields_adapter", "paged_find", "sort_adapter"]

_WHITESPACE: Final = re.compile(r"\s+")


class MongoRefuses(ValueError):
    """The server would refuse frame's find for this client input (a 500)."""


def sort_adapter(sorts: str) -> dict[str, int]:
    """``MongoModels.sortAdapter``: ``'name -_id'`` -> ``{name: 1, _id: -1}``."""
    document: dict[str, int] = {}
    for sort in _WHITESPACE.split(sorts):
        if sort:
            order = -1 if sort[0] == "-" else 1
            document[sort[1:] if order == -1 else sort] = order
    return document


def fields_adapter(fields: str) -> dict[str, bool]:
    """``MongoModels.fieldsAdapter``: ``'name -x'`` -> ``{name: true, x: false}``."""
    document: dict[str, bool] = {}
    for field in _WHITESPACE.split(fields):
        if field:
            include = field[0] != "-"
            document[field if include else field[1:]] = include
    return document


def _js_ceil_div(count: int, limit: int | float) -> int | float:
    """``Math.ceil(count / limit)`` with JavaScript's division by zero."""
    if limit == 0:
        return math.nan if count == 0 else math.inf
    quotient = count / limit
    return math.ceil(quotient)


def _find(
    collection: Any,
    flt: dict[str, Any],
    skip: int | float,
    limit: int | float,
    sort: dict[str, int] | None,
    projection: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    # ``options.skip ? options.skip : 0`` and the same for limit.
    skip_sent = math.trunc(skip) if skip else 0
    if skip_sent < 0:
        raise MongoRefuses("Skip value must be non-negative")
    # Signed: PyMongo sends a negative limit as ``limit: abs(n)`` with
    # ``singleBatch: true`` and no ``batchSize``, the command frame's driver
    # builds, so the server closes the cursor after its first batch.
    limit_sent = math.trunc(limit) if limit else 0
    cursor = collection.find(flt, projection, skip=skip_sent, limit=limit_sent)
    if sort:
        cursor = cursor.sort(list(sort.items()))
    return list(cursor)


def paged_find(
    collection: Any,
    flt: dict[str, Any],
    page: int | float,
    limit: int | float,
    *,
    sort: dict[str, int] | None = None,
    projection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """``Model.pagedFind(flt, page, limit, {sort, projection})``.

    ``data`` holds the raw documents; the caller builds them the way the
    model does (``new Model(doc)``). Raises :class:`MongoRefuses` where the
    server would refuse the find, and lets any other read error propagate.
    """
    pages: dict[str, Any] = {
        "current": page,
        "prev": 0,
        "hasPrev": False,
        "next": 0,
        "hasNext": False,
        "total": 0,
    }
    items: dict[str, Any] = {
        "limit": limit,
        "begin": page * limit - limit + 1,
        "end": page * limit,
        "total": 0,
    }
    output: dict[str, Any] = {"data": None, "pages": pages, "items": items}
    count = collection.count_documents(flt)
    output["data"] = _find(collection, flt, (page - 1) * limit, limit, sort, projection)
    items["total"] = count
    pages["total"] = _js_ceil_div(count, limit)
    pages["next"] = page + 1
    pages["hasNext"] = pages["next"] <= pages["total"]
    pages["prev"] = page - 1
    pages["hasPrev"] = pages["prev"] != 0
    if items["begin"] > count:
        items["begin"] = count
    if items["end"] > count:
        items["end"] = count
    return output
