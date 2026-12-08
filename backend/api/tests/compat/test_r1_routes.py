"""Read batch R1 at frame's paths, through ``create_app()`` (11-07).

R1 follows ``11-ROUTE-INVENTORY.md`` (opserver Phase 11), not the default
membership 11-07 was planned with: the operator moved the five sweep groups
to R2 on 2026-12-07, and ``/api/contact`` came in from 11.1. R1 is:

- ``GET /api/api`` (row 27, ``port``): frame's ``api/server/api/main.js``,
  ``auth: false``, served from ``compat/shared/welcome.py`` (D-21: its
  permanent caller, ``scripts/smoke_edge.sh``, is neither half's client).
- the three ``/api/fitbit`` routes (rows 91-93, ``410``): frame's
  ``api/server/api/fitbits.js`` webhook routes, ``auth: false``. Legacy
  Fitbit was decommissioned on 2026-11-02, so ow answers D-10's 410 Gone
  Boom from ``compat/mobile/fitbit_gone.py`` and reads nothing.
- ``GET /api/platformInformations`` (row 140, ``port``): frame's
  ``api/server/api/platformInformations.js``, ``auth: false``,
  ``PlatformInformation.find()`` over the ``platformInformations``
  collection, served from ``compat/mobile/platform_informations.py``.
- ``POST /api/contact`` (row 40, ``retire``): no handler; the
  ``/api/contact`` catch-all answers frame's 404 (D-09).

Retired rows are transcribed from ``11-ROUTE-INVENTORY.md`` at opserver
commit ``INVENTORY_SHA`` (every row whose batch is R1 and disposition
``retire``), and ``R1_RETIRED_COUNT`` pins how many there are at that
commit. The R2 groups' retired rows (``/api/admin-groups``, ``/api/apps``,
``/api/statuses``, ``/api/studyComponents``, ``/api/accounts``) are tested
with R2 (11-08), not here.

Every case goes through the real app's routing: the compat router, the
``HapiReply`` exception handler and the catch-alls.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from .conftest import FrameSeed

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


# --------------------------------------------------------------------------- #
# /api/fitbit 410s (rows 91-93, D-10)
# --------------------------------------------------------------------------- #

GONE_BYTES = b'{"statusCode":410,"error":"Gone","message":"Legacy Fitbit is retired."}'

FITBIT_ROUTES = [
    pytest.param(91, "GET", "/api/fitbit/webhook", id="row91-GET-webhook"),
    pytest.param(92, "GET", "/api/fitbit/webhook-receiver", id="row92-GET-webhook-receiver"),
    pytest.param(93, "POST", "/api/fitbit/webhook-receiver", id="row93-POST-webhook-receiver"),
]


class Tripwire:
    """A datastore handle that records any use; the 410 routes must not touch it."""

    def __init__(self) -> None:
        self.touched: list[str] = []

    def __getattr__(self, name: str) -> Any:
        self.touched.append(name)
        raise AssertionError(f"datastore touched: {name}")

    def __getitem__(self, name: str) -> Any:
        self.touched.append(name)
        raise AssertionError(f"datastore touched: [{name}]")


def _snapshot(db: Any) -> dict[str, list[dict[str, Any]]]:
    return {name: list(db[name].find()) for name in sorted(db.list_collection_names())}


@pytest.mark.parametrize(("row", "method", "path"), FITBIT_ROUTES)
def test_fitbit_routes_answer_gone_with_frames_boom(
    compat_client: TestClient, row: int, method: str, path: str
) -> None:
    resp = compat_client.request(method, path)

    assert resp.status_code == 410, row
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.content == GONE_BYTES
    assert resp.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize(("row", "method", "path"), FITBIT_ROUTES)
@pytest.mark.parametrize(
    "authorization", ["Basic !!!not-base64!!!", "Bearer not.a.jwt", None]
)
def test_fitbit_routes_ignore_credentials(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    row: int,
    method: str,
    path: str,
    authorization: str | None,
) -> None:
    value = authorization if authorization is not None else frame_seed.root_session()

    resp = compat_client.request(method, path, headers={"Authorization": value})

    assert resp.status_code == 410, row
    assert resp.content == GONE_BYTES


@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("application/json", b'[{"collectionType":"activities","ownerId":"X"}]'),
        ("application/json", b"{not json"),
        ("text/plain", b"anything"),
    ],
)
def test_webhook_receiver_post_reads_and_writes_nothing(
    make_compat_client: Callable[[Callable[[FastAPI], None]], TestClient],
    frame_db: Any,
    content_type: str,
    body: bytes,
) -> None:
    """T-11-24: the 410 comes before the body is read; no store is touched."""
    from openwellness_api.compat.shared.deps import CompatDeps

    frame_db["participants"].insert_one({"_id": ObjectId(), "participantNumber": "P1"})
    before = _snapshot(frame_db)
    db_wire, bucket_wire = Tripwire(), Tripwire()

    def mount(app: FastAPI) -> None:
        app.state.compat_deps = CompatDeps(db=db_wire, bucket=bucket_wire)

    client = make_compat_client(mount)
    resp = client.post(
        "/api/fitbit/webhook-receiver",
        content=body,
        headers={"content-type": content_type},
    )

    assert resp.status_code == 410
    assert resp.content == GONE_BYTES
    assert db_wire.touched == []
    assert bucket_wire.touched == []
    assert _snapshot(frame_db) == before


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", "/api/fitbit/webhook-receiver"),
        ("POST", "/api/fitbit/webhook"),
        ("GET", "/api/fitbit/other"),
        ("GET", "/api/fitbit"),
    ],
)
def test_other_fitbit_paths_and_methods_answer_the_catch_all_404(
    compat_client: TestClient, method: str, path: str
) -> None:
    resp = compat_client.request(method, path)

    assert resp.status_code == 404
    assert resp.content == NOT_FOUND_BYTES


def test_fitbit_routes_are_marked_unauthenticated() -> None:
    from fastapi.routing import APIRoute

    from openwellness_api.deps.principal import ALLOW_UNAUTHENTICATED
    from openwellness_api.main import create_app

    found: set[tuple[str, str]] = set()
    for route in create_app().routes:
        if isinstance(route, APIRoute) and route.path in {
            "/api/fitbit/webhook",
            "/api/fitbit/webhook-receiver",
        }:
            assert (route.openapi_extra or {}).get(ALLOW_UNAUTHENTICATED) is True
            found.update((route.path, m) for m in route.methods or set())
    assert {
        ("/api/fitbit/webhook", "GET"),
        ("/api/fitbit/webhook-receiver", "GET"),
        ("/api/fitbit/webhook-receiver", "POST"),
    } <= found


def test_boom_410_reads_gone() -> None:
    from openwellness_api.event_handlers.hapi import boom

    resp = boom(410, "x")

    assert resp.status_code == 410
    assert resp.body == b'{"statusCode":410,"error":"Gone","message":"x"}'


# --------------------------------------------------------------------------- #
# GET /api/platformInformations (row 140, port)
# --------------------------------------------------------------------------- #


def test_platform_informations_lists_every_document_in_natural_order(
    compat_client: TestClient, frame_db: Any
) -> None:
    first, second = ObjectId(), ObjectId()
    frame_db["platformInformations"].insert_many(
        [
            {"_id": second, "iOSBuild": 412, "androidVCode": 97, "__v": 0},
            {
                "_id": first,
                "iOSBuild": 400.0,
                "androidVCode": -1,
                "updatedAt": datetime(2025, 3, 4, 5, 6, 7, 891000, tzinfo=UTC),
            },
        ]
    )

    resp = compat_client.get("/api/platformInformations")

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.content == (
        b'[{"_id":"' + str(second).encode() + b'","iOSBuild":412,"androidVCode":97,"__v":0},'
        b'{"_id":"' + str(first).encode() + b'","iOSBuild":400,"androidVCode":-1,'
        b'"updatedAt":"2025-03-04T05:06:07.891Z"}]'
    )


def test_platform_informations_with_no_documents_is_an_empty_array(
    compat_client: TestClient,
) -> None:
    resp = compat_client.get("/api/platformInformations")

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.content == b"[]"


@pytest.mark.parametrize("authorization", ["Basic !!!not-base64!!!", "Bearer not.a.jwt"])
def test_platform_informations_ignores_credentials(
    compat_client: TestClient, frame_db: Any, authorization: str
) -> None:
    frame_db["platformInformations"].insert_one({"iOSBuild": 1, "androidVCode": 2})

    resp = compat_client.get(
        "/api/platformInformations", headers={"Authorization": authorization}
    )

    assert resp.status_code == 200
    assert resp.json()[0]["iOSBuild"] == 1


def test_head_on_platform_informations_is_hapis_automatic_head(
    compat_client: TestClient,
) -> None:
    resp = compat_client.head("/api/platformInformations")

    assert resp.status_code == 200
    assert resp.content == b""


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/platformInformations/x"), ("POST", "/api/platformInformations")],
)
def test_other_platform_information_requests_answer_the_catch_all_404(
    compat_client: TestClient, method: str, path: str
) -> None:
    resp = compat_client.request(method, path)

    assert resp.status_code == 404
    assert resp.content == NOT_FOUND_BYTES


def test_platform_informations_read_failure_is_hapis_500(
    make_compat_client: Callable[[Callable[[FastAPI], None]], TestClient],
) -> None:
    from openwellness_api.compat.shared.deps import CompatDeps

    def mount(app: FastAPI) -> None:
        app.state.compat_deps = CompatDeps(db=Tripwire(), bucket=None)

    resp = make_compat_client(mount).get("/api/platformInformations")

    assert resp.status_code == 500
    assert resp.json() == {
        "statusCode": 500,
        "error": "Internal Server Error",
        "message": "An internal server error occurred",
    }


# --------------------------------------------------------------------------- #
# Retired R1 routes answer frame's 404 from their catch-all (D-09)
# --------------------------------------------------------------------------- #

# opserver commit of 11-ROUTE-INVENTORY.md the rows below come from.
INVENTORY_SHA = "19e7f9d3eb7235d57f8f9209f27cc801338e31d3"

# R1 rows with disposition ``retire`` in the inventory at INVENTORY_SHA.
R1_RETIRED_COUNT = 1

# (inventory row, method, concrete path). Path params would be a 24-hex
# dummy, or ``x`` where the param is not an id; row 40 has none.
R1_RETIRED_ROUTES: list[tuple[int, str, str]] = [
    (40, "POST", "/api/contact"),
]


def test_the_retired_list_matches_the_inventory_count() -> None:
    assert len(R1_RETIRED_ROUTES) == R1_RETIRED_COUNT
    assert len({row for row, _, _ in R1_RETIRED_ROUTES}) == R1_RETIRED_COUNT


@pytest.mark.parametrize(
    ("row", "method", "path"),
    [pytest.param(*r, id=f"row{r[0]}-{r[1]}-{r[2]}") for r in R1_RETIRED_ROUTES],
)
@pytest.mark.parametrize("with_session", [False, True], ids=["no-session", "root-session"])
def test_retired_r1_route_answers_frames_404(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    row: int,
    method: str,
    path: str,
    with_session: bool,
) -> None:
    headers = {"Authorization": frame_seed.root_session()} if with_session else {}

    resp = compat_client.request(method, path, headers=headers, json={"name": "x"})

    assert resp.status_code == 404, row
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.content == NOT_FOUND_BYTES
