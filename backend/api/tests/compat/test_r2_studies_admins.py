"""Read batch R2: ``GET /api/studies`` at frame's path, through ``create_app()`` (11-08).

The file keeps the plan's name, but the ``/api/admins`` reads are not here:
``11-ROUTE-INVENTORY.md`` (opserver ``19e7f9d``) moved ``/api/admins`` to
Phase 11.1 (W4), because its POST and DELETE have live hits.

Frame's route (``api/server/api/studies.js`` 65-101):

- ``auth.scope: 'admin'``, then the query ``validate`` block, then
  ``pre: [Preware.requireAdminGroup('root')]`` (hapi's lifecycle order:
  authenticate, scope, validation, pre);
- ``validate.query``: ``fields: Joi.string()``, ``sort:
  Joi.string().default('_id')``, ``limit: Joi.number().default(20)``,
  ``page: Joi.number().default(1)``, ``studyIds:
  Joi.array().items(Joi.string().length(24)).single()``. A failure answers
  production frame's fixed 400 (``api/server/fail-action.js``, Pitfall 6);
- the handler filters ``_id: {$in: studyIds.map(Mongodb.ObjectID)}``, passes
  ``request.query.fields`` to the driver as ``projection`` unchanged and
  ``Study.sortAdapter(sort)`` as ``sort``, and returns
  ``Study.pagedFind(query, page, limit, options)`` (mongo-models 3.0.4).

mongo-models builds every result with ``new Study(doc)``, which validates
the stored document against the model's closed Joi schema and throws on an
unknown key or a missing ``appId``: hapi's 500.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from openwellness_api.compat.shared.paged_find import paged_find

from .conftest import FrameSeed

JSON_UTF8 = "application/json; charset=utf-8"

BAD_REQUEST = {
    "statusCode": 400,
    "error": "Bad Request",
    "message": "Invalid request payload input",
}
INTERNAL = {
    "statusCode": 500,
    "error": "Internal Server Error",
    "message": "An internal server error occurred",
}
MISSING_AUTH = {"statusCode": 401, "error": "Unauthorized", "message": "Missing authentication"}
INSUFFICIENT_SCOPE = {"statusCode": 403, "error": "Forbidden", "message": "Insufficient scope"}
NOT_ROOT = {
    "statusCode": 403,
    "error": "Forbidden",
    "message": "Missing required group membership.",
}
NOT_FOUND_ROUTE = {"statusCode": 404, "error": "Not Found", "message": "Not Found"}

APP_ID = "5768374a41538f075174a3d0"
CREATED = datetime(2016, 6, 20, 18, 35, 11, 96000, tzinfo=UTC)


def _seed_studies(seed: FrameSeed, n: int) -> list[str]:
    """``n`` schema-valid studies, ``Study 00``.., in ascending ``_id`` order."""
    return [
        seed.seed_study(
            name=f"Study {i:02d}",
            appId=APP_ID,
            description=None,
            timeCreated=CREATED,
            endInterventionWeek=12,
        )
        for i in range(n)
    ]


def _get(client: TestClient, seed: FrameSeed, query: str = "", header: str | None = None) -> Any:
    auth = header if header is not None else seed.root_session()
    return client.get("/api/studies" + query, headers={"Authorization": auth})


# --------------------------------------------------------------------------- #
# pagedFind (mongo-models 3.0.4)
# --------------------------------------------------------------------------- #


def test_page_one_of_25_studies_is_frames_paged_find_body(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    ids = _seed_studies(frame_seed, 25)

    resp = _get(compat_client, frame_seed)

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    body = json.loads(resp.content)
    assert list(body) == ["data", "pages", "items"]
    assert body["pages"] == {
        "current": 1,
        "prev": 0,
        "hasPrev": False,
        "next": 2,
        "hasNext": True,
        "total": 2,
    }
    assert list(body["pages"]) == ["current", "prev", "hasPrev", "next", "hasNext", "total"]
    assert body["items"] == {"limit": 20, "begin": 1, "end": 20, "total": 25}
    assert list(body["items"]) == ["limit", "begin", "end", "total"]
    assert [d["_id"] for d in body["data"]] == ids[:20]
    assert body["data"][0] == {
        "_id": ids[0],
        "name": "Study 00",
        "appId": APP_ID,
        "description": None,
        "timeCreated": "2016-06-20T18:35:11.096Z",
        "endInterventionWeek": 12,
    }


def test_page_two_holds_the_last_five(compat_client: TestClient, frame_seed: FrameSeed) -> None:
    ids = _seed_studies(frame_seed, 25)

    resp = _get(compat_client, frame_seed, "?page=2")

    assert resp.status_code == 200
    body = resp.json()
    assert [d["_id"] for d in body["data"]] == ids[20:]
    assert body["pages"] == {
        "current": 2,
        "prev": 1,
        "hasPrev": True,
        "next": 3,
        "hasNext": False,
        "total": 2,
    }
    assert body["items"] == {"limit": 20, "begin": 21, "end": 25, "total": 25}


def test_numeric_strings_are_converted_as_joi_does(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    ids = _seed_studies(frame_seed, 7)

    resp = _get(compat_client, frame_seed, "?limit=3&page=3")

    assert resp.status_code == 200
    body = resp.json()
    assert [d["_id"] for d in body["data"]] == ids[6:]
    assert body["pages"] == {
        "current": 3,
        "prev": 2,
        "hasPrev": True,
        "next": 4,
        "hasNext": False,
        "total": 3,
    }
    assert body["items"] == {"limit": 3, "begin": 7, "end": 7, "total": 7}


def test_a_filter_matching_nothing_is_paged_finds_empty_body(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    _seed_studies(frame_seed, 3)

    resp = _get(compat_client, frame_seed, f"?studyIds={ObjectId()}")

    assert resp.status_code == 200
    assert resp.json() == {
        "data": [],
        "pages": {
            "current": 1,
            "prev": 0,
            "hasPrev": False,
            "next": 2,
            "hasNext": False,
            "total": 0,
        },
        # begin 1 and end 20 are clamped to the total, 0.
        "items": {"limit": 20, "begin": 0, "end": 0, "total": 0},
    }


def test_limit_zero_is_no_limit_and_an_infinite_page_total(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    # The driver sends no limit for 0 (``options.limit ? options.limit : 0``);
    # Math.ceil(3 / 0) is Infinity, which JSON.stringify writes as null.
    ids = _seed_studies(frame_seed, 3)

    resp = _get(compat_client, frame_seed, "?limit=0")

    assert resp.status_code == 200
    body = resp.json()
    assert [d["_id"] for d in body["data"]] == ids
    assert body["pages"] == {
        "current": 1,
        "prev": 0,
        "hasPrev": False,
        "next": 2,
        "hasNext": True,
        "total": None,
    }
    assert body["items"] == {"limit": 0, "begin": 1, "end": 0, "total": 3}


def test_page_zero_is_a_negative_skip_and_hapis_500(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    _seed_studies(frame_seed, 3)

    resp = _get(compat_client, frame_seed, "?page=0")

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


class _RecordingCollection:
    """Records the find arguments ``paged_find`` hands the driver."""

    def __init__(self) -> None:
        self.find_kwargs: dict[str, Any] = {}

    def count_documents(self, flt: dict[str, Any]) -> int:
        return 0

    def find(self, flt: dict[str, Any], projection: Any, **kwargs: Any) -> list[dict[str, Any]]:
        self.find_kwargs = kwargs
        return []


@pytest.mark.parametrize(("limit", "sent"), [(-200, -200), (-2.5, -2), (3.9, 3), (0, 0)])
def test_the_limit_reaches_the_driver_signed_and_truncated(
    limit: int | float, sent: int
) -> None:
    # frame's driver sends a negative limit as abs(n) with singleBatch: true,
    # and PyMongo builds that command from the signed limit. An absolute
    # value would drop singleBatch and let getMore return later batches.
    collection = _RecordingCollection()

    paged_find(collection, {}, 1, limit)

    assert collection.find_kwargs == {"skip": 0, "limit": sent}


# --------------------------------------------------------------------------- #
# sort, fields, studyIds
# --------------------------------------------------------------------------- #


def test_sort_with_a_minus_prefix_is_descending(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    _seed_studies(frame_seed, 4)

    resp = _get(compat_client, frame_seed, "?sort=-name")

    assert resp.status_code == 200
    assert [d["name"] for d in resp.json()["data"]] == [
        "Study 03",
        "Study 02",
        "Study 01",
        "Study 00",
    ]


def test_sort_by_two_space_separated_keys(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    a = frame_seed.seed_study(name="b", appId=APP_ID)
    b = frame_seed.seed_study(name="a", appId=APP_ID)
    c = frame_seed.seed_study(name="b", appId=APP_ID)

    resp = _get(compat_client, frame_seed, "?sort=name%20-_id")

    assert [d["_id"] for d in resp.json()["data"]] == [b, c, a]


def test_fields_reaches_the_driver_as_a_string_projection_and_answers_500(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    # studies.js passes ``projection: request.query.fields`` without
    # Study.fieldsAdapter; the server refuses a projection that is not an
    # object, so every ``fields`` value is hapi's 500 on frame.
    _seed_studies(frame_seed, 2)

    resp = _get(compat_client, frame_seed, "?fields=name")

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


def test_one_study_id_filters_to_that_study(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    ids = _seed_studies(frame_seed, 3)

    resp = _get(compat_client, frame_seed, f"?studyIds={ids[1]}")

    body = resp.json()
    assert [d["_id"] for d in body["data"]] == [ids[1]]
    assert body["items"] == {"limit": 20, "begin": 1, "end": 1, "total": 1}


def test_two_study_ids_filter_to_both(compat_client: TestClient, frame_seed: FrameSeed) -> None:
    ids = _seed_studies(frame_seed, 4)

    resp = _get(compat_client, frame_seed, f"?studyIds={ids[3]}&studyIds={ids[0]}")

    assert [d["_id"] for d in resp.json()["data"]] == [ids[0], ids[3]]


def test_a_24_character_study_id_that_is_not_hex_is_hapis_500(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    # Joi accepts it (length 24); Mongodb.ObjectID throws in the handler.
    _seed_studies(frame_seed, 1)

    resp = _get(compat_client, frame_seed, "?studyIds=" + "z" * 24)

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


@pytest.mark.parametrize(
    "query",
    [
        "?studyIds=short",
        f"?studyIds={ObjectId()}&studyIds=short",
        "?studyIds=",
        "?limit=abc",
        "?limit=",
        "?page=1&page=2",
        "?sort=",
        "?fields=",
        "?unknown=1",
        "?limit=Infinity",
    ],
)
def test_a_query_joi_refuses_is_production_frames_400(
    compat_client: TestClient, frame_seed: FrameSeed, query: str
) -> None:
    resp = _get(compat_client, frame_seed, query)

    assert resp.status_code == 400
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.content == (
        b'{"statusCode":400,"error":"Bad Request","message":"Invalid request payload input"}'
    )


# --------------------------------------------------------------------------- #
# new Study(doc): the closed Joi schema
# --------------------------------------------------------------------------- #


def test_a_stored_study_with_a_key_outside_the_schema_is_hapis_500(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    _seed_studies(frame_seed, 1)
    frame_seed.seed_study(name="x", appId=APP_ID, __v=0)

    resp = _get(compat_client, frame_seed)

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


def test_a_stored_study_without_app_id_is_hapis_500(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    frame_seed.seed_study(name="x")

    resp = _get(compat_client, frame_seed)

    assert resp.status_code == 500


def test_a_study_off_the_page_is_not_validated(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    # Only the page's documents go through ``new Study``.
    _seed_studies(frame_seed, 2)
    frame_seed.seed_study(name="x", appId=APP_ID, extra=True)

    resp = _get(compat_client, frame_seed, "?limit=2")

    assert resp.status_code == 200
    assert resp.json()["items"]["total"] == 3


def test_joi_converts_stored_values_the_schema_types(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    # Joi.number() converts a numeric string; Joi.date() converts a number of
    # milliseconds; key order is kept.
    sid = frame_seed.seed_study(
        endInterventionWeek="12", appId=APP_ID, timeCreated=1466447711096
    )

    resp = _get(compat_client, frame_seed)

    assert resp.status_code == 200
    assert json.loads(resp.content)["data"] == [
        {
            "_id": sid,
            "endInterventionWeek": 12,
            "appId": APP_ID,
            "timeCreated": "2016-06-20T18:35:11.096Z",
        }
    ]


# --------------------------------------------------------------------------- #
# Guards (D-03)
# --------------------------------------------------------------------------- #


def test_no_session_is_missing_authentication(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    resp = compat_client.get("/api/studies")

    assert resp.status_code == 401
    assert resp.json() == MISSING_AUTH
    assert resp.headers["www-authenticate"] == "Basic"


def test_head_without_a_session_is_missing_authentication_not_the_404(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    """hapi's automatic HEAD runs the GET route's auth, not the catch-all."""
    resp = compat_client.head("/api/studies")

    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Basic"


def test_head_with_a_root_session_is_the_get_without_a_body(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    _seed_studies(frame_seed, 2)

    resp = compat_client.head("/api/studies", headers={"Authorization": frame_seed.root_session()})

    assert resp.status_code == 200
    assert resp.content == b""
    assert resp.headers["content-type"] == JSON_UTF8


def test_a_participant_session_is_insufficient_scope(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    header = frame_seed.seed_session(frame_seed.seed_participant_user())

    resp = _get(compat_client, frame_seed, header=header)

    assert resp.status_code == 403
    assert resp.json() == INSUFFICIENT_SCOPE


def test_a_participant_session_with_a_bad_query_is_still_insufficient_scope(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    # hapi checks the scope before it validates the query.
    header = frame_seed.seed_session(frame_seed.seed_participant_user())

    resp = _get(compat_client, frame_seed, "?limit=abc", header=header)

    assert resp.status_code == 403
    assert resp.json() == INSUFFICIENT_SCOPE


def test_a_non_root_admin_is_refused_by_the_group_check(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    header = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    resp = _get(compat_client, frame_seed, header=header)

    assert resp.status_code == 403
    assert resp.json() == NOT_ROOT


def test_a_non_root_admin_with_a_bad_query_gets_the_400_first(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    # Query validation runs before the route's ``pre`` group check.
    header = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    resp = _get(compat_client, frame_seed, "?limit=abc", header=header)

    assert resp.status_code == 400
    assert resp.json() == BAD_REQUEST


# --------------------------------------------------------------------------- #
# Neighbours: coachapp's malformed URL, GET {id}, retired rows
# --------------------------------------------------------------------------- #


def test_coachapps_malformed_studies_id_pages_url_is_get_studies_id_500(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    # Inventory note 2: pages.service.ts builds ``studies/<id>pages``, which
    # hapi routes to GET /studies/{id}; findById cannot cast it.
    sid = _seed_studies(frame_seed, 1)[0]

    resp = _get(compat_client, frame_seed, f"/{sid}pages")

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


def test_the_list_route_does_not_shadow_get_studies_id(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    sid = _seed_studies(frame_seed, 1)[0]

    resp = _get(compat_client, frame_seed, f"/{sid}")

    assert resp.status_code == 200
    assert resp.json()["_id"] == sid


# Inventory rows of /api/studies with disposition ``retire`` (opserver
# 19e7f9d): no handler in ow, so the /api/studies catch-all answers.
STUDIES_RETIRED_ROUTES: list[tuple[int, str, str]] = [
    (155, "POST", "/api/studies"),
    (156, "DELETE", f"/api/studies/{'a' * 24}"),
    (158, "PUT", f"/api/studies/{'a' * 24}"),
    (159, "GET", f"/api/studies/{'a' * 24}/pages"),
]


@pytest.mark.parametrize(
    ("row", "method", "path"),
    [pytest.param(*r, id=f"row{r[0]}-{r[1]}") for r in STUDIES_RETIRED_ROUTES],
)
def test_retired_studies_rows_answer_frames_404(
    compat_client: TestClient, frame_seed: FrameSeed, row: int, method: str, path: str
) -> None:
    resp = compat_client.request(
        method, path, headers={"Authorization": frame_seed.root_session()}, json={"name": "x"}
    )

    assert resp.status_code == 404, row
    assert resp.json() == NOT_FOUND_ROUTE, row
