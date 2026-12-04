"""``POST /api/participants``: frame's participant creation.

Lifecycle, in hapi's order for frame's route (``auth: {strategy: 'simple',
scope: 'admin'}``, ``validate.payload``, ``pre: [requireAdminGroup('root'),
usernameCheck, emailCheck, study, pid]``):

1. the router-level ``require_frame_session`` has already answered frame's
   401 (D-06, closing deviation D-a) or the session lookup's 400/500;
2. payload parse, hapi's 400/413/415;
3. scope: ``admin`` must be one of the session's roles, else 403
   ``Insufficient scope`` (``check_scope``);
4. validation, 400 ``Invalid request payload input`` (frame's production
   failAction message);
5. ``requireAdminGroup('root')``: the session's hydrated ``admins`` document
   must have ``root`` among its ``groups`` keys, else 403; no admins
   document is frame's 500 (``check_admin_group``);
6. username 409, email 409, study 404, supplied id 409;
7. insert ``participants``: the unique ``_id`` is the ownership point. A
   rival create with the same supplied ``id`` that passed the pre-check
   loses here and stops before Sync Gateway, so it can neither overwrite
   nor delete the winner's SG user;
8. provision the Sync Gateway user (D-12: before the ``users`` document and
   the links), with frame's credentials (D-14);
9. insert ``users``, ``$set userId``, ``$set roles.participant``. A failure
   from step 8 on deletes the inserted documents newest first, then the SG
   user (this request owns the id), and answers 400 ``Participant creation
   failed.`` (deviation D-b: frame echoes the internal error; its
   concurrent create and broken compensation are not reproduced);
10. both documents are re-read and returned in frame's shape.

Log lines name the step and the exception class only: never a password,
hash, email, username, or the couchId (which is the SG password under D-14).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, Final

from bson import ObjectId
from fastapi import Depends, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response

from openwellness_core.application.repositories.sync_user_repository import (
    SyncUserRepository,
)

from ....event_handlers.hapi import (
    HAPI_HEADERS,
    JSON_UTF8,
    HapiReply,
    boom,
    internal,
    read_hapi_payload,
)
from ...shared.frame_session import (
    FrameCredentials,
    check_admin_group,
    check_scope,
    require_frame_session,
)
from .documents import (
    ParticipantValidationError,
    build_participant_doc,
    build_user_doc,
    participant_response,
    validate_create_payload,
)

logger = logging.getLogger(__name__)

PATH: Final = "/api/participants"
CREATION_FAILED: Final = "Participant creation failed."
SHARED_CHANNEL: Final = "sharedData"


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class FrameParticipantDeps:
    """What the route needs.

    ``db`` is indexable by collection name (a pymongo ``Database`` or the
    core ``MDBCollectionRepository``). ``sync_users`` returns the SG admin
    repository; it is a provider so an unset ``SYNC_GATEWAY_ADMIN_URL`` fails
    this route at use time (500) and never blocks boot (T-10-39).
    """

    db: Any
    sync_users: Callable[[], SyncUserRepository[Any]]
    clock: Callable[[], datetime] = field(default=_utc_now)


def sync_user_channels(couch_id: str, study_id: str) -> list[str]:
    """Frame's ``admin_channels`` for a participant's SG user (D-14)."""
    return [couch_id, f"study:{study_id}", SHARED_CHANNEL]


def _fail(step: str, exc: BaseException) -> None:
    logger.error("frame_participants/create failed at %s: %s", step, exc.__class__.__name__)


def _compensate(
    db: Any,
    inserted: list[tuple[str, ObjectId]],
    sync_users: SyncUserRepository[Any],
    couch_id: str,
) -> None:
    """Undo a partial create: inserted Mongo documents (newest first), then
    the SG user. Each step is attempted even if an earlier one fails.

    Only called after this request inserted the participant, so it owns the
    id and the SG user of that name (deleting a missing user is a no-op).
    """
    for collection, oid in reversed(inserted):
        try:
            db[collection].delete_one({"_id": oid})
        except Exception as exc:
            _fail(f"compensate-{collection}-delete", exc)
    try:
        sync_users.delete(couch_id)
    except Exception as exc:
        _fail("compensate-sg-delete", exc)


async def create_participant(
    request: Request,
    creds: Annotated[FrameCredentials, Depends(require_frame_session)],
) -> Response:
    """Read the body on the event loop, then run the blocking create (PyMongo,
    bcrypt, the Sync Gateway admin call) in the threadpool, as the event
    handlers do, so a slow SG call never stalls other requests."""
    step = "deps"
    try:
        deps: FrameParticipantDeps = request.app.state.frame_participant_deps

        step = "payload"
        parsed = await read_hapi_payload(request)
        if parsed.response is not None:
            return parsed.response
    except Exception as exc:
        _fail(step, exc)
        return internal()
    return await run_in_threadpool(_create, deps, parsed.payload, creds)


def _create(deps: FrameParticipantDeps, payload: Any, creds: FrameCredentials) -> Response:
    """Everything after the payload read, in hapi's order. Blocking."""
    step = "scope"
    try:
        try:
            check_scope(creds, "admin")
        except HapiReply as reply:
            return reply.response

        step = "validate"
        try:
            body = validate_create_payload(payload)
        except ParticipantValidationError:
            return boom(400, "Invalid request payload input")

        db = deps.db
        step = "admin-group"
        try:
            check_admin_group(creds, "root")
        except HapiReply as reply:
            return reply.response

        step = "username-check"
        if db["users"].find_one({"username": body["username"]}, {"_id": 1}) is not None:
            return boom(409, "Username already in use.")

        step = "email-check"
        if db["users"].find_one({"email": body["email"]}, {"_id": 1}) is not None:
            return boom(409, "Email already in use.")

        step = "study-check"
        study_oid = ObjectId(body["studyId"])  # frame's Study.findById throws -> 500
        if db["studies"].find_one({"_id": study_oid}, {"_id": 1}) is None:
            return boom(404, "Study not found for studyId.")

        step = "pid-check"
        if "id" in body:
            pid = ObjectId(body["id"])  # frame's Participant.findById throws -> 500
            if db["participants"].find_one({"_id": pid}, {"_id": 1}) is not None:
                return boom(409, "Participant ID already in use.")
        else:
            pid = ObjectId()
        couch_id = str(pid)

        step = "build"
        now = deps.clock()
        try:
            participant_doc = build_participant_doc(body, pid, study_oid, now)
            user_doc = build_user_doc(body, now)
        except ValueError as exc:
            # Values Joi accepts but frame then fails on mid-create (an
            # uncastable assignedCoachId, a blank participantNumber): refused
            # here, before anything is written anywhere.
            _fail(step, exc)
            return boom(400, CREATION_FAILED)
        user_oid: ObjectId = user_doc["_id"]
        pnum: str = participant_doc["participantNumber"]

        step = "sg-config"
        sync_users = deps.sync_users()

        step = "participants-insert"
        try:
            db["participants"].insert_one(participant_doc)
        except Exception as exc:
            # Nothing of this request exists anywhere. A duplicate _id means
            # a rival create owns the id and its SG user; neither is touched.
            _fail(step, exc)
            return boom(400, CREATION_FAILED)
        inserted: list[tuple[str, ObjectId]] = [("participants", pid)]

        try:
            step = "sg-provision"
            sync_users.provision(
                couch_id, couch_id, sync_user_channels(couch_id, body["studyId"])
            )

            step = "users-insert"
            db["users"].insert_one(user_doc)
            inserted.append(("users", user_oid))

            step = "participants-link-user"
            db["participants"].update_one({"_id": pid}, {"$set": {"userId": user_oid}})

            step = "users-link-participant"
            db["users"].update_one(
                {"_id": user_oid},
                {"$set": {"roles.participant": {"pid": couch_id, "pnum": pnum}}},
            )
        except Exception as exc:
            _fail(step, exc)
            _compensate(db, inserted, sync_users, couch_id)
            return boom(400, CREATION_FAILED)

        step = "respond"
        stored_participant = db["participants"].find_one({"_id": pid})
        stored_user = db["users"].find_one({"_id": user_oid})
        if stored_participant is None or stored_user is None:
            raise LookupError("created documents not readable")
        return JSONResponse(
            participant_response(stored_participant, stored_user),
            status_code=200,
            headers=HAPI_HEADERS,
            media_type=JSON_UTF8,
        )
    except Exception as exc:
        _fail(step, exc)
        return internal()
