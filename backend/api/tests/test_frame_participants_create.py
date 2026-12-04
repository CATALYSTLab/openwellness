"""``POST /api/participants``: auth chain, pre-checks, SG-first provisioning,
Mongo writes, compensation and response (plan 10-07 Task 3).

Since 11-04 (D-06) the route lives in ``compat/coachapp/participants`` and
authenticates with frame's session (``require_frame_session``), exactly as
frame's ``auth: {strategy: 'simple', scope: 'admin'}`` route does. Every case
drives the real ``create_app()``: ``compat_deps`` reads frame's sessions,
users and admins from the same mongomock database the route writes, through
the unrecorded handle so the call log holds only the route's own writes.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import bcrypt
import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.dependencies.utils import get_flat_dependant
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pymongo.errors import DuplicateKeyError

from openwellness_api.compat.coachapp.participants import (
    FrameParticipantDeps,
    build_frame_participant_deps,
)
from openwellness_api.compat.shared.deps import CompatDeps
from openwellness_api.compat.shared.frame_session import require_frame_session
from openwellness_api.deps.principal import ALLOW_UNAUTHENTICATED, require_write_principal
from openwellness_api.main import create_app
from openwellness_core.infrastructure.config.settings import SyncGatewaySettings
from openwellness_core.infrastructure.drivers.sg_admin_user_repository import (
    SGAdminUserRepository,
    SyncUserProvisioningError,
)

from .compat.conftest import NODE_SESSION_KEY, NODE_SESSION_KEY_HASH, FrameSeed, NodeKey, fixed_clock

PATH = "/api/participants"
PASSWORD = "Pw-Sentinel-3141"
USERNAME = "Sentinel_User"
EMAIL = "Sentinel.Mail@Example.com"
HAPI_JSON = "application/json; charset=utf-8"


@pytest.fixture
def app(participant_fakes) -> FastAPI:
    """The production ``create_app()`` with the route's deps on the fakes.

    The lifespan is not run; only the two deps it would set are installed.
    """
    application = create_app()
    application.state.compat_deps = CompatDeps(
        db=participant_fakes.raw, bucket=None, clock=fixed_clock
    )
    application.state.frame_participant_deps = FrameParticipantDeps(
        db=participant_fakes.db,
        sync_users=lambda: participant_fakes.sync_users,
    )
    return application


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


@pytest.fixture
def seed(participant_fakes) -> FrameSeed:
    """The 11-03 frame seed on the fakes' database (sessions minted the frame way)."""
    return FrameSeed(participant_fakes.raw, NodeKey(key=NODE_SESSION_KEY, hash=NODE_SESSION_KEY_HASH))


def _session(seed: FrameSeed, user_id: str) -> dict[str, str]:
    """``Authorization: Basic`` for a fresh frame session of ``user_id``."""
    return {"Authorization": seed.seed_session(user_id)}


def _participant_user(fakes) -> str:
    """A user whose only role is ``participant`` (no participants document,
    so the route's write counts stay at zero); returns the users ``_id`` hex."""
    user_id = ObjectId()
    fakes.raw["users"].insert_one(
        {
            "_id": user_id,
            "username": f"p{user_id}",
            "email": f"p{user_id}@example.org",
            "roles": {"participant": {"pid": str(ObjectId()), "pnum": "P1"}},
        }
    )
    return str(user_id)


def _body(study_id: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "studyId": study_id,
        "username": USERNAME,
        "password": PASSWORD,
        "email": EMAIL,
        "participantNumber": " P-007 ",
    }
    body.update(overrides)
    return body


@pytest.fixture
def root(participant_fakes, seed):
    """A root admin's frame-session headers and a seeded study id."""
    user_id = participant_fakes.seed_root_admin()
    return _session(seed, user_id), participant_fakes.seed_study()


def _boom(resp, status: int, error: str, message: str) -> None:
    assert resp.status_code == status, resp.text
    assert resp.headers["content-type"] == HAPI_JSON
    assert resp.json() == {"statusCode": status, "error": error, "message": message}


