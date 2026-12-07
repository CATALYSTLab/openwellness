"""What the compat routes need, on ``app.state.compat_deps``.

Set in the lifespan (``main.py``) from the handles the app already opens:
frame's Mongo database (the core collection repository, indexable by
collection name) and the Couchbase bucket of the entity repository. Tests
install mongomock and a fixed clock instead.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from starlette.requests import Request


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class CompatDeps:
    """``db`` is frame's Mongo database, indexable by collection name.

    ``bucket`` is the Couchbase SDK bucket, or ``None`` where no compat
    route reads Couchbase. ``clock`` stamps ``sessions.lastActive``.
    ``cluster`` is the Couchbase cluster the bucket belongs to, for the
    compat N1QL reads (``GET /api/summary``'s weights); ``None`` makes those
    reads answer 500.
    """

    db: Any
    bucket: Any
    clock: Callable[[], datetime] = _utc_now
    cluster: Any = None


def get_compat_deps(request: Request) -> CompatDeps:
    deps: CompatDeps = request.app.state.compat_deps
    return deps
