"""``GET /api/studies/{id}`` at frame's path, through ``create_app()`` (COMPAT-02).

Frame's route (``api/server/api/studies.js`` 130-151): ``auth.scope:
'admin'``, ``pre: [Preware.requireAdminGroup('root')]``, then
``Study.findById`` answering the document, or ``Boom.notFound('Document not
found')``. A malformed id makes ``findById`` throw, which hapi renders as
its internal 500.

Every case goes through the real app's routing: the compat router, the
``HapiReply`` exception handler and the ``/api/studies`` catch-all.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from .conftest import FrameSeed

JSON_UTF8 = "application/json; charset=utf-8"

NOT_FOUND_DOC = {"statusCode": 404, "error": "Not Found", "message": "Document not found"}
NOT_FOUND_ROUTE = {"statusCode": 404, "error": "Not Found", "message": "Not Found"}
INTERNAL = {
    "statusCode": 500,
    "error": "Internal Server Error",
    "message": "An internal server error occurred",
}
MISSING_AUTH = {
    "statusCode": 401,
    "error": "Unauthorized",
    "message": "Missing authentication",
}
NOT_ROOT = {
    "statusCode": 403,
    "error": "Forbidden",
    "message": "Missing required group membership.",
}


def test_root_admin_reads_a_study_in_frames_json_shape(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    app_id = str(ObjectId())
    study_id = frame_seed.seed_study(
        name="Study McStudyface",
        appId=app_id,
        description=None,
        timeCreated=datetime(2016, 6, 20, 18, 35, 11, 96000, tzinfo=UTC),
        endInterventionWeek=12,
    )

    resp = compat_client.get(
        f"/api/studies/{study_id}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.json() == {
        "_id": study_id,
        "name": "Study McStudyface",
        "appId": app_id,
        "description": None,
        "timeCreated": "2016-06-20T18:35:11.096Z",
        "endInterventionWeek": 12,
    }


def test_json_keys_follow_the_stored_field_order(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    study_id = frame_seed.seed_study(endInterventionWeek=1, name="n", appId="a")

    resp = compat_client.get(
        f"/api/studies/{study_id}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert list(json.loads(resp.content)) == ["_id", "endInterventionWeek", "name", "appId"]


@pytest.mark.parametrize(
    "fields",
    [{"appId": "a", "tags": []}, {"appId": "a", "__v": 0}, {"name": "no appId"}, {"appId": ""}],
    ids=["unknown-key", "version-key", "missing-appId", "empty-appId"],
)
def test_a_stored_study_new_study_refuses_is_hapis_internal_500(
    compat_client: TestClient, frame_seed: FrameSeed, fields: dict[str, object]
) -> None:
    # mongo-models 3.0.4 findById builds ``new Study(doc)``, whose
    # constructor throws when the closed Joi schema refuses the document.
    study_id = frame_seed.seed_study(**fields)

    resp = compat_client.get(
        f"/api/studies/{study_id}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


def test_unknown_study_id_is_frames_document_not_found(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    resp = compat_client.get(
        f"/api/studies/{ObjectId()}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 404
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.content == b'{"statusCode":404,"error":"Not Found","message":"Document not found"}'
    assert resp.json() == NOT_FOUND_DOC


def test_a_study_id_that_is_not_an_object_id_is_hapis_internal_500(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    resp = compat_client.get(
        "/api/studies/not-hex",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 500
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.json() == INTERNAL


def test_no_authorization_header_is_missing_authentication(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    study_id = frame_seed.seed_study(appId="a")

    resp = compat_client.get(f"/api/studies/{study_id}")

    assert resp.status_code == 401
    assert resp.json() == MISSING_AUTH
    assert resp.headers["www-authenticate"] == "Basic"


def test_a_non_root_admin_is_refused_by_the_group_check(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    study_id = frame_seed.seed_study(appId="a")
    header = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    resp = compat_client.get(f"/api/studies/{study_id}", headers={"Authorization": header})

    assert resp.status_code == 403
    assert resp.json() == NOT_ROOT


@pytest.mark.parametrize(
    "path",
    [
        "/api/studies/x/y",
        # bare /api/studies is GET /api/studies since 11-08.
        "/api/studies/",
        "/api/studiesX",
    ],
)
def test_other_paths_under_the_prefix_are_hapis_404(
    compat_client: TestClient, frame_seed: FrameSeed, path: str
) -> None:
    resp = compat_client.get(
        path,
        headers={"Authorization": frame_seed.root_session()},
        follow_redirects=False,
    )

    assert resp.status_code == 404
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.json() == NOT_FOUND_ROUTE
    assert "location" not in resp.headers


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_a_method_with_no_route_is_hapis_404_never_405(
    compat_client: TestClient, frame_seed: FrameSeed, method: str
) -> None:
    study_id = frame_seed.seed_study(appId="a")

    resp = compat_client.request(
        method,
        f"/api/studies/{study_id}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 404
    assert resp.json() == NOT_FOUND_ROUTE


def test_every_phase_11_prefix_has_a_catch_all(compat_client: TestClient) -> None:
    from openwellness_api.compat import CATCH_ALL_PREFIXES

    assert len(CATCH_ALL_PREFIXES) == 13
    for prefix in CATCH_ALL_PREFIXES:
        resp = compat_client.get(prefix + "/no/such/route")
        assert resp.status_code == 404, prefix
        assert resp.json() == NOT_FOUND_ROUTE, prefix


def test_cors_exposes_the_headers_hapi_exposes(compat_client: TestClient) -> None:
    resp = compat_client.get(
        "/api/studies/x/y", headers={"Origin": "http://localhost:5173"}
    )

    exposed = {h.strip().lower() for h in resp.headers["access-control-expose-headers"].split(",")}
    assert {"www-authenticate", "server-authorization", "retry-after"} <= exposed
