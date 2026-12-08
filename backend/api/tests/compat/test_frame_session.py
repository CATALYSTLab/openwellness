"""``require_frame_session`` against frame's ``simple`` strategy, row by row.

The contract is the behavior table in 11-RESEARCH.md §Frame Session
Reproduction: ``@hapi/basic``'s header parse (401 ``Missing
authentication``, 400 format and syntax errors, 401 missing username), then
frame's ``validate`` (``api/server/auth.js``): ``Session.findByCredentials``
(500 on an empty key or an uncastable id, 401 on no session or a key
mismatch), ``updateLastActive`` before the user lookup (D-05), 401 for a
missing or inactive user, scope from ``Object.keys(user.roles)``. Then hapi's
scope check (403 ``Insufficient scope``) and ``Preware.requireAdminGroup``
(403 ``Missing required group membership.``).

Each case goes through ``create_app()`` with a probe route that depends on
``frame_scope("admin")`` (and ``require_admin_group("root")`` for the group
cases), so the dependency, the ``HapiReply`` handler and the app's middleware
all take part.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import pytest
from bson import ObjectId
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from starlette.responses import JSONResponse

from openwellness_api.compat.shared.frame_session import (
    FrameCredentials,
    frame_scope,
    require_admin_group,
)

from .conftest import FIXED_NOW, NODE_SESSION_KEY, FrameSeed, basic

ADMIN_PROBE = "/compat-probe/admin"
ROOT_PROBE = "/compat-probe/root"
OLD_LAST_ACTIVE = datetime(2026, 1, 1)

MISSING_AUTH = {"statusCode": 401, "error": "Unauthorized", "message": "Missing authentication"}
BAD_CREDENTIALS = {
    "statusCode": 401,
    "error": "Unauthorized",
    "message": "Bad username or password",
}
BAD_FORMAT = {
    "statusCode": 400,
    "error": "Bad Request",
    "message": "Bad HTTP authentication header format",
}
BAD_SYNTAX = {"statusCode": 400, "error": "Bad Request", "message": "Bad header internal syntax"}
MISSING_USERNAME = {
    "statusCode": 401,
    "error": "Unauthorized",
    "message": "HTTP authentication header missing username",
}
INTERNAL = {
    "statusCode": 500,
    "error": "Internal Server Error",
    "message": "An internal server error occurred",
}
INSUFFICIENT_SCOPE = {"statusCode": 403, "error": "Forbidden", "message": "Insufficient scope"}
NOT_ROOT = {
    "statusCode": 403,
    "error": "Forbidden",
    "message": "Missing required group membership.",
}

BASIC = "Basic"
BAD_CREDENTIALS_CHALLENGE = 'Basic error="Bad username or password"'
MISSING_USERNAME_CHALLENGE = 'Basic error="HTTP authentication header missing username"'


def _mount_probes(app: FastAPI) -> None:
    async def admin_probe(
        creds: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
    ) -> JSONResponse:
        return JSONResponse(
            {
                "scope": list(creds.scope),
                "roles": sorted(creds.roles),
                "user": str(creds.user["_id"]),
                "session": str(creds.session["_id"]),
            }
        )

    async def root_probe(
        _scope: Annotated[FrameCredentials, Depends(frame_scope("admin"))],
        creds: Annotated[FrameCredentials, Depends(require_admin_group("root"))],
    ) -> JSONResponse:
        return JSONResponse({"user": str(creds.user["_id"])})

    app.add_api_route(ADMIN_PROBE, admin_probe, methods=["GET"])
    app.add_api_route(ROOT_PROBE, root_probe, methods=["GET"])


@pytest.fixture
def client(make_compat_client: Callable[[Callable[[FastAPI], None]], TestClient]) -> TestClient:
    return make_compat_client(_mount_probes)


def _b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode("ascii")


def _session_doc(frame_db: Any, header: str) -> dict[str, Any]:
    token = header.split()[1]
    session_id = base64.b64decode(token).decode().partition(":")[0]
    doc = frame_db["sessions"].find_one({"_id": ObjectId(session_id)})
    assert doc is not None
    return doc


def _assert_reply(resp: Any, status: int, body: dict[str, Any], challenge: str | None) -> None:
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"] == "application/json; charset=utf-8"
    assert resp.json() == body
    assert resp.headers.get("www-authenticate") == challenge


# --------------------------------------------------------------------------- #
# The header parse (@hapi/basic)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("authorization", "status", "body", "challenge"),
    [
        pytest.param(None, 401, MISSING_AUTH, BASIC, id="no-header"),
        pytest.param("", 401, MISSING_AUTH, BASIC, id="empty-header"),
        pytest.param("Bearer x", 401, MISSING_AUTH, BASIC, id="bearer"),
        pytest.param("Basic", 400, BAD_FORMAT, None, id="basic-alone"),
        pytest.param("Basic a b", 400, BAD_FORMAT, None, id="three-parts"),
        pytest.param(
            "Basic " + _b64("nocolon"), 400, BAD_SYNTAX, None, id="no-colon"
        ),
        pytest.param(
            "Basic " + _b64(":key"), 401, MISSING_USERNAME, MISSING_USERNAME_CHALLENGE,
            id="empty-session-id",
        ),
        pytest.param(
            "Basic " + _b64(f"{ObjectId()}:"), 500, INTERNAL, None, id="empty-key"
        ),
        pytest.param(
            "Basic " + _b64("short:key"), 500, INTERNAL, None, id="session-id-not-hex"
        ),
        pytest.param(
            "Basic " + _b64(f"{ObjectId()}:{NODE_SESSION_KEY}"), 401, BAD_CREDENTIALS,
            BAD_CREDENTIALS_CHALLENGE, id="unknown-session",
        ),
    ],
)
def test_header_and_session_rows_match_frame(
    client: TestClient,
    authorization: str | None,
    status: int,
    body: dict[str, Any],
    challenge: str | None,
) -> None:
    headers = {} if authorization is None else {"Authorization": authorization}

    resp = client.get(ADMIN_PROBE, headers=headers)

    _assert_reply(resp, status, body, challenge)


def test_coachapps_doubled_authorization_value_is_a_format_error(
    client: TestClient, frame_seed: FrameSeed
) -> None:
    """Research Pitfall 2: Angular joins two values with a comma."""
    header = frame_seed.root_session()

    resp = client.get(ADMIN_PROBE, headers={"Authorization": f"{header}, {header}"})

    _assert_reply(resp, 400, BAD_FORMAT, None)


def test_lower_case_scheme_and_runs_of_whitespace_are_accepted(
    client: TestClient, frame_seed: FrameSeed
) -> None:
    token = frame_seed.root_session().split()[1]

    resp = client.get(ADMIN_PROBE, headers={"Authorization": "basic   " + token})

    assert resp.status_code == 200


def test_base64_without_padding_decodes(client: TestClient, frame_seed: FrameSeed) -> None:
    token = frame_seed.root_session().split()[1]
    assert token.endswith("=")  # 61 bytes of credentials: two pad characters

    resp = client.get(ADMIN_PROBE, headers={"Authorization": "Basic " + token.rstrip("=")})

    assert resp.status_code == 200


def test_a_twelve_character_session_id_is_looked_up_not_a_500(client: TestClient) -> None:
    """js-bson 1.x (frame's mongodb 3.x driver) accepts a 12-character id."""
    resp = client.get(ADMIN_PROBE, headers={"Authorization": basic("abcdefghijkl", "k")})

    _assert_reply(resp, 401, BAD_CREDENTIALS, BAD_CREDENTIALS_CHALLENGE)


# --------------------------------------------------------------------------- #
# frame's validate(): key, user, isActive
# --------------------------------------------------------------------------- #


def test_wrong_key_is_bad_credentials_and_does_not_bump_last_active(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    header = frame_seed.root_session()
    session_id = base64.b64decode(header.split()[1]).decode().partition(":")[0]

    resp = client.get(ADMIN_PROBE, headers={"Authorization": basic(session_id, "wrong-key")})

    _assert_reply(resp, 401, BAD_CREDENTIALS, BAD_CREDENTIALS_CHALLENGE)
    assert _session_doc(frame_db, header)["lastActive"] == OLD_LAST_ACTIVE


def test_session_whose_user_is_gone_is_bad_credentials_after_the_bump(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    header = frame_seed.seed_session(str(ObjectId()))

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    _assert_reply(resp, 401, BAD_CREDENTIALS, BAD_CREDENTIALS_CHALLENGE)
    assert _session_doc(frame_db, header)["lastActive"] == FIXED_NOW.replace(tzinfo=None)


def test_inactive_user_is_bad_credentials_after_the_bump(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    frame_db["users"].update_one({"_id": ObjectId(user_id)}, {"$set": {"isActive": False}})
    header = frame_seed.seed_session(user_id)

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    _assert_reply(resp, 401, BAD_CREDENTIALS, BAD_CREDENTIALS_CHALLENGE)
    assert _session_doc(frame_db, header)["lastActive"] == FIXED_NOW.replace(tzinfo=None)


@pytest.mark.parametrize("stored", ["false", "FALSE", "False"])
def test_a_stored_false_string_is_inactive_as_joi_converts_it(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, stored: str
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    frame_db["users"].update_one({"_id": ObjectId(user_id)}, {"$set": {"isActive": stored}})
    header = frame_seed.seed_session(user_id)

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    _assert_reply(resp, 401, BAD_CREDENTIALS, BAD_CREDENTIALS_CHALLENGE)


@pytest.mark.parametrize("stored", ["true", "TRUE"])
def test_a_stored_true_string_is_active_as_joi_converts_it(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, stored: str
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    frame_db["users"].update_one({"_id": ObjectId(user_id)}, {"$set": {"isActive": stored}})
    header = frame_seed.seed_session(user_id)

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    assert resp.status_code == 200
    assert resp.json()["user"] == user_id


@pytest.mark.parametrize("stored", ["yes", "", 0, 1, None])
def test_an_is_active_joi_refuses_is_hapis_500(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, stored: Any
) -> None:
    # joi's boolean() fails the user schema, so new User(doc) throws in
    # User.findById: frame's validate rejects and hapi answers 500.
    user_id = frame_seed.seed_admin(root=True)
    frame_db["users"].update_one({"_id": ObjectId(user_id)}, {"$set": {"isActive": stored}})
    header = frame_seed.seed_session(user_id)

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    _assert_reply(resp, 500, INTERNAL, None)


def test_user_without_is_active_counts_as_active(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    frame_db["users"].update_one({"_id": ObjectId(user_id)}, {"$unset": {"isActive": ""}})
    header = frame_seed.seed_session(user_id)

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    assert resp.status_code == 200
    assert resp.json()["user"] == user_id


def test_verified_session_bumps_last_active_to_now(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    header = frame_seed.root_session()

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    assert resp.status_code == 200
    assert _session_doc(frame_db, header)["lastActive"] == FIXED_NOW.replace(tzinfo=None)


def test_a_session_never_expires(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    """D-05: no TTL, no ``exp``; a session last active years ago still works."""
    header = frame_seed.root_session()
    frame_db["sessions"].update_one(
        {"_id": _session_doc(frame_db, header)["_id"]},
        {
            "$set": {
                "lastActive": datetime(2016, 1, 1),
                "exp": datetime(2016, 1, 2),
                "expires": FIXED_NOW - timedelta(days=3650),
            }
        },
    )

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    assert resp.status_code == 200


def test_a_user_id_that_is_not_an_object_id_is_a_500(
    client: TestClient, frame_seed: FrameSeed
) -> None:
    header = frame_seed.seed_session("not-an-object-id")

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    _assert_reply(resp, 500, INTERNAL, None)


# --------------------------------------------------------------------------- #
# bcrypt (D-01, Pitfall 12)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("prefix", ["$2b$10$", "$2a$10$"])
def test_node_bcrypt_hash_formats_verify(
    client: TestClient, frame_seed: FrameSeed, prefix: str
) -> None:
    key_hash = prefix + frame_seed.key.hash[len("$2b$10$"):]
    header = frame_seed.seed_session(frame_seed.seed_admin(root=True), key_hash=key_hash)

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    assert resp.status_code == 200


def test_a_key_longer_than_72_bytes_is_bad_credentials_not_a_500(
    client: TestClient, frame_seed: FrameSeed
) -> None:
    header = frame_seed.root_session()
    session_id = base64.b64decode(header.split()[1]).decode().partition(":")[0]
    long_key = NODE_SESSION_KEY + "x" * (73 - len(NODE_SESSION_KEY))
    assert len(long_key.encode()) == 73

    resp = client.get(ADMIN_PROBE, headers={"Authorization": basic(session_id, long_key)})

    _assert_reply(resp, 401, BAD_CREDENTIALS, BAD_CREDENTIALS_CHALLENGE)


def test_a_stored_key_that_is_not_a_bcrypt_hash_is_a_mismatch(
    client: TestClient, frame_seed: FrameSeed
) -> None:
    header = frame_seed.seed_session(frame_seed.seed_admin(root=True), key_hash="not-a-hash")

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    _assert_reply(resp, 401, BAD_CREDENTIALS, BAD_CREDENTIALS_CHALLENGE)


# --------------------------------------------------------------------------- #
# Scope, roles and the admin group (D-03)
# --------------------------------------------------------------------------- #


def test_scope_is_the_users_role_keys_and_roles_are_hydrated(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    account_id = ObjectId()
    frame_db["accounts"].insert_one({"_id": account_id, "name": {"first": "Ada"}})
    frame_db["users"].update_one(
        {"_id": ObjectId(user_id)},
        {"$set": {"roles.account": {"id": str(account_id), "name": "Ada"}}},
    )

    resp = client.get(
        ADMIN_PROBE, headers={"Authorization": frame_seed.seed_session(user_id)}
    )

    assert resp.status_code == 200
    assert resp.json()["scope"] == ["admin", "account"]
    assert resp.json()["roles"] == ["account", "admin"]


def test_participant_session_on_an_admin_route_is_insufficient_scope(
    client: TestClient, frame_seed: FrameSeed
) -> None:
    header = frame_seed.seed_session(frame_seed.seed_participant_user())

    resp = client.get(ADMIN_PROBE, headers={"Authorization": header})

    _assert_reply(resp, 403, INSUFFICIENT_SCOPE, None)


def test_user_with_no_roles_is_insufficient_scope(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    frame_db["users"].update_one({"_id": ObjectId(user_id)}, {"$unset": {"roles": ""}})

    resp = client.get(
        ADMIN_PROBE, headers={"Authorization": frame_seed.seed_session(user_id)}
    )

    _assert_reply(resp, 403, INSUFFICIENT_SCOPE, None)


def test_non_root_admin_is_refused_by_the_group_check(
    client: TestClient, frame_seed: FrameSeed
) -> None:
    header = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    resp = client.get(ROOT_PROBE, headers={"Authorization": header})

    _assert_reply(resp, 403, NOT_ROOT, None)


def test_root_admin_passes_the_group_check(client: TestClient, frame_seed: FrameSeed) -> None:
    resp = client.get(ROOT_PROBE, headers={"Authorization": frame_seed.root_session()})

    assert resp.status_code == 200


def test_group_membership_is_key_presence_not_truthiness(
    client: TestClient, frame_seed: FrameSeed
) -> None:
    """``Admin.isMemberOf`` is ``this.groups.hasOwnProperty(group)``."""
    header = frame_seed.seed_session(frame_seed.seed_admin(root=True, groups={"root": ""}))

    resp = client.get(ROOT_PROBE, headers={"Authorization": header})

    assert resp.status_code == 200


def test_admin_role_without_an_admins_document_is_a_500_on_the_group_check(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any
) -> None:
    """Frame's ``admin.isMemberOf`` on a null admin throws a TypeError."""
    user_id = frame_seed.seed_admin(root=True)
    frame_db["admins"].delete_many({})

    resp = client.get(ROOT_PROBE, headers={"Authorization": frame_seed.seed_session(user_id)})

    _assert_reply(resp, 500, INTERNAL, None)
