"""Read batch R2: the five sweep groups at frame's paths (11-08 Task 4).

The operator moved ``/api/accounts``, ``/api/admin-groups``, ``/api/apps``,
``/api/statuses`` and ``/api/studyComponents`` from R1 to R2 on 2026-12-07
and approved this task the same day. ``11-ROUTE-INVENTORY.md`` (opserver
``INVENTORY_SHA``) ports six of their routes and retires the rest:

| row | route | frame handler | auth | id cast | not found |
|-----|-------|---------------|------|---------|-----------|
| 4 | ``GET /api/accounts/{id}`` | ``accounts.js`` ``Account.findById`` | scope admin, no group check (FINDING F5) | ``Mongodb.ObjectID`` | ``Account not found.`` |
| 16 | ``GET /api/admin-groups/{id}`` | ``admin-groups.js`` ``AdminGroup.findById`` | scope admin + root | ``String`` | ``AdminGroup not found.`` |
| 31 | ``GET /api/apps/{id}`` | ``apps.js`` ``App.findById`` | scope admin + root | ``Mongodb.ObjectID`` | ``Document not found.`` |
| 152 | ``GET /api/statuses/{id}`` | ``statuses.js`` ``Status.findById`` | scope admin + root | ``String`` | ``Status not found.`` |
| 160 | ``GET /api/studyComponents`` | ``studyComponents.js`` aggregate + ``Util`` paging | scope admin + root | - | - |
| 163 | ``GET /api/studyComponents/{id}`` | ``studyComponents.js`` mongoose ``findById`` | scope admin + root | mongoose ObjectId | ``Document not found.`` |

The mongo-models reads build ``new Model(doc)``: the model's closed Joi
schema converts the stored document (defaults appended, ``user.name``
lowercased) or refuses it (hapi's 500). The mongoose ``StudyComponent`` is
``strict: false`` over collection ``studyComponent`` and returns the stored
document unchanged.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from .conftest import FrameSeed

JSON_UTF8 = "application/json; charset=utf-8"

INVENTORY_SHA = "19e7f9d3eb7235d57f8f9209f27cc801338e31d3"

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
BAD_REQUEST_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Invalid request payload input"}'
)

CREATED = datetime(2017, 1, 2, 3, 4, 5, 678000, tzinfo=UTC)
CREATED_JS = "2017-01-02T03:04:05.678Z"


def _not_found(message: str) -> dict[str, Any]:
    return {"statusCode": 404, "error": "Not Found", "message": message}


def _root(seed: FrameSeed) -> dict[str, str]:
    return {"Authorization": seed.root_session()}


def _non_root(seed: FrameSeed) -> dict[str, str]:
    return {"Authorization": seed.seed_session(seed.seed_admin(root=False))}


def _participant(seed: FrameSeed) -> dict[str, str]:
    return {"Authorization": seed.seed_session(seed.seed_participant_user())}


# --------------------------------------------------------------------------- #
# Row 4: GET /api/accounts/{id}
# --------------------------------------------------------------------------- #


def _account(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "_id": ObjectId(),
        "name": {"first": "Ada", "middle": "", "last": "Lovelace"},
        "notes": [
            {
                "adminCreated": {"id": "a1", "name": "Root"},
                "data": "called",
                "timeCreated": CREATED,
            }
        ],
        "status": {
            "current": {
                "id": "active",
                "name": "Active",
                "timeCreated": CREATED,
                "adminCreated": {"id": "a1", "name": "Root"},
            },
            "log": [],
        },
        "timeCreated": CREATED,
        "user": {"id": "u1", "name": "ada", "location": ""},
    }
    doc.update(overrides)
    return doc


def test_row4_an_account_is_frames_body(compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any) -> None:
    doc = _account()
    frame_db["accounts"].insert_one(doc)

    resp = compat_client.get(f"/api/accounts/{doc['_id']}", headers=_root(frame_seed))

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    assert json.loads(resp.content) == {
        "_id": str(doc["_id"]),
        "name": {"first": "Ada", "middle": "", "last": "Lovelace"},
        "notes": [
            {"adminCreated": {"id": "a1", "name": "Root"}, "data": "called", "timeCreated": CREATED_JS}
        ],
        "status": {
            "current": {
                "id": "active",
                "name": "Active",
                "timeCreated": CREATED_JS,
                "adminCreated": {"id": "a1", "name": "Root"},
            },
            "log": [],
        },
        "timeCreated": CREATED_JS,
        "user": {"id": "u1", "name": "ada", "location": ""},
    }


def test_row4_joi_defaults_are_appended_and_user_name_lowercased(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    oid = ObjectId()
    frame_db["accounts"].insert_one(
        {"_id": oid, "user": {"name": "MixedCase", "id": "u2"}, "timeCreated": CREATED}
    )

    resp = compat_client.get(f"/api/accounts/{oid}", headers=_root(frame_seed))

    assert resp.status_code == 200
    body = json.loads(resp.content)
    assert body == {
        "_id": str(oid),
        "user": {"name": "mixedcase", "id": "u2", "location": ""},
        "timeCreated": CREATED_JS,
        "notes": [],
        "status": {"log": []},
    }
    assert list(body) == ["_id", "user", "timeCreated", "notes", "status"]


def test_row4_a_missing_time_created_defaults_to_now(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    oid = ObjectId()
    frame_db["accounts"].insert_one({"_id": oid})

    resp = compat_client.get(f"/api/accounts/{oid}", headers=_root(frame_seed))

    assert resp.status_code == 200
    stamp = resp.json()["timeCreated"]
    assert datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S.%fZ").year >= 2026


@pytest.mark.parametrize(
    "overrides",
    [{"extra": 1}, {"name": {"middle": "x"}}, {"notes": [{"data": "no admin"}]}, {"user": {"id": "u"}}],
    ids=["unknown-key", "name-without-first", "note-without-adminCreated", "user-without-name"],
)
def test_row4_an_account_the_schema_refuses_is_hapis_500(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any, overrides: dict[str, Any]
) -> None:
    doc = _account(**overrides)
    frame_db["accounts"].insert_one(doc)

    resp = compat_client.get(f"/api/accounts/{doc['_id']}", headers=_root(frame_seed))

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


def test_row4_not_found_and_invalid_id(compat_client: TestClient, frame_seed: FrameSeed) -> None:
    missing = compat_client.get(f"/api/accounts/{ObjectId()}", headers=_root(frame_seed))
    invalid = compat_client.get("/api/accounts/not-hex", headers=_root(frame_seed))

    assert missing.status_code == 404
    assert missing.content == b'{"statusCode":404,"error":"Not Found","message":"Account not found."}'
    assert invalid.status_code == 500
    assert invalid.json() == INTERNAL


def test_row4_has_no_root_check_so_a_non_root_admin_reads_it(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    # FINDING F5 (D-03, kept): accounts.js has scope admin and no pre.
    doc = _account()
    frame_db["accounts"].insert_one(doc)

    resp = compat_client.get(f"/api/accounts/{doc['_id']}", headers=_non_root(frame_seed))

    assert resp.status_code == 200


def test_row4_guards(compat_client: TestClient, frame_seed: FrameSeed) -> None:
    path = f"/api/accounts/{ObjectId()}"

    none = compat_client.get(path)
    participant = compat_client.get(path, headers=_participant(frame_seed))

    assert none.status_code == 401
    assert none.json() == MISSING_AUTH
    assert participant.status_code == 403
    assert participant.json() == INSUFFICIENT_SCOPE


# --------------------------------------------------------------------------- #
# Rows 16 and 152: admin-groups and statuses (``_idClass = String``)
# --------------------------------------------------------------------------- #


def test_row16_an_admin_group_is_frames_body(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    frame_db["adminGroups"].insert_one(
        {"_id": "coaches", "name": "Coaches", "permissions": {"canChat": True}}
    )

    resp = compat_client.get("/api/admin-groups/coaches", headers=_root(frame_seed))

    assert resp.status_code == 200
    assert resp.content == b'{"_id":"coaches","name":"Coaches","permissions":{"canChat":true}}'


def test_row152_a_status_is_frames_body(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    frame_db["statuses"].insert_one({"_id": "account-happy", "name": "Happy", "pivot": "Account"})

    resp = compat_client.get("/api/statuses/account-happy", headers=_root(frame_seed))

    assert resp.status_code == 200
    assert resp.content == b'{"_id":"account-happy","name":"Happy","pivot":"Account"}'


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("/api/admin-groups", "AdminGroup not found."),
        ("/api/statuses", "Status not found."),
    ],
)
@pytest.mark.parametrize("ident", ["no-such-slug", str(ObjectId()), "x"])
def test_rows16_152_any_unknown_id_is_not_found_never_500(
    compat_client: TestClient, frame_seed: FrameSeed, path: str, message: str, ident: str
) -> None:
    # String ids are never cast, so even a non-hex id is a plain 404.
    resp = compat_client.get(f"{path}/{ident}", headers=_root(frame_seed))

    assert resp.status_code == 404
    assert resp.json() == _not_found(message)


@pytest.mark.parametrize(
    ("collection", "path", "doc"),
    [
        ("adminGroups", "/api/admin-groups", {"_id": "g", "permissions": {}}),
        ("adminGroups", "/api/admin-groups", {"_id": "g", "name": "G", "extra": 1}),
        ("adminGroups", "/api/admin-groups", {"_id": "g", "name": "G", "permissions": "all"}),
        ("statuses", "/api/statuses", {"_id": "s", "name": "S"}),
        ("statuses", "/api/statuses", {"_id": "s", "name": "S", "pivot": "P", "__v": 0}),
    ],
    ids=["group-no-name", "group-unknown-key", "group-permissions-not-object", "status-no-pivot", "status-version-key"],
)
def test_rows16_152_a_document_the_schema_refuses_is_hapis_500(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    collection: str,
    path: str,
    doc: dict[str, Any],
) -> None:
    frame_db[collection].insert_one(doc)

    resp = compat_client.get(f"{path}/{doc['_id']}", headers=_root(frame_seed))

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


# --------------------------------------------------------------------------- #
# Row 31: GET /api/apps/{id}
# --------------------------------------------------------------------------- #


def test_row31_an_app_is_frames_body(compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any) -> None:
    oid = ObjectId()
    frame_db["apps"].insert_one(
        {
            "_id": oid,
            "name": "Fit",
            "androidPackageName": "edu.example.fit",
            "iosBundleId": None,
            "appStoreId": "",
            "oneSignalAppId": None,
            "timeCreated": CREATED,
        }
    )

    resp = compat_client.get(f"/api/apps/{oid}", headers=_root(frame_seed))

    assert resp.status_code == 200
    assert json.loads(resp.content) == {
        "_id": str(oid),
        "name": "Fit",
        "androidPackageName": "edu.example.fit",
        "iosBundleId": None,
        "appStoreId": "",
        "oneSignalAppId": None,
        "timeCreated": CREATED_JS,
    }


def test_row31_not_found_invalid_id_and_schema_refusal(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    bad = ObjectId()
    frame_db["apps"].insert_one({"_id": bad, "name": "", "timeCreated": CREATED})

    missing = compat_client.get(f"/api/apps/{ObjectId()}", headers=_root(frame_seed))
    invalid = compat_client.get("/api/apps/not-hex", headers=_root(frame_seed))
    refused = compat_client.get(f"/api/apps/{bad}", headers=_root(frame_seed))

    assert missing.status_code == 404
    assert missing.json() == _not_found("Document not found.")
    assert invalid.status_code == 500
    assert refused.status_code == 500


# --------------------------------------------------------------------------- #
# Row 163: GET /api/studyComponents/{id} (mongoose, strict: false)
# --------------------------------------------------------------------------- #


def test_row163_a_study_component_is_the_stored_document(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    oid = ObjectId()
    frame_db["studyComponent"].insert_one(
        {"_id": oid, "componentType": 1, "__v": 0, "digestNotification": "bool", "extra": [1.0]}
    )

    resp = compat_client.get(f"/api/studyComponents/{oid}", headers=_root(frame_seed))

    assert resp.status_code == 200
    assert resp.content == (
        f'{{"_id":"{oid}","componentType":1,"__v":0,"digestNotification":"bool","extra":[1]}}'.encode()
    )


def test_row163_not_found_and_invalid_ids(compat_client: TestClient, frame_seed: FrameSeed) -> None:
    missing = compat_client.get(f"/api/studyComponents/{ObjectId()}", headers=_root(frame_seed))
    invalid = compat_client.get("/api/studyComponents/not-hex", headers=_root(frame_seed))
    # bson 5 (mongoose 7) casts a 12-byte string; nothing has that id.
    twelve = compat_client.get("/api/studyComponents/abcdefghijkl", headers=_root(frame_seed))

    assert missing.status_code == 404
    assert missing.json() == _not_found("Document not found.")
    assert invalid.status_code == 500
    assert invalid.json() == INTERNAL
    assert twelve.status_code == 404


# --------------------------------------------------------------------------- #
# Row 160: GET /api/studyComponents (aggregate [$skip, $limit, $sort])
# --------------------------------------------------------------------------- #


def _seed_components(frame_db: Any, n: int) -> list[ObjectId]:
    ids = [ObjectId() for _ in range(n)]
    frame_db["studyComponent"].insert_many(
        [{"_id": oid, "componentType": n - i, "__v": 0} for i, oid in enumerate(ids)]
    )
    return ids


def test_row160_the_default_page_is_frames_util_body(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    ids = _seed_components(frame_db, 3)

    resp = compat_client.get("/api/studyComponents", headers=_root(frame_seed))

    assert resp.status_code == 200
    body = json.loads(resp.content)
    assert list(body) == ["items", "pages", "data"]
    # Util.generateItems(limit, skip, count, data.count): data.count is
    # undefined, so ``end`` is Math.min(NaN, count), written null.
    assert body["items"] == {"limit": 20, "begin": 1, "end": None, "total": 3}
    assert list(body["items"]) == ["limit", "begin", "end", "total"]
    assert body["pages"] == {
        "total": 1,
        "current": 1,
        "prev": 0,
        "hasPrev": False,
        "next": 2,
        "hasNext": False,
    }
    assert list(body["pages"]) == ["total", "current", "prev", "hasPrev", "next", "hasNext"]
    assert body["data"] == [
        {"_id": str(oid), "componentType": 3 - i, "__v": 0} for i, oid in enumerate(ids)
    ]


def test_row160_sort_applies_after_skip_and_limit_and_is_always_ascending(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    # Five components with componentType 5..1 in natural order. Page 2 of 2
    # takes the 3rd and 4th (types 3 and 2), then sorts them by type.
    _seed_components(frame_db, 5)

    resp = compat_client.get(
        "/api/studyComponents?sort=componentType&limit=2&page=2", headers=_root(frame_seed)
    )

    body = resp.json()
    assert [d["componentType"] for d in body["data"]] == [2, 3]
    assert body["items"] == {"limit": 2, "begin": 3, "end": None, "total": 5}
    assert body["pages"] == {
        "total": 3,
        "current": 2,
        "prev": 1,
        "hasPrev": True,
        "next": 3,
        "hasNext": True,
    }


def test_row160_a_minus_sort_is_a_field_named_with_the_minus(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    # sortOrder[request.query.sort] = 1: no sortAdapter here.
    ids = _seed_components(frame_db, 3)

    resp = compat_client.get("/api/studyComponents?sort=-componentType", headers=_root(frame_seed))

    assert resp.status_code == 200
    assert [d["_id"] for d in resp.json()["data"]] == [str(oid) for oid in ids]


def test_row160_an_empty_collection(compat_client: TestClient, frame_seed: FrameSeed) -> None:
    resp = compat_client.get("/api/studyComponents", headers=_root(frame_seed))

    assert resp.json() == {
        "items": {"limit": 20, "begin": 0, "end": None, "total": 0},
        "pages": {"total": 1, "current": 1, "prev": 0, "hasPrev": False, "next": 2, "hasNext": False},
        "data": [],
    }


@pytest.mark.parametrize("query", ["?limit=0", "?page=0", "?limit=-1"])
def test_row160_a_limit_or_skip_the_aggregate_refuses_is_hapis_500(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any, query: str
) -> None:
    _seed_components(frame_db, 2)

    resp = compat_client.get("/api/studyComponents" + query, headers=_root(frame_seed))

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


@pytest.mark.parametrize("query", ["?limit=abc", "?sort=", "?studyIds=x", "?page=1&page=2"])
def test_row160_a_query_joi_refuses_is_production_frames_400(
    compat_client: TestClient, frame_seed: FrameSeed, query: str
) -> None:
    resp = compat_client.get("/api/studyComponents" + query, headers=_root(frame_seed))

    assert resp.status_code == 400
    assert resp.content == BAD_REQUEST_BYTES


# --------------------------------------------------------------------------- #
# Root-only guard matrix (rows 16, 31, 152, 160, 163)
# --------------------------------------------------------------------------- #

ROOT_ONLY_PATHS = [
    (16, "/api/admin-groups/root"),
    (31, f"/api/apps/{'a' * 24}"),
    (152, "/api/statuses/s"),
    (160, "/api/studyComponents"),
    (163, f"/api/studyComponents/{'a' * 24}"),
]


@pytest.mark.parametrize(("row", "path"), ROOT_ONLY_PATHS, ids=[f"row{r}" for r, _ in ROOT_ONLY_PATHS])
def test_root_only_rows_refuse_no_session_participants_and_non_root(
    compat_client: TestClient, frame_seed: FrameSeed, row: int, path: str
) -> None:
    none = compat_client.get(path)
    participant = compat_client.get(path, headers=_participant(frame_seed))
    non_root = compat_client.get(path, headers=_non_root(frame_seed))

    assert none.status_code == 401, row
    assert none.json() == MISSING_AUTH, row
    assert participant.status_code == 403, row
    assert participant.json() == INSUFFICIENT_SCOPE, row
    assert non_root.status_code == 403, row
    assert non_root.json() == NOT_ROOT, row


# --------------------------------------------------------------------------- #
# Retired rows of the five groups (D-09)
# --------------------------------------------------------------------------- #

# R2 rows of the five sweep groups with disposition ``retire`` in the
# inventory at INVENTORY_SHA.
R2_SWEEP_RETIRED_COUNT = 28

_ID = "a" * 24

# (inventory row, method, concrete path): ``{id}`` is a 24-hex dummy.
R2_SWEEP_RETIRED_ROUTES: list[tuple[int, str, str]] = [
    (1, "GET", "/api/accounts"),
    (2, "POST", "/api/accounts"),
    (3, "DELETE", f"/api/accounts/{_ID}"),
    (5, "PUT", f"/api/accounts/{_ID}"),
    (6, "POST", f"/api/accounts/{_ID}/notes"),
    (7, "POST", f"/api/accounts/{_ID}/status"),
    (8, "DELETE", f"/api/accounts/{_ID}/user"),
    (9, "PUT", f"/api/accounts/{_ID}/user"),
    (10, "GET", "/api/accounts/my"),
    (11, "PUT", "/api/accounts/my"),
    (13, "GET", "/api/admin-groups"),
    (14, "POST", "/api/admin-groups"),
    (15, "DELETE", f"/api/admin-groups/{_ID}"),
    (17, "PUT", f"/api/admin-groups/{_ID}"),
    (18, "PUT", f"/api/admin-groups/{_ID}/permissions"),
    (28, "GET", "/api/apps"),
    (29, "POST", "/api/apps"),
    (30, "DELETE", f"/api/apps/{_ID}"),
    (32, "PUT", f"/api/apps/{_ID}"),
    (33, "GET", f"/api/apps/{_ID}/studies"),
    (149, "GET", "/api/statuses"),
    (150, "POST", "/api/statuses"),
    (151, "DELETE", f"/api/statuses/{_ID}"),
    (153, "PUT", f"/api/statuses/{_ID}"),
    (161, "POST", "/api/studyComponents"),
    (162, "DELETE", f"/api/studyComponents/{_ID}"),
    (164, "PATCH", f"/api/studyComponents/{_ID}"),
    (165, "PUT", f"/api/studyComponents/{_ID}"),
]


def test_the_retired_list_matches_the_inventory_count() -> None:
    assert len(R2_SWEEP_RETIRED_ROUTES) == R2_SWEEP_RETIRED_COUNT
    assert len({row for row, _, _ in R2_SWEEP_RETIRED_ROUTES}) == R2_SWEEP_RETIRED_COUNT


@pytest.mark.parametrize(
    ("row", "method", "path"),
    [pytest.param(*r, id=f"row{r[0]}-{r[1]}-{r[2]}") for r in R2_SWEEP_RETIRED_ROUTES],
)
@pytest.mark.parametrize("with_session", [False, True], ids=["no-session", "root-session"])
def test_retired_r2_sweep_route_answers_frames_404(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    row: int,
    method: str,
    path: str,
    with_session: bool,
) -> None:
    headers = _root(frame_seed) if with_session else {}

    resp = compat_client.request(method, path, headers=headers, json={"name": "x"})

    assert resp.status_code == 404, row
    assert resp.headers["content-type"] == JSON_UTF8, row
    assert resp.content == b'{"statusCode":404,"error":"Not Found","message":"Not Found"}', row
