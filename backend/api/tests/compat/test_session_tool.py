"""``session_tool``: mint and revoke a frame session for operations (D-06).

Ops checks (the parity differ, the flip smoke checks) authenticate to the
compat routes the way coachapp does, with a frame session, instead of an ow
bearer JWT. ``mint`` writes one ``sessions`` document in frame's format
(``api/server/models/session.js`` ``Session.create``) and prints only the
session id and the ``Authorization`` value; ``revoke`` deletes it.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import bcrypt
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from openwellness_api.compat.shared import session_tool

from .conftest import FrameSeed

SESSION_LINE = re.compile(r"^SESSION_ID=[0-9a-f]{24}$")
AUTH_LINE = re.compile(r"^AUTHORIZATION=Basic [A-Za-z0-9+/=]+$")


def _mint(db: Any, *args: str) -> int:
    return session_tool.main(["mint", *args], db=db)


def _lines(capsys: pytest.CaptureFixture[str]) -> list[str]:
    return capsys.readouterr().out.splitlines()


def _parse(lines: list[str]) -> tuple[str, str]:
    assert len(lines) == 2, lines
    assert SESSION_LINE.match(lines[0]), lines[0]
    assert AUTH_LINE.match(lines[1]), "AUTHORIZATION line has the wrong shape"
    return lines[0].split("=", 1)[1], lines[1].split("=", 1)[1]


def _username(db: Any, user_id: str) -> str:
    user = db["users"].find_one({"_id": ObjectId(user_id)})
    assert user is not None
    return str(user["username"])


def test_mint_by_username_prints_exactly_two_lines_and_writes_frames_format(
    frame_db: Any, frame_seed: FrameSeed, capsys: pytest.CaptureFixture[str]
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    before = frame_db["sessions"].count_documents({})

    assert _mint(frame_db, "--username", _username(frame_db, user_id)) == 0
    session_id, authorization = _parse(_lines(capsys))

    assert frame_db["sessions"].count_documents({}) == before + 1
    doc = frame_db["sessions"].find_one({"_id": ObjectId(session_id)})
    assert doc is not None
    # Session.create: the Joi schema's keys, userId as a string.
    assert set(doc) == {"_id", "browser", "ip", "key", "lastActive", "os", "timeCreated", "userId"}
    assert doc["userId"] == user_id
    for name in ("browser", "ip", "os"):
        assert isinstance(doc[name], str) and doc[name]
    assert isinstance(doc["lastActive"], datetime)
    assert isinstance(doc["timeCreated"], datetime)
    # generateKeyHash: bcrypt at cost 10 of a fresh UUID v4.
    assert doc["key"].startswith("$2b$10$")
    import base64

    sid, key = base64.b64decode(authorization.split(" ", 1)[1]).decode().split(":", 1)
    assert sid == session_id
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", key)
    assert bcrypt.checkpw(key.encode(), doc["key"].encode())


def test_mint_by_user_id_works_too(
    frame_db: Any, frame_seed: FrameSeed, capsys: pytest.CaptureFixture[str]
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    assert _mint(frame_db, "--user-id", user_id) == 0
    session_id, _ = _parse(_lines(capsys))
    doc = frame_db["sessions"].find_one({"_id": ObjectId(session_id)})
    assert doc is not None and doc["userId"] == user_id


def test_the_minted_session_authenticates_and_revoke_ends_it(
    frame_db: Any,
    frame_seed: FrameSeed,
    compat_client: TestClient,
    capsys: pytest.CaptureFixture[str],
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    study = frame_seed.seed_study(name="S", appId="a")
    assert _mint(frame_db, "--username", _username(frame_db, user_id)) == 0
    session_id, authorization = _parse(_lines(capsys))

    ok = compat_client.get(f"/api/studies/{study}", headers={"Authorization": authorization})
    assert ok.status_code == 200, ok.text

    assert session_tool.main(["revoke", "--session-id", session_id], db=frame_db) == 0
    assert _lines(capsys) == []
    assert frame_db["sessions"].count_documents({"_id": ObjectId(session_id)}) == 0

    gone = compat_client.get(f"/api/studies/{study}", headers={"Authorization": authorization})
    assert gone.status_code == 401
    assert gone.json()["message"] == "Bad username or password"


def test_an_unknown_username_exits_3_and_inserts_nothing(
    frame_db: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _mint(frame_db, "--username", "nobody_here") == 3
    assert _lines(capsys) == []
    assert frame_db["sessions"].count_documents({}) == 0


def test_an_unknown_user_id_exits_3_and_inserts_nothing(
    frame_db: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _mint(frame_db, "--user-id", str(ObjectId())) == 3
    assert _lines(capsys) == []
    assert frame_db["sessions"].count_documents({}) == 0


def test_an_inactive_user_exits_4_and_inserts_nothing(
    frame_db: Any, frame_seed: FrameSeed, capsys: pytest.CaptureFixture[str]
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    frame_db["users"].update_one({"_id": ObjectId(user_id)}, {"$set": {"isActive": False}})
    assert _mint(frame_db, "--username", _username(frame_db, user_id)) == 4
    assert _lines(capsys) == []
    assert frame_db["sessions"].count_documents({}) == 0


@pytest.mark.parametrize("stored", ["false", "FALSE", "yes", 0, None])
def test_an_is_active_compat_would_refuse_exits_4_and_inserts_nothing(
    frame_db: Any, frame_seed: FrameSeed, capsys: pytest.CaptureFixture[str], stored: Any
) -> None:
    # Read as require_frame_session reads it: 'false' in any case is
    # inactive (401 there), a value joi refuses fails the schema (500 there).
    user_id = frame_seed.seed_admin(root=True)
    frame_db["users"].update_one({"_id": ObjectId(user_id)}, {"$set": {"isActive": stored}})
    assert _mint(frame_db, "--user-id", user_id) == 4
    assert _lines(capsys) == []
    assert frame_db["sessions"].count_documents({}) == 0


def test_a_true_string_is_active_and_mints(
    frame_db: Any, frame_seed: FrameSeed, capsys: pytest.CaptureFixture[str]
) -> None:
    user_id = frame_seed.seed_admin(root=True)
    frame_db["users"].update_one({"_id": ObjectId(user_id)}, {"$set": {"isActive": "TRUE"}})
    assert _mint(frame_db, "--user-id", user_id) == 0
    assert frame_db["sessions"].count_documents({}) == 1


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["mint"],
        ["mint", "--username", "a", "--user-id", "5f0000000000000000000001"],
        ["mint", "--user-id", "not-hex"],
        ["revoke"],
        ["revoke", "--session-id", "not-hex"],
        ["frobnicate"],
    ],
)
def test_usage_errors_exit_2_and_touch_nothing(frame_db: Any, argv: list[str]) -> None:
    assert session_tool.main(argv, db=frame_db) == 2
    assert frame_db["sessions"].count_documents({}) == 0


def test_revoking_an_unknown_session_exits_3(frame_db: Any) -> None:
    assert session_tool.main(["revoke", "--session-id", str(ObjectId())], db=frame_db) == 3


def test_python_dash_m_entry_point_exits_2_on_no_args_without_opening_mongo() -> None:
    src = Path(__file__).resolve().parents[2] / "src"
    env = {**os.environ, "PYTHONPATH": str(src) + os.pathsep + os.environ.get("PYTHONPATH", "")}
    proc = subprocess.run(
        [sys.executable, "-m", "openwellness_api.compat.shared.session_tool"],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert proc.returncode == 2, proc.stderr
    assert proc.stdout == ""
