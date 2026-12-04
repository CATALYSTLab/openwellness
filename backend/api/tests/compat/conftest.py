"""Fixtures for the compat routes: frame's Mongo collections and sessions.

``frame_db`` is a mongomock database holding frame's collections. A
``FrameSeed`` writes the documents frame's ``simple`` strategy reads (users,
admins, sessions) and returns the ``Authorization: Basic`` value a coach or
participant would send. ``compat_client`` drives the real ``create_app()``
routing, with ``app.state.compat_deps`` pointed at ``frame_db`` and a fixed
clock, so every case goes through the compat router, the ``HapiReply``
handler and the catch-alls exactly as production wires them.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

# A session key minted the frame way: ``Uuid.v4()`` hashed at cost 10
# (``api/server/models/session.js`` ``generateKeyHash``). No Node bcrypt is
# installed on the authoring host, so the hash was produced with Python's
# bcrypt 5.0.0, ``bcrypt.hashpw(key, bcrypt.gensalt(10))``; it uses the same
# ``$2b$10$`` format Node's bcrypt 5 writes, and the fixture asserts the
# prefix. A ``$2a$`` variant (older Node bcrypt) is the same hash with the
# prefix swapped.
NODE_SESSION_KEY = "0b8f2c3e-5a71-4d9e-8c24-6f1a9e7b3d50"
NODE_SESSION_KEY_HASH = "$2b$10$URyz9l8623.5FL7ZbHmWl.DUu.lGZYxFfQOaWpr5JiRowvkEDO.ym"

FIXED_NOW = datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)


def fixed_clock() -> datetime:
    return FIXED_NOW


def basic(session_id: str, key: str) -> str:
    """The ``Authorization`` value coachapp sends: ``Basic base64(sid:key)``."""
    raw = f"{session_id}:{key}".encode()
    return "Basic " + base64.b64encode(raw).decode("ascii")


@dataclass(frozen=True)
class NodeKey:
    key: str
    hash: str


@pytest.fixture
def node_bcrypt_key() -> NodeKey:
    assert NODE_SESSION_KEY_HASH.startswith("$2b$10$")
    return NodeKey(key=NODE_SESSION_KEY, hash=NODE_SESSION_KEY_HASH)


@pytest.fixture
def frame_db() -> Any:
    """frame's Mongo database: the collections the compat routes read."""
    import mongomock

    db = mongomock.MongoClient()["frame"]
    for name in ("users", "admins", "sessions", "studies", "participants"):
        db.create_collection(name)
    return db


class FrameSeed:
    """Writes the documents frame's ``simple`` strategy reads."""

    def __init__(self, db: Any, key: NodeKey) -> None:
        self.db = db
        self.key = key

    def seed_admin(self, root: bool, *, groups: dict[str, Any] | None = None) -> str:
        """An admin user and its ``admins`` doc; returns the users ``_id`` hex.

        ``root`` puts ``root`` among the admin's ``groups`` keys, as frame's
        ``Admin.isMemberOf`` reads them.
        """
        admin_id = ObjectId()
        user_id = ObjectId()
        if groups is None:
            groups = {"root": "Root"} if root else {"coaches": "Coaches"}
        self.db["admins"].insert_one(
            {"_id": admin_id, "groups": groups, "name": {"first": "Ada"}}
        )
        self.db["users"].insert_one(
            {
                "_id": user_id,
                "username": f"admin{user_id}",
                "email": f"admin{user_id}@example.org",
                "isActive": True,
                "roles": {"admin": {"id": str(admin_id), "name": "Ada"}},
            }
        )
        return str(user_id)

    def seed_participant_user(self) -> str:
        """A participant user and its ``participants`` doc; returns the users id."""
        pid = ObjectId()
        user_id = ObjectId()
        self.db["participants"].insert_one({"_id": pid, "participantNumber": "P1"})
        self.db["users"].insert_one(
            {
                "_id": user_id,
                "username": f"p{user_id}",
                "email": f"p{user_id}@example.org",
                "roles": {"participant": {"pid": str(pid), "pnum": "P1"}},
            }
        )
        return str(user_id)

    def seed_session(self, user_id: str, *, key_hash: str | None = None) -> str:
        """A session for ``user_id``; returns the ``Authorization`` value."""
        session_id = ObjectId()
        self.db["sessions"].insert_one(
            {
                "_id": session_id,
                "userId": user_id,
                "key": key_hash if key_hash is not None else self.key.hash,
                "lastActive": datetime(2026, 1, 1, tzinfo=UTC),
                "timeCreated": datetime(2026, 1, 1, tzinfo=UTC),
            }
        )
        return basic(str(session_id), self.key.key)

    def root_session(self) -> str:
        return self.seed_session(self.seed_admin(root=True))

    def seed_study(self, **fields: Any) -> str:
        study_id = ObjectId()
        self.db["studies"].insert_one({"_id": study_id, **fields})
        return str(study_id)


@pytest.fixture
def frame_seed(frame_db: Any, node_bcrypt_key: NodeKey) -> FrameSeed:
    return FrameSeed(frame_db, node_bcrypt_key)


@pytest.fixture
def compat_app(frame_db: Any) -> FastAPI:
    """``create_app()`` with ``app.state.compat_deps`` on ``frame_db``.

    The lifespan is not run (no Couchbase, Mongo or Redis is opened); only
    the compat deps it would set are installed, with a fixed clock.
    """
    from openwellness_api.compat.shared.deps import CompatDeps
    from openwellness_api.main import create_app

    app = create_app()
    app.state.compat_deps = CompatDeps(db=frame_db, bucket=None, clock=fixed_clock)
    return app


@pytest.fixture
def compat_client(compat_app: FastAPI) -> TestClient:
    return TestClient(compat_app, raise_server_exceptions=False)


@pytest.fixture
def make_compat_client(frame_db: Any) -> Callable[[Callable[[FastAPI], None]], TestClient]:
    """A client on a fresh ``create_app()`` after ``mount(app)`` adds probe routes."""
    from openwellness_api.compat.shared.deps import CompatDeps
    from openwellness_api.main import create_app

    def build(mount: Callable[[FastAPI], None]) -> TestClient:
        app = create_app()
        app.state.compat_deps = CompatDeps(db=frame_db, bucket=None, clock=fixed_clock)
        mount(app)
        return TestClient(app, raise_server_exceptions=False)

    return build
