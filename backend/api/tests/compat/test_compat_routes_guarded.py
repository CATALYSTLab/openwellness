"""Every compat route is behind frame's session or explicitly unauthenticated.

COMPAT-02, T-11-15: a compat route added later without
``require_frame_session`` and without the ``x-allow-unauthenticated``
marker (frame's ``auth: false``) fails here, for every method it serves.
D-06: no compat route is behind ow's bearer guard; compat authenticates the
way frame does, and ow's own tokens stay on ``/v1``.
"""

from __future__ import annotations

from typing import Final

from fastapi.dependencies.utils import get_flat_dependant
from fastapi.routing import APIRoute

from openwellness_api.compat import CATCH_ALL_PREFIXES
from openwellness_api.compat.shared.frame_session import require_frame_session
from openwellness_api.deps.principal import (
    ALLOW_UNAUTHENTICATED,
    get_principal,
    require_write_principal,
)
from openwellness_api.main import create_app

COMPAT_PACKAGE: Final = "openwellness_api.compat"

# Compat paths whose edge prefix has no catch-all yet, because the group has
# not been ported as a whole (``/api/participants``: only POST so far).
PREFIXLESS_COMPAT_PATHS: Final = {"/api/participants"}


def _under_a_compat_prefix(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in CATCH_ALL_PREFIXES)


def _from_compat(route: APIRoute) -> bool:
    module = getattr(route.endpoint, "__module__", "") or ""
    return module == COMPAT_PACKAGE or module.startswith(COMPAT_PACKAGE + ".")


def _compat_routes() -> list[APIRoute]:
    return [
        route
        for route in create_app().routes
        if isinstance(route, APIRoute)
        and (
            _under_a_compat_prefix(route.path)
            or route.path in PREFIXLESS_COMPAT_PATHS
            or _from_compat(route)
        )
    ]


def _calls(route: APIRoute) -> set[object]:
    return {dependency.call for dependency in get_flat_dependant(route.dependant).dependencies}


def test_the_compat_route_set_is_what_create_app_serves() -> None:
    routes = _compat_routes()
    keys = {(method, route.path) for route in routes for method in route.methods or ()}
    assert ("GET", "/api/studies/{id}") in keys
    assert ("POST", "/api/participants") in keys
    for prefix in CATCH_ALL_PREFIXES:
        assert ("PATCH", prefix + "{rest:path}") in keys


def test_every_compat_get_route_also_answers_head() -> None:
    """hapi serves HEAD for every GET route; without it HEAD reaches the 404."""
    missing = sorted(
        route.path
        for route in _compat_routes()
        if "GET" in (route.methods or ()) and "HEAD" not in (route.methods or ())
    )
    assert missing == []


def test_every_compat_route_is_guarded_or_marked() -> None:
    problems: list[str] = []
    for route in _compat_routes():
        guarded = require_frame_session in _calls(route)
        marked = bool((route.openapi_extra or {}).get(ALLOW_UNAUTHENTICATED))
        for method in sorted(route.methods or ()):
            if guarded and marked:
                problems.append(f"{method} {route.path}: both frame session and marker")
            elif not (guarded or marked):
                problems.append(f"{method} {route.path}: neither frame session nor marker")
    assert problems == []


def test_compat_routes_have_no_bearer_guard() -> None:
    bearer = {require_write_principal, get_principal}
    offenders = [
        f"{sorted(route.methods or ())} {route.path}"
        for route in _compat_routes()
        if _calls(route) & bearer or {d.dependency for d in route.dependencies} & bearer
    ]
    assert offenders == []


def test_every_compat_route_sits_under_a_catch_all_prefix_or_is_listed() -> None:
    """A new compat group must add its prefix to CATCH_ALL_PREFIXES (hapi's 404)."""
    stray = sorted(
        route.path
        for route in _compat_routes()
        if not _under_a_compat_prefix(route.path) and route.path not in PREFIXLESS_COMPAT_PATHS
    )
    assert stray == []
