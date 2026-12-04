"""frame's ``simple`` session strategy as a FastAPI dependency (D-01, D-06).

Mirrors ``api/server/auth.js``: ``Authorization: Basic base64(sessionId:key)``,
the session found in frame's ``sessions``, the key bcrypt-compared, the user
loaded and its roles hydrated. Scope is the keys of ``user.roles``.
"""

from __future__ import annotations

import base64
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any, Final

import bcrypt
from bson import ObjectId
from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from ...event_handlers.hapi import HapiReply, boom
from .deps import CompatDeps, get_compat_deps

MISSING_AUTHENTICATION: Final = "Missing authentication"
BAD_CREDENTIALS: Final = "Bad username or password"
INSUFFICIENT_SCOPE: Final = "Insufficient scope"
MISSING_GROUP: Final = "Missing required group membership."


@dataclass(frozen=True)
class FrameCredentials:
    """``request.auth.credentials`` as frame builds it."""

    scope: tuple[str, ...]
    user: dict[str, Any]
    session: dict[str, Any]
    roles: dict[str, Any]


def _unauthorized(message: str | None) -> HapiReply:
    response: JSONResponse = boom(401, message or MISSING_AUTHENTICATION)
    response.headers["WWW-Authenticate"] = "Basic"
    return HapiReply(response)


def _validate(deps: CompatDeps, session_id: str, key: str) -> FrameCredentials:
    db = deps.db
    session = db["sessions"].find_one({"_id": ObjectId(session_id)})
    if session is None or not bcrypt.checkpw(key.encode(), str(session["key"]).encode()):
        raise _unauthorized(BAD_CREDENTIALS)
    db["sessions"].update_one({"_id": session["_id"]}, {"$set": {"lastActive": deps.clock()}})
    user = db["users"].find_one({"_id": ObjectId(session["userId"])})
    if user is None:
        raise _unauthorized(BAD_CREDENTIALS)
    roles = user.get("roles") or {}
    hydrated: dict[str, Any] = {}
    admin = roles.get("admin")
    if admin:
        hydrated["admin"] = db["admins"].find_one({"_id": ObjectId(admin["id"])})
    return FrameCredentials(scope=tuple(roles), user=user, session=session, roles=hydrated)


async def require_frame_session(
    request: Request, deps: Annotated[CompatDeps, Depends(get_compat_deps)]
) -> FrameCredentials:
    header = request.headers.get("authorization") or ""
    if not header:
        raise _unauthorized(None)
    _, _, token = header.partition(" ")
    session_id, _, key = base64.b64decode(token).decode().partition(":")
    return await run_in_threadpool(_validate, deps, session_id, key)


def frame_scope(*scopes: str) -> Callable[..., Awaitable[FrameCredentials]]:
    """hapi ``auth.scope``: one of ``scopes`` among the session's roles."""

    async def dependency(
        creds: Annotated[FrameCredentials, Depends(require_frame_session)],
    ) -> FrameCredentials:
        if not any(scope in creds.scope for scope in scopes):
            raise HapiReply(boom(403, INSUFFICIENT_SCOPE))
        return creds

    return dependency


def require_admin_group(*groups: str) -> Callable[..., Awaitable[FrameCredentials]]:
    """``Preware.requireAdminGroup(groups)``."""

    async def dependency(
        creds: Annotated[FrameCredentials, Depends(require_frame_session)],
    ) -> FrameCredentials:
        admin_groups = (creds.roles.get("admin") or {}).get("groups") or {}
        if not any(group in admin_groups for group in groups):
            raise HapiReply(boom(403, MISSING_GROUP))
        return creds

    return dependency
