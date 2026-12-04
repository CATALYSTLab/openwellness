"""hapi's route precedence reproduced by registration order (Pitfall 3).

hapi picks the most specific route for a (method, path), literal segments
before ``{param}`` ones, whatever the registration order. Starlette takes
the first full match in registration order, and treats a path match with
the wrong method as partial and keeps scanning. So ow answers as frame does
only if, among compat routes, every literal route is registered before an
overlapping ``{param}`` route sharing a method, and each prefix's hapi-404
catch-all comes after every route under that prefix, longest prefix first.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.responses import Response
from starlette.routing import BaseRoute

from openwellness_api.compat import CATCH_ALL_PREFIXES
from openwellness_api.main import create_app

HAPI_JSON: Final = "application/json; charset=utf-8"
CATCH_ALL_SUFFIX: Final = "{rest:path}"


def _is_param(segment: str) -> bool:
    return segment.startswith("{") and segment.endswith("}")


def _is_catch_all(route: APIRoute) -> bool:
    return route.path.endswith(CATCH_ALL_SUFFIX) and route.path[: -len(CATCH_ALL_SUFFIX)] in CATCH_ALL_PREFIXES


def _first_literal_param_split(a: list[str], b: list[str]) -> int | None:
    """Where two same-depth templates first split literal-vs-param, if they overlap.

    They overlap when some path matches both: every position is equal or has
    a param on at least one side. The answer is the first position where one
    side is a literal and the other a param; ``None`` if they cannot overlap
    or never split that way.
    """
    split: int | None = None
    for k, (x, y) in enumerate(zip(a, b, strict=True)):
        if _is_param(x) and _is_param(y):
            continue
        if _is_param(x) != _is_param(y):
            if split is None:
                split = k
            continue
        if x != y:
            return None
    return split


def ordering_violations(routes: Sequence[BaseRoute]) -> list[str]:
    """Pairs where a ``{param}`` route is registered before an overlapping literal one."""
    api = [
        route
        for route in routes
        if isinstance(route, APIRoute) and ":path}" not in route.path
    ]
    found: list[str] = []
    for i, first in enumerate(api):
        a = first.path.strip("/").split("/")
        for second in api[i + 1 :]:
            b = second.path.strip("/").split("/")
            if len(a) != len(b):
                continue
            shared = (first.methods or set()) & (second.methods or set())
            if not shared:
                continue
            k = _first_literal_param_split(a, b)
            if k is not None and _is_param(a[k]):
                found.append(f"{sorted(shared)} {first.path} registered before {second.path}")
    return found


def _compat_routes() -> list[BaseRoute]:
    return [
        route
        for route in create_app().routes
        if isinstance(route, APIRoute)
        and (any(route.path.startswith(p) for p in CATCH_ALL_PREFIXES) or route.path == "/api/participants")
    ]


async def _ok() -> Response:
    return Response("ok")


def _router(paths: list[tuple[str, str]]) -> APIRouter:
    router = APIRouter()
    for method, path in paths:
        router.add_api_route(path, _ok, methods=[method], name=f"{method} {path}")
    return router


def test_literal_before_param() -> None:
    assert ordering_violations(_compat_routes()) == []


def test_the_ordering_check_is_not_vacuous() -> None:
    misordered = _router([("GET", "/api/zz/{id}"), ("GET", "/api/zz/my")])
    assert ordering_violations(misordered.routes) == [
        "['GET'] /api/zz/{id} registered before /api/zz/my"
    ]
    deeper = _router([("PATCH", "/api/zz/{id}/x"), ("PATCH", "/api/zz/docs/x")])
    assert len(ordering_violations(deeper.routes)) == 1

    in_order = _router([("GET", "/api/zz/my"), ("GET", "/api/zz/{id}")])
    assert ordering_violations(in_order.routes) == []
    # Different methods: Starlette's partial match keeps scanning, so the
    # order cannot change the handler.
    other_method = _router([("DELETE", "/api/zz/{id}"), ("GET", "/api/zz/my")])
    assert ordering_violations(other_method.routes) == []
    # Templates no path can match both.
    disjoint = _router([("GET", "/api/zz/{id}/a"), ("GET", "/api/zz/my/b")])
    assert ordering_violations(disjoint.routes) == []


def test_catch_alls_last() -> None:
    routes = [route for route in create_app().routes if isinstance(route, APIRoute)]
    index = {id(route): n for n, route in enumerate(routes)}
    catch_alls = [route for route in routes if _is_catch_all(route)]
    assert {route.path for route in catch_alls} == {p + CATCH_ALL_SUFFIX for p in CATCH_ALL_PREFIXES}

    late: list[str] = []
    for catch_all in catch_alls:
        prefix = catch_all.path[: -len(CATCH_ALL_SUFFIX)]
        for route in routes:
            if route is catch_all or _is_catch_all(route):
                continue
            if route.path.startswith(prefix) and index[id(route)] > index[id(catch_all)]:
                late.append(f"{route.path} after {catch_all.path}")
    assert late == []

    lengths = [len(route.path) for route in sorted(catch_alls, key=lambda r: index[id(r)])]
    assert lengths == sorted(lengths, reverse=True)


@pytest.mark.parametrize("prefix", CATCH_ALL_PREFIXES)
def test_unknown_method_is_hapi_404(compat_client: TestClient, prefix: str) -> None:
    resp = compat_client.patch(f"{prefix}/zzz")
    assert resp.status_code == 404, resp.text
    assert resp.headers["content-type"] == HAPI_JSON
    assert resp.json() == {"statusCode": 404, "error": "Not Found", "message": "Not Found"}


def test_a_wrong_method_on_a_real_compat_path_is_hapi_404_not_405(compat_client: TestClient) -> None:
    # GET /api/studies/{id} exists; PATCH on the same path is a partial match
    # that falls through to the catch-all, as hapi answers 404.
    resp = compat_client.patch("/api/studies/5f0000000000000000000001")
    assert resp.status_code == 404
    assert resp.json()["message"] == "Not Found"
