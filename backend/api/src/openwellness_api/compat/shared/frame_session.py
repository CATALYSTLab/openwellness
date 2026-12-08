"""frame's ``simple`` session strategy as a FastAPI dependency (D-01, D-05, D-06).

D-01: compat routes authenticate exactly as frame does, so a session minted
by either stack is valid on both and a flip or rollback logs nobody out.
``require_frame_session`` reproduces ``@hapi/basic`` 7's header parse and
frame's ``validate`` (``api/server/auth.js``) row for row, from the behavior
table in 11-RESEARCH.md §Frame Session Reproduction:

=====================================================  ===========================
Input                                                  Answer
=====================================================  ===========================
no header, or a first token that is not ``basic``      401 ``Missing authentication``
header not two whitespace-separated parts              400 format error
decoded credentials without ``:``                      400 internal syntax error
empty session id                                       401 missing username
empty key, or a session id frame cannot cast           500
unknown session, key mismatch, missing or inactive     401 ``Bad username or password``
user
=====================================================  ===========================

D-05: a verified key bumps ``sessions.lastActive`` before the user is
checked, as ``session.updateLastActive()`` does, and nothing ever expires.

D-06: the only credential read is ``Authorization: Basic``; ow's own tokens
are never consulted here and stay on ``/v1``.

Scope is ``Object.keys(user.roles)``; ``roles`` holds the hydrated
``accounts``/``admins``/``participants`` documents (``User.hydrateRoles``).
``frame_scope`` is hapi's ``auth.scope`` check (403 ``Insufficient scope``)
and ``require_admin_group`` is ``Preware.requireAdminGroup`` (403 ``Missing
required group membership.``), each a dependency factory. The checks are
frame's, no more and no fewer (D-03).

bcrypt runs at cost 10 on every request, as in frame, so the database and
bcrypt work runs in the threadpool.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated, Any, Final

import bcrypt
from bson.errors import InvalidId
from fastapi import Depends
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse

from ...event_handlers.hapi import HapiReply, boom, internal
from .deps import CompatDeps, get_compat_deps
from .errors import log_compat_error
from .ids import frame_object_id

MISSING_AUTHENTICATION: Final = "Missing authentication"
BAD_FORMAT: Final = "Bad HTTP authentication header format"
BAD_SYNTAX: Final = "Bad header internal syntax"
MISSING_USERNAME: Final = "HTTP authentication header missing username"
BAD_CREDENTIALS: Final = "Bad username or password"
INSUFFICIENT_SCOPE: Final = "Insufficient scope"
MISSING_GROUP: Final = "Missing required group membership."

SESSIONS: Final = "sessions"
USERS: Final = "users"

# ``User.hydrateRoles``: role key, frame collection, id field; frame's order.
_HYDRATED_ROLES: Final = (
    ("account", "accounts", "id"),
    ("admin", "admins", "id"),
    ("participant", "participants", "pid"),
)

# JavaScript's ``split(/\s+/)``.
_WHITESPACE: Final = re.compile(r"\s+")
_NOT_BASE64: Final = re.compile(r"[^A-Za-z0-9+/]")


@dataclass(frozen=True)
class FrameCredentials:
    """``request.auth.credentials`` as frame builds it."""

    scope: tuple[str, ...]
    user: dict[str, Any]
    session: dict[str, Any]
    roles: dict[str, Any]


def _unauthorized(message: str | None) -> HapiReply:
    """``Boom.unauthorized(message, 'Basic')`` with its challenge header."""
    response: JSONResponse = boom(401, message or MISSING_AUTHENTICATION)
    response.headers["WWW-Authenticate"] = (
        f'Basic error="{message}"' if message else "Basic"
    )
    return HapiReply(response)


def _node_base64(text: str) -> str:
    """``Buffer.from(text, 'base64').toString()``.

    Node decodes up to the first ``=``, skips characters outside the
    alphabet (accepting the URL-safe ``-``/``_``), needs no padding, and
    decodes the bytes as UTF-8 with replacement characters.
    """
    text = text.split("=", 1)[0].replace("-", "+").replace("_", "/")
    text = _NOT_BASE64.sub("", text)
    if len(text) % 4 == 1:
        text = text[:-1]
    raw = base64.b64decode(text + "=" * (-len(text) % 4))
    return raw.decode("utf-8", "replace")


def parse_basic(value: str) -> tuple[str, str]:
    """``@hapi/basic`` 7's parse: the session id and key, or its refusal."""
    value = value.strip(" \t")
    if not value:
        raise _unauthorized(None)
    parts = _WHITESPACE.split(value)
    if parts[0].lower() != "basic":
        raise _unauthorized(None)
    if len(parts) != 2:
        raise HapiReply(boom(400, BAD_FORMAT))
    session_id, sep, key = _node_base64(parts[1]).partition(":")
    if not sep:
        raise HapiReply(boom(400, BAD_SYNTAX))
    if not session_id:
        raise _unauthorized(MISSING_USERNAME)
    return session_id, key