def _missing_authentication(resp) -> None:
    """frame's ``Boom.unauthorized(null, 'Basic')``."""
    _boom(resp, 401, "Unauthorized", "Missing authentication")
    assert resp.headers["www-authenticate"] == "Basic"


def _nothing_happened(fakes) -> None:
    assert fakes.calls == []
    assert fakes.raw["participants"].count_documents({}) == 0
    assert fakes.sync_users.users == {}


# --- auth chain (D-06: frame's session, never an ow bearer) -------------------


def test_no_session_is_frames_401_with_the_basic_challenge(client, participant_fakes):
    study = participant_fakes.seed_study()
    resp = client.post(PATH, json=_body(study))
    _missing_authentication(resp)
    _nothing_happened(participant_fakes)


def test_an_ow_bearer_jwt_alone_is_the_same_401(client, participant_fakes):
    from openwellness_api.auth.token_service import JwtTokenService
    from openwellness_api.config import AuthSettings
    from openwellness_api.deps.auth_container import default_clock

    user_id = participant_fakes.seed_root_admin()
    token = JwtTokenService(settings=AuthSettings(), clock=default_clock).mint_access(
        user_id=user_id, roles=("admin",)
    )
    resp = client.post(
        PATH,
        json=_body(participant_fakes.seed_study()),
        headers={"Authorization": f"Bearer {token}"},
    )
    _missing_authentication(resp)
    _nothing_happened(participant_fakes)


def test_a_client_principal_header_is_not_a_credential(client, participant_fakes):
    resp = client.post(PATH, json=_body(participant_fakes.seed_study()), headers={"X-Principal-Id": "x"})
    _missing_authentication(resp)
    _nothing_happened(participant_fakes)


def test_a_participant_session_is_hapi_insufficient_scope(client, participant_fakes, seed):
    headers = _session(seed, _participant_user(participant_fakes))
    resp = client.post(PATH, json=_body(participant_fakes.seed_study()), headers=headers)
    _boom(resp, 403, "Forbidden", "Insufficient scope")
    _nothing_happened(participant_fakes)


@pytest.mark.parametrize("groups", [{}, {"coach": "Coach"}, None])
def test_admin_not_in_root_group_is_hapi_403(client, participant_fakes, seed, groups):
    headers = _session(seed, participant_fakes.seed_admin(groups))
    resp = client.post(PATH, json=_body(participant_fakes.seed_study()), headers=headers)
    _boom(resp, 403, "Forbidden", "Missing required group membership.")
    _nothing_happened(participant_fakes)


def test_a_session_whose_user_is_gone_is_frames_bad_credentials(client, participant_fakes, seed):
    resp = client.post(
        PATH, json=_body(participant_fakes.seed_study()), headers=_session(seed, str(ObjectId()))
    )
    _boom(resp, 401, "Unauthorized", "Bad username or password")
    _nothing_happened(participant_fakes)


def test_an_admin_role_without_an_admins_document_is_a_500_as_in_frame(client, participant_fakes, seed):
    # frame's requireAdminGroup reads credentials.roles.admin unguarded, so a
    # missing admins document throws (11-03 finding, D-03).
    user_id = ObjectId()
    participant_fakes.raw["users"].insert_one(
        {"_id": user_id, "username": "orphan", "roles": {"admin": {"id": str(ObjectId())}}}
    )
    resp = client.post(PATH, json=_body(participant_fakes.seed_study()), headers=_session(seed, str(user_id)))
    _boom(resp, 500, "Internal Server Error", "An internal server error occurred")
    _nothing_happened(participant_fakes)


def test_a_root_session_creates_and_bumps_last_active(client, root, participant_fakes):
    headers, study = root
    resp = client.post(PATH, json=_body(study), headers=headers)
    assert resp.status_code == 200, resp.text
    stamped = participant_fakes.raw["sessions"].find_one({})["lastActive"]
    assert stamped == fixed_clock().replace(tzinfo=None)


# --- payload and validation ---------------------------------------------------


def test_malformed_json_is_hapi_400(client, root, participant_fakes):
    headers, _ = root
    resp = client.post(PATH, content=b"{bad", headers={**headers, "content-type": "application/json"})
    _boom(resp, 400, "Bad Request", "Invalid request payload JSON format")
    _nothing_happened(participant_fakes)


