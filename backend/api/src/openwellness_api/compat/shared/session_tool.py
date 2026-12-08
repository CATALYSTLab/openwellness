"""Mint and revoke a frame session for operations checks (D-06).

Compat routes authenticate only with frame's ``Authorization: Basic``
session, so the ops scripts that call them (the parity differ, the flip
smoke checks) mint a session here instead of using an ow bearer JWT, and
revoke it when they exit::

    python -m openwellness_api.compat.shared.session_tool mint --username <name>
    python -m openwellness_api.compat.shared.session_tool mint --user-id <24hex>
    python -m openwellness_api.compat.shared.session_tool revoke --session-id <24hex>

``mint`` writes one ``sessions`` document as frame's ``Session.create``
does (``api/server/models/session.js``): a UUID v4 key hashed with bcrypt
at cost 10, ``userId`` as a string, ``browser``/``ip``/``os`` strings and
both timestamps. It prints exactly two lines and nothing else::

    SESSION_ID=<24hex>
    AUTHORIZATION=Basic <base64(session id:key)>

The plain key exists only in that ``AUTHORIZATION`` line; the database
holds its hash. ``browser`` names this tool, so a minted session is
recognizable in a later session audit.

Exit codes: 0 done; 2 usage (including a malformed id); 3 unknown user, or
no such session to revoke; 4 inactive user, or an ``isActive`` frame's user
schema refuses (read as ``require_frame_session`` reads it). On 2, 3 and 4
nothing is written. Usage errors are found before Mongo is opened.

Runs inside the ``ow_api`` container (``docker compose exec``), which
already holds the database credentials (T-11-14), and opens Mongo the way
the app's lifespan does.
"""

from __future__ import annotations

import argparse
import base64
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Final

import bcrypt
from bson import ObjectId

from .frame_session import joi_is_active

__all__ = ["EXIT_INACTIVE", "EXIT_OK", "EXIT_UNKNOWN", "EXIT_USAGE", "main"]

EXIT_OK: Final = 0
EXIT_USAGE: Final = 2
EXIT_UNKNOWN: Final = 3
EXIT_INACTIVE: Final = 4

SESSIONS: Final = "sessions"
USERS: Final = "users"
TOOL_BROWSER: Final = "openwellness-session-tool"
TOOL_IP: Final = "127.0.0.1"
TOOL_OS: Final = "Other"


class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    """argparse that raises instead of exiting, so ``main`` returns 2."""

    def error(self, message: str) -> Any:  # type: ignore[override]
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        raise _Usage(message)


def _object_id(text: str) -> ObjectId:
    if not ObjectId.is_valid(text) or len(text) != 24:
        raise argparse.ArgumentTypeError("must be a 24-character hex id")
    return ObjectId(text)


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="python -m openwellness_api.compat.shared.session_tool",
        description="Mint or revoke a frame session for ops checks.",
    )
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    mint = sub.add_parser("mint", help="create a session for an active user")
    who = mint.add_mutually_exclusive_group(required=True)
    who.add_argument("--username")
    who.add_argument("--user-id", type=_object_id)
    revoke = sub.add_parser("revoke", help="delete a session")
    revoke.add_argument("--session-id", type=_object_id, required=True)
    return parser


def _open_db() -> Any:
    """frame's Mongo database, opened as the lifespan opens it."""
    from dependency_injector import providers

    from ...config import AppConfig
    from ...container import ApplicationContainer

    container = ApplicationContainer()
    container.app_config.override(providers.Object(AppConfig()))
    return container.repositories.collection_repository()


def _mint(db: Any, username: str | None, user_id: ObjectId | None) -> int:
    query: dict[str, Any] = (
        {"_id": user_id} if user_id is not None else {"username": (username or "").lower()}
    )
    user = db[USERS].find_one(query, {"_id": 1, "isActive": 1})
    if user is None:
        print("session_tool: no such user", file=sys.stderr)
        return EXIT_UNKNOWN
    # The same isActive reading as require_frame_session, so a minted session
    # is one compat accepts: a refused value would 500 on every request.
    try:
        active = joi_is_active(user)
    except ValueError:
        print("session_tool: user's isActive fails frame's schema", file=sys.stderr)
        return EXIT_INACTIVE
    if not active:
        print("session_tool: user is not active", file=sys.stderr)
        return EXIT_INACTIVE

    key = str(uuid.uuid4())
    key_hash = bcrypt.hashpw(key.encode("utf-8"), bcrypt.gensalt(10)).decode("ascii")
    now = datetime.now(UTC)
    inserted = db[SESSIONS].insert_one(
        {
            "browser": TOOL_BROWSER,
            "ip": TOOL_IP,
            "key": key_hash,
            "lastActive": now,
            "os": TOOL_OS,
            "timeCreated": now,
            "userId": str(user["_id"]),
        }
    )
    session_id = str(inserted.inserted_id)
    token = base64.b64encode(f"{session_id}:{key}".encode()).decode("ascii")
    sys.stdout.write(f"SESSION_ID={session_id}\nAUTHORIZATION=Basic {token}\n")
    return EXIT_OK


def _revoke(db: Any, session_id: ObjectId) -> int:
    result = db[SESSIONS].delete_one({"_id": session_id})
    if result.deleted_count != 1:
        print("session_tool: no such session", file=sys.stderr)
        return EXIT_UNKNOWN
    return EXIT_OK


def main(argv: Sequence[str] | None = None, *, db: Any = None) -> int:
    """Run one subcommand; ``db`` is injected by tests, else Mongo is opened."""
    try:
        args = _parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    except _Usage:
        return EXIT_USAGE
    handle = db if db is not None else _open_db()
    if args.command == "mint":
        return _mint(handle, args.username, args.user_id)
    return _revoke(handle, args.session_id)


if __name__ == "__main__":
    sys.exit(main())