def _key_matches(key: str, stored: object) -> bool:
    """``Bcrypt.compare(key, session.key)``.

    FINDING: Node's bcrypt hashes only the first 72 bytes of a longer key;
    bcrypt 5.0.0 raises ``ValueError`` instead (Pitfall 12). Keys are
    36-character UUIDs, so a longer key never matched in frame either: it is
    a mismatch here, never a 500. An unparseable stored hash is a mismatch
    too [ASSUMED: Node's bcrypt resolves false for it]; a stored key that is
    not a string makes Node's ``compare`` reject, which is frame's 500.
    """
    if not isinstance(stored, str):
        raise HapiReply(internal())
    try:
        return bcrypt.checkpw(key.encode("utf-8"), stored.encode("utf-8"))
    except ValueError:
        return False


def _find_by_id(db: Any, collection: str, ident: object) -> dict[str, Any] | None:
    """mongo-models ``findById``: ``None`` id finds nothing; a bad id throws.

    ``findById(undefined)`` builds ``new ObjectID(undefined)``, a fresh id
    that matches no document, so a missing reference reads as not found.
    """
    if ident is None:
        return None
    doc: dict[str, Any] | None = db[collection].find_one({"_id": frame_object_id(ident)})
    return doc


def _hydrate(db: Any, roles: dict[str, Any]) -> dict[str, Any]:
    """``User.hydrateRoles``: the role documents for the role keys present."""
    hydrated: dict[str, Any] = {}
    for role, collection, id_field in _HYDRATED_ROLES:
        ref = roles.get(role)
        if not ref:
            continue
        ident = ref.get(id_field) if isinstance(ref, dict) else None
        hydrated[role] = _find_by_id(db, collection, ident)
    return hydrated


def _joi_is_active(user: dict[str, Any]) -> bool:
    """``isActive: Joi.boolean().default(true)`` as ``new User(doc)`` reads it.

    mongo-models validates with ``convert`` and keeps the converted value
    (joi 17.13.4): absent is ``true``, a boolean stays, a string whose
    lower case is ``'true'`` or ``'false'`` becomes that boolean, and any
    other value fails the schema, so ``User.findById`` throws: hapi's 500.
    """
    value = user.get("isActive", True)
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    raise ValueError(f"isActive is not a Joi boolean: {type(value).__name__}")