def test_payload_parse_precedes_the_scope_check_as_in_hapi(client, participant_fakes, seed):
    headers = _session(seed, _participant_user(participant_fakes))
    resp = client.post(PATH, content=b"{bad", headers={**headers, "content-type": "application/json"})
    _boom(resp, 400, "Bad Request", "Invalid request payload JSON format")


@pytest.mark.parametrize(
    "overrides",
    [{"studyId": "short"}, {"username": "bad-name"}, {"gender": 2}, {"extra": 1}, {"email": "nope"}],
)
def test_invalid_payload_is_frames_production_validation_message(client, root, participant_fakes, overrides):
    headers, study = root
    resp = client.post(PATH, json=_body(study, **overrides), headers=headers)
    _boom(resp, 400, "Bad Request", "Invalid request payload input")
    _nothing_happened(participant_fakes)


def test_validation_precedes_the_root_group_check(client, participant_fakes, seed):
    headers = _session(seed, participant_fakes.seed_admin({}))
    resp = client.post(PATH, json=_body(participant_fakes.seed_study(), gender=2), headers=headers)
    _boom(resp, 400, "Bad Request", "Invalid request payload input")


# --- pre-checks ---------------------------------------------------------------


def test_existing_username_is_409_case_insensitively(client, root, participant_fakes):
    headers, study = root
    participant_fakes.seed_user(USERNAME.lower(), "someone-else@example.org")
    resp = client.post(PATH, json=_body(study), headers=headers)
    _boom(resp, 409, "Conflict", "Username already in use.")
    _nothing_happened(participant_fakes)


def test_existing_email_is_409(client, root, participant_fakes):
    headers, study = root
    participant_fakes.seed_user("someone_else", EMAIL.lower())
    resp = client.post(PATH, json=_body(study), headers=headers)
    _boom(resp, 409, "Conflict", "Email already in use.")
    _nothing_happened(participant_fakes)


def test_unknown_study_is_404(client, root, participant_fakes):
    headers, _ = root
    resp = client.post(PATH, json=_body(str(ObjectId())), headers=headers)
    _boom(resp, 404, "Not Found", "Study not found for studyId.")
    _nothing_happened(participant_fakes)


def test_supplied_id_already_used_is_409(client, root, participant_fakes):
    headers, study = root
    taken = str(ObjectId())
    participant_fakes.seed_participant(taken)
    resp = client.post(PATH, json=_body(study, id=taken), headers=headers)
    _boom(resp, 409, "Conflict", "Participant ID already in use.")
    assert participant_fakes.calls == []
    assert participant_fakes.sync_users.users == {}


def test_uncastable_study_id_is_hapi_500_as_frames_find_by_id_throws(client, root, participant_fakes):
    headers, _ = root
    resp = client.post(PATH, json=_body("z" * 24), headers=headers)
    _boom(resp, 500, "Internal Server Error", "An internal server error occurred")
    _nothing_happened(participant_fakes)


# --- the happy path -----------------------------------------------------------


