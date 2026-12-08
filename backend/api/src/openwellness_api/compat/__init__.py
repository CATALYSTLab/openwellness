"""frame's deprecated routes served by ow at their literal frame paths.

Three packages (D-21): ``coachapp`` (routes only coachapp calls), ``mobile``
(routes only the participant apps call) and ``shared`` (the frame-session
dependency, hapi helpers, and routes with both callers). Each half is
demolished as a single directory delete when its trigger fires (D-22).

Import rule (research Pitfall 9, enforced by
``tests/compat/test_compat_boundary.py``): compat may import permanent code
(``event_handlers``, ``google_health``, ``deps``, ``openwellness_core``);
nothing outside compat imports compat, apart from ``main.py`` calling
``build_compat_router()`` and ``install_compat_deps()``. The halves never
import each other, and ``shared`` imports neither.

D-22: either half may be missing (its directory deleted). This module
imports each half optionally, so ``create_app()`` still imports and serves
without it; the boundary test proves it on a copy of the source tree.

Routes ship dark (D-19): ``create_app()`` includes them, and the edge route
table decides when a prefix reaches them.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from datetime import datetime
from types import ModuleType
from typing import Any, Final

from fastapi import APIRouter

from . import shared
from .shared.deps import CompatDeps
from .shared.routing import catch_all_router

__all__ = ["CATCH_ALL_PREFIXES", "build_compat_router", "install_compat_deps"]


def _optional_half(name: str) -> ModuleType | None:
    """Import ``compat.<name>``, or ``None`` when its directory is gone.

    D-22: a half is demolished by deleting its directory, so only a
    ``ModuleNotFoundError`` for that half's own module means "deleted". A
    missing module anywhere else (a broken import inside the half) re-raises.
    """
    module = f"{__name__}.{name}"
    try:
        return importlib.import_module(module)
    except ModuleNotFoundError as exc:
        if exc.name != module:
            raise
        return None


coachapp: Final = _optional_half("coachapp")
mobile: Final = _optional_half("mobile")

# The edge route-table prefixes Phase 11 ports. Each gets a hapi-404
# catch-all registered after every group route, longest prefix first.
CATCH_ALL_PREFIXES: Final[tuple[str, ...]] = (
    "/api/api",
    "/api/platformInformations",
    "/api/admin-groups",
    "/api/apps",
    "/api/statuses",
    "/api/studyComponents",
    "/api/fitbit",
    "/api/summary",
    "/api/studies",
    "/api/admins",
    "/api/pages",
    # R1 (11-07): frame's POST /api/contact is retired (inventory row 40,
    # D-09); no handler, so every request answers hapi's 404 here.
    "/api/contact",
    # R2 (11-08): GET /api/accounts/{id} is ported; the group's ten other
    # routes are retired (D-09) and answer hapi's 404 here.
    "/api/accounts",
)


def build_compat_router() -> APIRouter:
    """shared, then coachapp, then mobile, then the catch-alls.

    No (method, path) is in two packages (the boundary test), so the
    package order never changes which handler answers; only the catch-alls
    must come last.
    """
    router = APIRouter()
    router.include_router(shared.build_router())
    for half in (coachapp, mobile):
        if half is not None:
            router.include_router(half.build_router())
    # Must stay last: every group route has to be matched before these.
    router.include_router(catch_all_router(CATCH_ALL_PREFIXES))
    return router


def install_compat_deps(
    state: Any,
    *,
    db: Any,
    bucket: Any,
    clock: Callable[[], datetime],
    cluster: Any = None,
) -> None:
    """Set what the compat routes read on ``app.state`` (lifespan only).

    ``compat_deps``: frame's Mongo database and the Couchbase bucket for
    every compat route and the frame-session dependency; ``clock`` stamps
    ``sessions.lastActive`` (D-05); ``cluster`` runs the compat N1QL reads.

    ``frame_participant_deps`` (coachapp half, ``POST /api/participants``):
    the same Mongo handle, and the SG admin repository built on first use
    from SYNC_GATEWAY_ADMIN_URL/SYNC_GATEWAY_DB. Unset keys log one WARNING
    naming them and make only that route answer 500 (T-10-39). Skipped when
    the coachapp half is deleted (D-22).
    """
    state.compat_deps = CompatDeps(db=db, bucket=bucket, clock=clock, cluster=cluster)
    if coachapp is not None:
        state.frame_participant_deps = coachapp.participants.build_frame_participant_deps(db=db)
