"""Read batch R1 at frame's paths, through ``create_app()`` (11-07).

R1 follows ``11-ROUTE-INVENTORY.md`` (opserver Phase 11), not the default
membership 11-07 was planned with: the operator moved the five sweep groups
to R2 on 2026-12-07, and ``/api/contact`` came in from 11.1. R1 is:

- ``GET /api/api`` (row 27, ``port``): frame's ``api/server/api/main.js``,
  ``auth: false``, served from ``compat/shared/welcome.py`` (D-21: its
  permanent caller, ``scripts/smoke_edge.sh``, is neither half's client).

Every case goes through the real app's routing: the compat router, the
``HapiReply`` exception handler and the catch-alls.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

JSON_UTF8 = "application/json; charset=utf-8"

NOT_FOUND_ROUTE = {"statusCode": 404, "error": "Not Found", "message": "Not Found"}
NOT_FOUND_BYTES = b'{"statusCode":404,"error":"Not Found","message":"Not Found"}'

WELCOME_BYTES = b'{"message":"Welcome to the API."}'


# --------------------------------------------------------------------------- #
# GET /api/api (row 27)
# --------------------------------------------------------------------------- #


def test_welcome_answers_frames_exact_body_without_authentication(
    compat_client: TestClient,
) -> None:
    resp = compat_client.get("/api/api")

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.content == WELCOME_BYTES


@pytest.mark.parametrize(
    "authorization",
    ["Basic", "Basic !!!not-base64!!!", "Bearer not.a.jwt", "garbage"],
)
def test_welcome_ignores_credentials_as_an_auth_false_route_does(
    compat_client: TestClient, authorization: str
) -> None:
    resp = compat_client.get("/api/api", headers={"Authorization": authorization})

    assert resp.status_code == 200
    assert resp.content == WELCOME_BYTES


def test_welcome_carries_hapis_headers(compat_client: TestClient) -> None:
    resp = compat_client.get("/api/api")

    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["strict-transport-security"] == "max-age=15768000"


def test_a_path_below_welcome_answers_the_catch_all_404(compat_client: TestClient) -> None:
    resp = compat_client.get("/api/api/zzz")

    assert resp.status_code == 404
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.content == NOT_FOUND_BYTES


def test_head_on_welcome_is_hapis_automatic_head(compat_client: TestClient) -> None:
    resp = compat_client.head("/api/api")

    assert resp.status_code == 200
    assert resp.content == b""
    assert resp.headers["content-type"] == JSON_UTF8


def test_post_on_welcome_answers_the_catch_all_404(compat_client: TestClient) -> None:
    """hapi has no POST /api/api route: 404, not FastAPI's 405."""
    resp = compat_client.post("/api/api", json={})

    assert resp.status_code == 404
    assert resp.json() == NOT_FOUND_ROUTE


def test_welcome_is_marked_unauthenticated() -> None:
    from fastapi.routing import APIRoute

    from openwellness_api.deps.principal import ALLOW_UNAUTHENTICATED
    from openwellness_api.main import create_app

    routes = [
        route
        for route in create_app().routes
        if isinstance(route, APIRoute) and route.path == "/api/api"
    ]
    assert routes, "GET /api/api is not mounted"
    for route in routes:
        assert (route.openapi_extra or {}).get(ALLOW_UNAUTHENTICATED) is True
        assert route.methods == {"GET", "HEAD"}
