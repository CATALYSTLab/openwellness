"""Structural proof that every deployed write route is guarded.

The only unauthenticated write surface is the six ``/v1/auth:*`` routes and
the externally registered event-handler contracts (HOOK-01/02), which answer
Sync Gateway and vendor webhooks exactly as frame's ``auth: false`` routes do.

A third, reviewed category is bridge-guarded: the Google Health internal links
route (opserver Phase 16) and internal revocations route (opserver Phase 17.3)
take a per-request bridge JWT from frame through ``require_bridge_credential``
instead of a ``require_write_principal`` bearer. Neither is unauthenticated and
edge never routes their paths.

A fourth category is frame-session-guarded: frame's deprecated routes that
ow serves at frame's paths (``openwellness_api.compat``, COMPAT-02, D-06)
authenticate with frame's ``Authorization: Basic`` session through
``require_frame_session``, never with a ``require_write_principal`` bearer.
"""

from __future__ import annotations

from typing import Final

from fastapi.dependencies.utils import get_flat_dependant
from fastapi.routing import APIRoute

from openwellness_api.compat.shared.frame_session import require_frame_session
from openwellness_api.deps.principal import (
    ALLOW_UNAUTHENTICATED,
    READ_ONLY,
    WRITE_METHODS,
    require_write_principal,
)
from openwellness_api.google_health.bridge import require_bridge_credential
from openwellness_api.main import create_app


EXPECTED_EXEMPTIONS = {
    "/v1/auth:sendLoginCode",
    "/v1/auth:verifyLoginCode",
    "/v1/auth:sendRegistrationCode",
    "/v1/auth:verifyRegistrationCode",
    "/v1/auth:refreshToken",
    "/v1/auth:revokeToken",
    # Sync Gateway webhooks (HOOK-01) and the hapi-404 catch-all for every
    # other URI under the SG prefix.
    "/api/eventHandlers/activity",
    "/api/eventHandlers/fitbitHeartRecord",
    "/api/eventHandlers/post",
    "/api/eventHandlers/weight",
    # The ActiGraph webhook and handshake (HOOK-02, D-17: frame's trust model).
    "/api/eventHandlers/actigraph",
    "/api/eventHandlers{rest:path}",
    # The Google Health notification receiver (GHA-02). Google's subscriber
    # handshake posts once with the configured Authorization secret and once
    # without it, expecting 401, so the route checks the secret and the
    # GOOGLE-HEALTH-API-SIGNATURE itself instead of a bearer principal.
    "/api/googleHealth/notifications",
    # The compat hapi-404 catch-alls, one per ported prefix (COMPAT-02):
    # frame answers 404 before 401 on a path it has no route for.
    "/api/api{rest:path}",
    "/api/platformInformations{rest:path}",
    "/api/admin-groups{rest:path}",
    "/api/apps{rest:path}",
    "/api/statuses{rest:path}",
    "/api/studyComponents{rest:path}",
    "/api/fitbit{rest:path}",
    "/api/summary{rest:path}",
    "/api/studies{rest:path}",
    "/api/admins{rest:path}",
    "/api/pages{rest:path}",
    "/api/contact{rest:path}",
    # R2 (11-08): /api/accounts retired rows answer hapi's 404 here.
    "/api/accounts{rest:path}",
    # D-10: frame's auth: false Fitbit webhook receiver, now a 410 Gone that
    # reads nothing (11-07, T-11-24).
    "/api/fitbit/webhook-receiver",
}

EVENT_HANDLER_PREFIX = "/api/eventHandlers"

# POST custom methods that only read (see READ_ONLY in deps/principal.py).
EXPECTED_READ_ONLY = {
    "/v1/conversations:search",
    "/v1/studies:lookup",
}

# Routes guarded by the frame -> ow bridge JWT (opserver Phase 16, D-01..D-03;
# Phase 17.3, D-12).
EXPECTED_BRIDGE_GUARDED = {
    "/internal/googleHealth/links",
    "/internal/googleHealth/revocations",
}


# Frame-contract write routes guarded by frame's session (D-06), as
# (path, method). Never also behind require_write_principal.
EXPECTED_FRAME_SESSION_GUARDED: Final = {("/api/participants", "POST")}