def _validate(deps: CompatDeps, session_id: str, key: str, route: str) -> FrameCredentials:
    """frame's ``validate``; raises ``HapiReply`` with frame's refusal."""
    db = deps.db
    # Session.findByCredentials: Assert.ok(key) throws on an empty key, and
    # findById throws on an id the driver cannot cast; both are hapi's 500.
    if not key:
        raise HapiReply(internal())
    try:
        session = _find_by_id(db, SESSIONS, session_id)
    except InvalidId:
        raise HapiReply(internal()) from None
    if session is None or not _key_matches(key, session.get("key")):
        raise _unauthorized(BAD_CREDENTIALS)

    # D-05: bumped before the user is checked, so an inactive or deleted
    # user's session is still touched, exactly as frame does.
    # FINDING (D-03, T-11-12): frame never expires a session and never reads
    # lastActive; a stolen key works until the session document is deleted.
    # frame does not await the update, so a failed bump never fails the
    # request there; it does not here either.
    try:
        db[SESSIONS].update_one(
            {"_id": session["_id"]}, {"$set": {"lastActive": deps.clock()}}
        )
    except Exception as exc:
        log_compat_error(route=route, step="lastActive", exc=exc, record=str(session["_id"]))

    try:
        user = _find_by_id(db, USERS, session.get("userId"))
    except InvalidId:
        raise HapiReply(internal()) from None
    if user is None or not _joi_is_active(user):
        raise _unauthorized(BAD_CREDENTIALS)
    # FINDING [ASSUMED]: mongo-models validates the user against frame's Joi
    # schema when it builds the instance; a document that fails it is not
    # reproduced here. Joi's ``roles: Joi.object().default()`` gives {}.
    roles = user.get("roles")
    if not isinstance(roles, dict):
        roles = {}
    try:
        hydrated = _hydrate(db, roles)
    except InvalidId:
        raise HapiReply(internal()) from None
    return FrameCredentials(
        scope=tuple(str(role) for role in roles),
        user=user,
        session=session,
        roles=hydrated,
    )


async def require_frame_session(
    request: Request, deps: Annotated[CompatDeps, Depends(get_compat_deps)]
) -> FrameCredentials:
    """The authenticated frame credentials, or frame's refusal."""
    session_id, key = parse_basic(request.headers.get("authorization") or "")
    route = _route_template(request)
    try:
        return await run_in_threadpool(_validate, deps, session_id, key, route)
    except HapiReply:
        raise
    except Exception as exc:
        # Any other failure inside frame's validate is hapi's 500 (D-12).
        record = session_id if _is_hex_id(session_id) else None
        log_compat_error(route=route, step="session", exc=exc, record=record)
        raise HapiReply(internal()) from None


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "-"


def _is_hex_id(value: str) -> bool:
    return len(value) == 24 and all(c in "0123456789abcdefABCDEF" for c in value)


def check_scope(creds: FrameCredentials, *scopes: str) -> None:
    """hapi's ``auth.scope``: one of ``scopes`` among the session's roles.

    For routes whose payload hapi parses before the scope check, the handler
    calls this after parsing; other routes use ``frame_scope``.
    """
    if not any(scope in creds.scope for scope in scopes):
        raise HapiReply(boom(403, INSUFFICIENT_SCOPE))


def frame_scope(*scopes: str) -> Callable[..., Awaitable[FrameCredentials]]:
    """Dependency: the session, which must hold one of ``scopes``."""

    async def dependency(
        creds: Annotated[FrameCredentials, Depends(require_frame_session)],
    ) -> FrameCredentials:
        check_scope(creds, *scopes)
        return creds

    return dependency


def check_admin_group(creds: FrameCredentials, *groups: str) -> None:
    """``Preware.requireAdminGroup(groups)`` on authenticated credentials.

    ``Admin.isMemberOf(group)`` is ``this.groups.hasOwnProperty(group)``: a
    key present with any value is membership. Joi defaults ``groups`` to {}.
    FINDING (D-03): frame reads ``credentials.roles.admin`` without a guard,
    so a session with no hydrated admin document throws (500) instead of a
    403; reproduced as is.

    For routes where the group ``pre`` runs after hapi's payload validation,
    the handler calls this after validating; other routes use
    ``require_admin_group``.
    """
    admin = creds.roles.get("admin")
    if not isinstance(admin, dict):
        raise HapiReply(internal())
    admin_groups = admin.get("groups", {})
    if admin_groups is None:
        raise HapiReply(internal())
    if not (isinstance(admin_groups, dict) and any(group in admin_groups for group in groups)):
        raise HapiReply(boom(403, MISSING_GROUP))


def require_admin_group(*groups: str) -> Callable[..., Awaitable[FrameCredentials]]:
    """Dependency: ``Preware.requireAdminGroup(groups)`` (``check_admin_group``)."""

    async def dependency(
        creds: Annotated[FrameCredentials, Depends(require_frame_session)],
    ) -> FrameCredentials:
        check_admin_group(creds, *groups)
        return creds

    return dependency