def test_valid_request_inserts_the_participant_then_provisions_sg_then_writes_the_rest(client, root, participant_fakes):
    headers, study = root
    resp = client.post(PATH, json=_body(study), headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == HAPI_JSON

    body = resp.json()
    pid = body["_id"]
    user_id = body["userId"]
    assert participant_fakes.calls == [
        ("participants.insert_one", ObjectId(pid)),
        ("sg.provision", (pid, pid, [pid, f"study:{study}", "sharedData"])),
        ("users.insert_one", ObjectId(user_id)),
        ("participants.update_one", ({"_id": ObjectId(pid)}, {"$set": {"userId": ObjectId(user_id)}})),
        (
            "users.update_one",
            ({"_id": ObjectId(user_id)}, {"$set": {"roles.participant": {"pid": pid, "pnum": "P-007"}}}),
        ),
    ]
    assert participant_fakes.sync_users.users[pid]["password"] == pid


def test_response_and_stored_documents_are_frame_shaped(client, root, participant_fakes):
    headers, study = root
    coach = str(ObjectId())
    resp = client.post(PATH, json=_body(study, assignedCoachId=coach, tz="America/Chicago"), headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    pid = body["_id"]

    stored = participant_fakes.raw["participants"].find_one({"_id": ObjectId(pid)})
    assert isinstance(stored["studyId"], ObjectId) and str(stored["studyId"]) == study
    assert isinstance(stored["userId"], ObjectId)
    assert isinstance(stored["assignedCoachId"], ObjectId)
    assert stored["couchId"] == pid
    assert stored["participantNumber"] == "P-007"
    assert stored["__v"] == 0
    for key in ("username", "password", "email", "location"):
        assert key not in stored

    user = participant_fakes.raw["users"].find_one({"_id": stored["userId"]})
    assert user["username"] == USERNAME.lower()
    assert user["email"] == EMAIL.lower()
    assert user["password"].startswith("$2b$10$")
    assert bcrypt.checkpw(PASSWORD.encode(), user["password"].encode())
    assert user["roles"] == {"participant": {"pid": pid, "pnum": "P-007"}}

    assert body["studyId"] == study
    assert body["assignedCoachId"] == coach
    assert body["userId"] == str(stored["userId"])
    assert body["timeCreated"].endswith("Z") and len(body["timeCreated"]) == 24
    assert body["user"]["_id"] == str(stored["userId"])
    assert body["user"]["roles"] == {"participant": {"pid": pid, "pnum": "P-007"}}
    # D-11 parity: frame returns the hash (research Open Question 5, flagged).
    assert body["user"]["password"] == user["password"]


def test_supplied_free_id_becomes_the_participant_id(client, root, participant_fakes):
    headers, study = root
    wanted = str(ObjectId())
    resp = client.post(PATH, json=_body(study, id=wanted), headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["_id"] == wanted
    assert resp.json()["couchId"] == wanted


def test_blocking_create_work_runs_off_the_event_loop(client, root, participant_fakes, monkeypatch):
    # PyMongo, bcrypt and the SG admin call block; on the loop thread a slow
    # SG answer would stall every other request for up to its timeout.
    import asyncio

    headers, study = root
    seen: list[bool] = []
    provision = participant_fakes.sync_users.provision

    def recording_provision(*args: Any) -> bool:
        try:
            asyncio.get_running_loop()
            seen.append(True)
        except RuntimeError:
            seen.append(False)
        return provision(*args)

    monkeypatch.setattr(participant_fakes.sync_users, "provision", recording_provision)
    resp = client.post(PATH, json=_body(study), headers=headers)
    assert resp.status_code == 200, resp.text
    assert seen == [False]


# --- failures and compensation ------------------------------------------------


def _pid(fakes) -> str:
    return str(next(detail for name, detail in fakes.calls if name == "participants.insert_one"))


def test_sg_provision_failure_is_400_and_removes_the_participant(client, root, participant_fakes):
    headers, study = root
    participant_fakes.sync_users.fail_provision = SyncUserProvisioningError("provision", 500, "boom")
    resp = client.post(PATH, json=_body(study), headers=headers)
    _boom(resp, 400, "Bad Request", "Participant creation failed.")
    assert participant_fakes.writes() == [
        "participants.insert_one",
        "sg.provision",
        "participants.delete_one",
        "sg.delete",
    ]
    assert participant_fakes.raw["participants"].count_documents({}) == 0
    assert participant_fakes.raw["users"].count_documents({"username": USERNAME.lower()}) == 0


def test_users_insert_failure_deletes_the_participant_then_the_sg_user(client, root, participant_fakes):
    headers, study = root
    participant_fakes.fail_on[("users", "insert_one")] = DuplicateKeyError("E11000 duplicate key")
    resp = client.post(PATH, json=_body(study), headers=headers)
    _boom(resp, 400, "Bad Request", "Participant creation failed.")

    pid = _pid(participant_fakes)
    assert participant_fakes.writes() == [
        "participants.insert_one",
        "sg.provision",
        "users.insert_one",
        "participants.delete_one",
        "sg.delete",
    ]
    assert participant_fakes.calls[-1] == ("sg.delete", pid)
    assert participant_fakes.raw["participants"].count_documents({"_id": ObjectId(pid)}) == 0
    assert participant_fakes.raw["users"].count_documents({"roles.participant.pid": pid}) == 0
    assert participant_fakes.raw["users"].count_documents({"username": USERNAME.lower()}) == 0
    assert pid not in participant_fakes.sync_users.users


# Two creates with the same supplied id can both pass the pre-check. The
# unique participants _id decides the race before Sync Gateway is touched:
# the loser neither overwrites the winner's channels nor deletes its user.


def test_race_loser_with_another_study_never_touches_the_winners_sg_user(
    client, root, participant_fakes, monkeypatch
):
    from openwellness_api.compat.coachapp.participants import create as create_module

    headers, study_b = root
    study_a = participant_fakes.seed_study()
    pid = str(ObjectId())
    winner_channels = [pid, f"study:{study_a}", "sharedData"]
    build = create_module.build_participant_doc

    def rival_wins_between_check_and_insert(*args: Any, **kwargs: Any) -> Any:
        # After this request's pre-check, the rival (study A) inserts the
        # participant and provisions its SG user.
        participant_fakes.raw["participants"].insert_one({"_id": ObjectId(pid)})
        participant_fakes.sync_users.users[pid] = {"password": pid, "admin_channels": winner_channels}
        return build(*args, **kwargs)

    monkeypatch.setattr(create_module, "build_participant_doc", rival_wins_between_check_and_insert)
    resp = client.post(PATH, json=_body(study_b, id=pid), headers=headers)

    _boom(resp, 400, "Bad Request", "Participant creation failed.")
    assert participant_fakes.writes() == ["participants.insert_one"]
    assert participant_fakes.sync_users.users[pid]["admin_channels"] == winner_channels
    assert participant_fakes.raw["participants"].count_documents({"_id": ObjectId(pid)}) == 1
    assert participant_fakes.raw["users"].count_documents({"username": USERNAME.lower()}) == 0


def test_any_participant_insert_failure_stops_before_sync_gateway(client, root, participant_fakes):
    headers, study = root
    pid = str(ObjectId())
    participant_fakes.sync_users.users[pid] = {"password": pid, "admin_channels": [pid]}
    participant_fakes.fail_on[("participants", "insert_one")] = RuntimeError("write failed")
    resp = client.post(PATH, json=_body(study, id=pid), headers=headers)
    _boom(resp, 400, "Bad Request", "Participant creation failed.")
    assert participant_fakes.writes() == ["participants.insert_one"]
    assert participant_fakes.sync_users.users[pid] == {"password": pid, "admin_channels": [pid]}


def test_after_its_participant_insert_the_request_owns_even_an_updated_sg_user(
    client, root, participant_fakes
):
    headers, study = root
    pid = str(ObjectId())
    participant_fakes.sync_users.users[pid] = {"password": pid, "admin_channels": [pid]}  # 200
    participant_fakes.fail_on[("users", "insert_one")] = RuntimeError("write failed")
    resp = client.post(PATH, json=_body(study, id=pid), headers=headers)
    _boom(resp, 400, "Bad Request", "Participant creation failed.")
    assert participant_fakes.writes()[-2:] == ["participants.delete_one", "sg.delete"]
    assert pid not in participant_fakes.sync_users.users


@pytest.mark.parametrize("failing", [("participants", "update_one"), ("users", "update_one")])
def test_link_failure_deletes_both_documents_then_the_sg_user(client, root, participant_fakes, failing):
    headers, study = root
    participant_fakes.fail_on[failing] = RuntimeError("write failed")
    resp = client.post(PATH, json=_body(study), headers=headers)
    _boom(resp, 400, "Bad Request", "Participant creation failed.")
    pid = _pid(participant_fakes)
    assert participant_fakes.writes()[-3:] == ["users.delete_one", "participants.delete_one", "sg.delete"]
    assert participant_fakes.raw["participants"].count_documents({"_id": ObjectId(pid)}) == 0
    assert participant_fakes.raw["users"].count_documents({"username": USERNAME.lower()}) == 0
    assert participant_fakes.sync_users.users == {}


@pytest.mark.parametrize("overrides", [{"assignedCoachId": "coach"}, {"participantNumber": "   "}])
def test_values_frame_fails_on_mid_create_fail_before_sg_or_mongo(client, root, participant_fakes, overrides):
    headers, study = root
    resp = client.post(PATH, json=_body(study, **overrides), headers=headers)
    _boom(resp, 400, "Bad Request", "Participant creation failed.")
    _nothing_happened(participant_fakes)


# --- logging ------------------------------------------------------------------


def test_logs_never_carry_password_hash_email_or_username(client, root, participant_fakes, caplog):
    headers, study = root
    caplog.set_level(logging.DEBUG)
    ok = client.post(PATH, json=_body(study), headers=headers)
    assert ok.status_code == 200
    stored_hash = ok.json()["user"]["password"]
    pid = ok.json()["_id"]

    participant_fakes.fail_on[("users", "insert_one")] = DuplicateKeyError(
        f"E11000 dup key {USERNAME.lower()} {EMAIL.lower()}"
    )
    failed = client.post(
        PATH, json=_body(study, username="Other_Name", email="other@example.org"), headers=headers
    )
    assert failed.status_code == 400
    participant_fakes.fail_on.clear()
    participant_fakes.sync_users.fail_provision = SyncUserProvisioningError("provision", 500, "boom")
    client.post(PATH, json=_body(study, username="Third", email="third@example.org"), headers=headers)

    text = caplog.text + json.dumps([r.args for r in caplog.records], default=str)
    for sentinel in (PASSWORD, USERNAME, USERNAME.lower(), EMAIL, EMAIL.lower(), stored_hash, pid,
                     "other_name", "other@example.org"):
        assert sentinel not in text, sentinel
    assert "frame_participants/create failed at users-insert: DuplicateKeyError" in caplog.text
    assert "frame_participants/create failed at sg-provision: SyncUserProvisioningError" in caplog.text


# --- wiring -------------------------------------------------------------------


def test_route_is_mounted_by_create_app_guarded_and_not_exempt():
    routes = [r for r in create_app().routes if isinstance(r, APIRoute) and r.path == PATH]
    assert len(routes) == 1
    route = routes[0]
    assert route.methods == {"POST"}
    assert not (route.openapi_extra or {}).get(ALLOW_UNAUTHENTICATED)
    flat = get_flat_dependant(route.dependant).dependencies
    # D-06: frame's session, never the ow bearer guard.
    assert any(d.call is require_frame_session for d in flat)
    assert not any(d.call is require_write_principal for d in flat)
    assert not any(r.path.startswith("/v1/api/participants") for r in create_app().routes if isinstance(r, APIRoute))


def test_unset_admin_url_warns_once_naming_only_the_keys_and_fails_only_at_use(caplog):
    caplog.set_level(logging.WARNING)
    deps = build_frame_participant_deps(db=object(), settings=SyncGatewaySettings(admin_url="", db=""))
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "SYNC_GATEWAY_ADMIN_URL" in warnings[0].getMessage()
    assert "SYNC_GATEWAY_DB" in warnings[0].getMessage()
    with pytest.raises(ValueError):
        deps.sync_users()


def test_set_admin_url_builds_the_sg_admin_repository_without_warning(caplog):
    caplog.set_level(logging.WARNING)
    deps = build_frame_participant_deps(
        db=object(), settings=SyncGatewaySettings(admin_url="http://sg-vm-secret-host:4985", db="spring")
    )
    assert [r for r in caplog.records if r.levelno == logging.WARNING] == []
    repo = deps.sync_users()
    assert isinstance(repo, SGAdminUserRepository)
    assert deps.sync_users() is repo


def test_unset_admin_url_answers_500_at_use_time(app, client, root, participant_fakes):
    headers, study = root
    app.state.frame_participant_deps = build_frame_participant_deps(
        db=participant_fakes.db, settings=SyncGatewaySettings(admin_url="", db="")
    )
    resp = client.post(PATH, json=_body(study), headers=headers)
    _boom(resp, 500, "Internal Server Error", "An internal server error occurred")
    assert participant_fakes.raw["participants"].count_documents({}) == 0