def _write_routes() -> list[APIRoute]:
    return [
        route
        for route in create_app().routes
        if isinstance(route, APIRoute)
        and route.methods
        and route.methods.intersection(WRITE_METHODS)
    ]


def test_every_write_route_is_guarded_or_explicitly_exempt() -> None:
    unguarded: list[str] = []
    exempt: set[str] = set()
    read_only: set[str] = set()
    bridge_guarded: set[str] = set()
    frame_session_guarded: set[tuple[str, str]] = set()

    for route in _write_routes():
        extra = route.openapi_extra or {}
        if extra.get(ALLOW_UNAUTHENTICATED):
            exempt.add(route.path)
            continue
        if extra.get(READ_ONLY):
            read_only.add(route.path)
            continue
        if any(
            dependency.call is require_bridge_credential
            for dependency in route.dependant.dependencies
        ):
            bridge_guarded.add(route.path)
            continue
        flat = get_flat_dependant(route.dependant).dependencies
        if any(dependency.call is require_frame_session for dependency in flat):
            if any(dependency.call is require_write_principal for dependency in flat):
                unguarded.append(f"{sorted(route.methods)} {route.path} (frame session AND bearer)")
            for method in route.methods.intersection(WRITE_METHODS):
                frame_session_guarded.add((route.path, method))
            continue
        if not any(
            dependency.call is require_write_principal
            for dependency in route.dependant.dependencies
        ):
            unguarded.append(f"{sorted(route.methods)} {route.path}")

    assert unguarded == [], unguarded
    assert exempt == EXPECTED_EXEMPTIONS
    assert read_only == EXPECTED_READ_ONLY
    assert bridge_guarded == EXPECTED_BRIDGE_GUARDED
    assert frame_session_guarded == EXPECTED_FRAME_SESSION_GUARDED


def test_frame_session_guarded_routes_never_carry_the_bearer_guard() -> None:
    routes = {
        (route.path, method): route
        for route in create_app().routes
        if isinstance(route, APIRoute)
        for method in (route.methods or set())
    }
    for key in EXPECTED_FRAME_SESSION_GUARDED:
        assert key in routes, key
        route = routes[key]
        flat = get_flat_dependant(route.dependant).dependencies
        assert any(dependency.call is require_frame_session for dependency in flat)
        assert not any(dependency.call is require_write_principal for dependency in flat)
        assert not (route.openapi_extra or {}).get(ALLOW_UNAUTHENTICATED)


def test_bridge_guarded_route_is_neither_unauthenticated_nor_write_principal() -> None:
    routes = [
        route
        for route in create_app().routes
        if isinstance(route, APIRoute) and route.path in EXPECTED_BRIDGE_GUARDED
    ]
    assert {route.path for route in routes} == EXPECTED_BRIDGE_GUARDED
    for route in routes:
        extra = route.openapi_extra or {}
        assert not extra.get(ALLOW_UNAUTHENTICATED)
        assert not extra.get(READ_ONLY)
        assert not any(
            dependency.call is require_write_principal
            for dependency in get_flat_dependant(route.dependant).dependencies
        )
        assert any(
            dependency.call is require_bridge_credential
            for dependency in route.dependant.dependencies
        )


def test_the_route_inventory_has_not_silently_shrunk() -> None:
    """The guard assertion also passes for an empty app, so count independently."""
    assert len(_write_routes()) >= 210


def test_event_handler_routes_carry_no_write_guard() -> None:
    """HOOK-02 containment: no credential dependency on an event-handler route."""
    event_routes = [
        route
        for route in create_app().routes
        if isinstance(route, APIRoute) and route.path.startswith(EVENT_HANDLER_PREFIX)
    ]
    assert event_routes, "the event-handler router is not mounted"

    guarded = [
        route.path
        for route in event_routes
        if any(
            dependency.call is require_write_principal
            for dependency in get_flat_dependant(route.dependant).dependencies
        )
        or route.dependencies
    ]
    assert guarded == []
    assert all(
        (route.openapi_extra or {}).get(ALLOW_UNAUTHENTICATED) for route in event_routes
    )
