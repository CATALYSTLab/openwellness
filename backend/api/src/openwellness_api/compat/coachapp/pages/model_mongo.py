"""frame's Mongo model reads behind the base PageData readers (11-20).

Frame (``api`` @ ``59dc146``): ``api/server/models/mongoose/participant.js``,
the mongo-models classes ``user.js``, ``admin.js`` and ``fitbit.js``, and
``util.js``. Each function reads what frame's model method reads and returns
what it resolves to, as a dict with frame's field names. Every function here
only reads (``find_one``, ``count_documents``, ``aggregate``); nothing here
writes to Mongo, and nothing calls Fitbit or any other HTTP service.

Participant (mongoose 7). ``Participant.findById(new ObjectID(owner))``
(``pageData.js`` 703-706) returns a hydrated mongoose document, and mongoose
fills each schema path the stored document lacks with the path's
``default`` on hydration (``mongoose/participant.js`` 25-54). The page
getters and the study PageViews read those paths (``participantNumber``,
``startWeight``, ``isActive``...), so :func:`participant_by_id` applies
:data:`PARTICIPANT_DEFAULTS` (D-03 parity). ``event_handlers/mongo_readers.py``
reasons about the same question for the event-handler reads and applies no
defaults there, because its callers compare with ``=== false`` and ``=== 3``,
which a missing field fails as the default does; the page code reads the
values themselves, so here they are filled.

Key order follows mongoose 7's ``Document`` constructor and ``$__init``
[ASSUMED from mongoose 7 source; nothing on a page reads it]: the
non-function defaults are set first, in schema order; the stored fields are
then assigned (a stored value takes its default's place, the others follow
in stored order); ``Date.now``'s ``timeCreated`` is applied last, from
``deps.clock`` in whole milliseconds. Not reproduced: mongoose's casting of a
stored value to its schema type on hydration (a stored string
``participantNumber`` stays a string either way).

``new ObjectID(owner)`` is mongoose's bson 5 ``ObjectId``: a 24-hex string
or a 12-byte string casts (:func:`..shared.ids.mongoose_object_id`), any
other string throws (here :class:`bson.errors.InvalidId`, a page error, D-12),
and ``undefined`` or ``null`` mints a fresh id that matches nothing.

User and Admin (mongo-models 3.0.4). ``User.findById(id)`` and
``Admin.findById(id)`` query ``{_id: Mongodb.ObjectID(id)}``
(:func:`..shared.ids.frame_object_id`; ``undefined``/``null`` mint a fresh id)
and build ``new Model(doc)``, which validates the stored document against the
model's Joi schema (:data:`USER_SCHEMA`, ``user.js`` 12-40; :data:`ADMIN_SCHEMA`,
``admin.js`` 8-24), applies its conversions and defaults, and throws on a
refusal (here :class:`..shared.joi.JoiError`, a page error). Rules
``shared/joi.py`` does not have are local: ``Joi.boolean()`` (as
``pages/routes.py``), ``string().email()`` and ``string().token()``.
Approximation: ``email()`` is checked for one ``@``, a non-empty local part
and a dotted domain of letters, digits and hyphens with an alphabetic top
label; Joi 17 also checks the top label against the IANA list
(``@sideway/address``), which is not reproduced. ``joistick/new-date``
defaults read ``deps.clock`` in whole milliseconds.

Fitbit (``fitbit.js``; 10.1-CONTEXT D-14). ``fetchFitbit`` (``pageData.js``
544-570) reads the participant's active Google Health record first
(:func:`active_google_snapshot`: ``Fitbit.findActiveGoogleSnapshot``,
253-256, filter ``googleActiveQuery`` 57-61, the inclusion projection
:data:`GOOGLE_SNAPSHOT_PROJECTION` 82-88 so no token field can load, sort
``_id`` descending) and turns it into :func:`google_snapshot` (114-138).
With no Google record, frame then tries the legacy record:
``findOneAndRefreshToken`` (170-178) refreshes its token against Fitbit's
OAuth endpoint (``refreshAccessToken`` 426-466) inside an empty ``catch``.
Legacy Fitbit is decommissioned (its OAuth endpoint answers HTTP 410 since
2026-11-02), so that refresh always throws and frame's legacy branch always
leaves ``this.fitbit`` unset. Here the legacy record is never read and Fitbit
is never called, which gives the same answer without loading a token
(prohibition: no Fitbit call, no token read). A failed Google read answers
:func:`unavailable_snapshot` (239-241) with one warning line (the event, the
exception class and the participant id), as frame's ``log.warn``.

Paged participants. :func:`participants_paged` is ``fetchParticipantsPaged``
(``pageData.js`` 712-785): frame's ``toMatch``, ``countDocuments``, the
aggregate with the ``studies``, ``users`` and ``admins`` lookups, sort,
skip and limit, then ``participantGroupId`` from
:func:`.ftmb.pid_to_pgid` and :func:`generate_items`/:func:`generate_pages`
(``util.js`` 82-107). mongoose's ``Aggregate.sort`` reads ``-1``,
``'desc'`` and ``'descending'`` as descending and anything else as
ascending. T-11-66 (accepted): the joined ``users`` and ``admins`` documents
are whole, as frame's are; no route serializes a PageData directly.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Final

from ...shared.deps import CompatDeps
from ...shared.errors import compat_logger
from ...shared.ids import frame_object_id, mongoose_object_id
from ...shared.joi import (
    MISSING,
    JoiError,
    Schema,
    _String,
    j_array,
    j_date,
    j_object,
    j_string,
)
from .components import js_truthy
from .couch import js_string_key
from .moment import js_to_number
from .page_data import js_keys, js_prop

__all__ = [
    "ADMINS",
    "ADMIN_SCHEMA",
    "FITBITS",
    "GOOGLE_SCOPES",
    "GOOGLE_SNAPSHOT_PROJECTION",
    "GOOGLE_STALE_SECONDS",
    "PARTICIPANTS",
    "PARTICIPANT_DEFAULTS",
    "USERS",
    "USER_SCHEMA",
    "active_google_snapshot",
    "admin_by_id",
    "generate_items",
    "generate_pages",
    "google_snapshot",
    "hydrate_participant",
    "participant_by_id",
    "participants_paged",
    "unavailable_snapshot",
    "user_by_id",
]

# Mongoose model ``Participant`` pluralizes to the ``participants`` collection.
PARTICIPANTS: Final = "participants"
USERS: Final = "users"  # user.js collectionName
ADMINS: Final = "admins"  # admin.js collectionName
FITBITS: Final = "fitbits"  # fitbit.js collectionName (641)

# --------------------------------------------------------------------------- #
# Participant
# --------------------------------------------------------------------------- #


def _date_now(deps: CompatDeps) -> datetime:
    """``Date.now``: the clock in whole milliseconds."""
    now = deps.clock()
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


# mongoose/participant.js 25-54: every path with a ``default:``, in schema
# order. A callable is a function default (``Date.now``), applied after the
# stored fields; the others are applied before them.
PARTICIPANT_DEFAULTS: Final[dict[str, Any]] = {
    "timeCreated": _date_now,
    "isActive": True,
    "isDropped": False,
    "googleId": None,
    "deviceId": None,
    "participantNumber": None,
    "user": None,
    "couchbaseUser": None,
    "condition": None,
    "settings": None,
    "study": None,
    "coach": None,
    "assessmentWeight": None,
    "startWeight": None,
    "participantType": 0,
    "heightInInches": 0.0,
    "participantStates": None,
    "age": None,
    "gender": None,
}


def hydrate_participant(deps: CompatDeps, stored: dict[str, Any]) -> dict[str, Any]:
    """The mongoose document for a stored participant: defaults filled, in mongoose's order."""
    doc: dict[str, Any] = {}
    for path, default in PARTICIPANT_DEFAULTS.items():
        if not callable(default):
            doc[path] = default
    doc.update(stored)
    for path, default in PARTICIPANT_DEFAULTS.items():
        if callable(default) and path not in doc:
            factory: Callable[[CompatDeps], Any] = default
            doc[path] = factory(deps)
    return doc


def _absent_id(value: Any) -> bool:
    """``undefined`` or ``null``: an id frame's driver replaces with a fresh one."""
    return value is None or value is MISSING


def participant_by_id(deps: CompatDeps, owner: Any) -> dict[str, Any] | None:
    """``Participant.findById(new ObjectID(owner))`` (``pageData.js`` 703-706)."""
    if _absent_id(owner):
        return None
    oid = mongoose_object_id(owner)
    stored: dict[str, Any] | None = deps.db[PARTICIPANTS].find_one({"_id": oid})
    if stored is None:
        return None
    return hydrate_participant(deps, stored)


# --------------------------------------------------------------------------- #
# User and Admin (mongo-models)
# --------------------------------------------------------------------------- #

_CLOCK: ContextVar[Callable[[], datetime] | None] = ContextVar("pages_model_clock", default=None)
_EMAIL: Final = re.compile(
    r"[^@\s]+@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
)
_TOKEN: Final = re.compile(r"[A-Za-z0-9_]+")


def _new_date() -> datetime:
    """``joistick/new-date``: ``new Date()`` per document, from the read's clock."""
    clock = _CLOCK.get()
    now = clock() if clock is not None else datetime.now(UTC)
    return now.replace(microsecond=now.microsecond // 1000 * 1000)


class _Boolean(Schema):
    """``Joi.boolean()`` (Joi 17, insensitive): ``'true'``/``'false'`` in any case."""

    def _coerce(self, value: Any) -> Any:
        if isinstance(value, str):
            lowered = value.lower()
            if lowered == "true":
                return True
            if lowered == "false":
                return False
        return value

    def _check(self, value: Any, path: str) -> Any:
        if not isinstance(value, bool):
            raise JoiError("boolean.base", path)
        return value


class _RuleString(_String):
    """``Joi.string()`` with ``email()`` or ``token()``."""

    def __init__(self, pattern: re.Pattern[str], rule: str) -> None:
        super().__init__()
        self._pattern = pattern
        self._rule = rule

    def _check(self, value: Any, path: str) -> Any:
        text = super()._check(value, path)
        if not self._pattern.fullmatch(text):
            raise JoiError(self._rule, path)
        return text


def _role() -> Schema:
    return j_object({"id": j_string().required(), "name": j_string().required()})


# user.js 12-40
USER_SCHEMA: Final = j_object(
    {
        "_id": j_object(),
        "email": _RuleString(_EMAIL, "string.email").lowercase().required(),
        "isActive": _Boolean().default(True),
        "password": j_string(),
        "resetPassword": j_object({"token": j_string().required(), "expires": j_date().required()}),
        "roles": j_object(
            {
                "admin": _role(),
                "account": _role(),
                "participant": j_object(
                    {
                        "pid": j_string().required(),
                        "pnum": j_string().required().default("UNKNOWN").allow("", None),
                    }
                ),
            }
        ).default(),
        "timeCreated": j_date().default(_new_date),
        "username": _RuleString(_TOKEN, "string.token").lowercase().required(),
        "location": j_string().default("").allow("", None),
        "verifiedId": j_string().default("").allow("", None),
    }
)

# admin.js 8-24
ADMIN_SCHEMA: Final = j_object(
    {
        "_id": j_object(),
        "groups": j_object().default(),
        "name": j_object(
            {
                "first": j_string().required(),
                "middle": j_string().allow("", None),
                "last": j_string().allow("", None),
            }
        ),
        "permissions": j_object(),
        "timeCreated": j_date().default(_new_date),
        "user": j_object(
            {
                "id": j_string().required(),
                "name": j_string().lowercase().required(),
                "location": j_string().default("").allow("", None),
            }
        ),
        "studyIds": j_array(j_string()),
    }
)


def _mongo_models_find_by_id(
    deps: CompatDeps, collection: str, schema: Schema, ident: Any
) -> dict[str, Any] | None:
    """mongo-models ``findById(id)``: ``new Model(doc)`` for the match, or ``None``."""
    if _absent_id(ident):
        return None
    oid = frame_object_id(ident)
    stored: dict[str, Any] | None = deps.db[collection].find_one({"_id": oid})
    if stored is None:
        return None
    token = _CLOCK.set(deps.clock)
    try:
        validated: dict[str, Any] = schema.validate(stored)
    finally:
        _CLOCK.reset(token)
    return validated


def user_by_id(deps: CompatDeps, user_id: Any) -> dict[str, Any] | None:
    """``User.findById(id)`` (``user.js``, mongo-models)."""
    return _mongo_models_find_by_id(deps, USERS, USER_SCHEMA, user_id)


def admin_by_id(deps: CompatDeps, admin_id: Any) -> dict[str, Any] | None:
    """``Admin.findById(id)`` (``admin.js``, mongo-models)."""
    return _mongo_models_find_by_id(deps, ADMINS, ADMIN_SCHEMA, admin_id)


# --------------------------------------------------------------------------- #
# Fitbit: the Google Health snapshot only
# --------------------------------------------------------------------------- #

# fitbit.js 69-73. shortcut (as frame's): duplicates DEFAULT_SCOPES in
# openwellness google_health/settings.py; change both together.
GOOGLE_SCOPES: Final = (
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
)
# fitbit.js 76
GOOGLE_STALE_SECONDS: Final = 48 * 3600
# fitbit.js 82-88: an inclusion projection, so no token field can load.
GOOGLE_SNAPSHOT_PROJECTION: Final[dict[str, int]] = {
    "_id": 1,
    "scope": 1,
    "reconsentRequiredAt": 1,
    "migrationStatus": 1,
    "lastSyncAt": 1,
}
_AUTH: Final = "auth/"
_WHITESPACE: Final = re.compile(r"\s+")


def _js_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def google_snapshot(doc: Any, now: float) -> dict[str, Any]:
    """``Fitbit.googleSnapshot(doc, now)`` (``fitbit.js`` 114-138); ``now`` in unix seconds."""
    scope = js_prop(doc, "scope")
    text = scope if js_truthy(scope) else ""
    if not isinstance(text, str):
        raise TypeError("(doc.scope || '').split is not a function")
    granted = _WHITESPACE.split(text)
    missing_scopes = ", ".join(
        scope_name[scope_name.index(_AUTH) + len(_AUTH) :]
        for scope_name in GOOGLE_SCOPES
        if scope_name not in granted
    )
    raw = js_prop(doc, "lastSyncAt")
    last = float(raw) if _js_number(raw) else math.nan
    reconsent = js_prop(doc, "reconsentRequiredAt")
    reason: str | None = None
    if reconsent is not None and reconsent is not MISSING:
        reason = "Google Health re-consent needed"
    elif js_prop(doc, "migrationStatus") == "pending":
        reason = "Google Health migration pending"
    elif not math.isfinite(last) or now - last > GOOGLE_STALE_SECONDS:
        reason = "Google Health sync stale"
    return {
        "provider": "googleHealth",
        "devices": [],
        "lastSyncAt": raw if math.isfinite(last) else None,
        "missingScopes": missing_scopes,
        "googleHealthReason": reason,
    }


def unavailable_snapshot() -> dict[str, Any]:
    """``Fitbit.unavailableSnapshot()`` (``fitbit.js`` 239-241)."""
    return {"devices": [], "missingScopes": "", "googleHealthReason": "Fitbit status unavailable (read error)"}


def _now_seconds(deps: CompatDeps) -> float:
    """``Date.now() / 1000``."""
    return math.floor(deps.clock().timestamp() * 1000) / 1000


def active_google_snapshot(deps: CompatDeps, owner: Any) -> dict[str, Any] | None:
    """``Fitbit.findActiveGoogleSnapshot(participantId)`` (``fitbit.js`` 253-256), or ``None``."""
    participant_id = None if owner is MISSING else owner
    doc = deps.db[FITBITS].find_one(
        {"participantId": participant_id, "provider": "googleHealth", "supersededAt": None},
        projection=dict(GOOGLE_SNAPSHOT_PROJECTION),
        sort=[("_id", -1)],
    )
    if not doc:
        return None
    return google_snapshot(doc, _now_seconds(deps))


def google_snapshot_warning(error: BaseException, owner: Any) -> None:
    """frame's ``log.warn({event: 'fitbitGoogleSnapshot', participantId, error})``: class only."""
    record = owner if isinstance(owner, str) and re.fullmatch(r"[0-9a-fA-F]{24}", owner) else "-"
    compat_logger.warning(
        "pages_reader_warning event=fitbitGoogleSnapshot error=%s record=%s", type(error).__name__, record
    )


# --------------------------------------------------------------------------- #
# Paged participants
# --------------------------------------------------------------------------- #


def _number(value: Any) -> Any:
    """A JavaScript number operand: numbers as they are, anything else ``Number(value)``."""
    return value if _js_number(value) else js_to_number(value)


def _js_min(a: Any, b: Any) -> Any:
    """``Math.min(a, b)``: NaN when either is NaN."""
    if (isinstance(a, float) and math.isnan(a)) or (isinstance(b, float) and math.isnan(b)):
        return math.nan
    return a if a <= b else b


def _js_div(a: Any, b: Any) -> float:
    if b == 0:
        if a == 0 or math.isnan(a):
            return math.nan
        return math.inf if a > 0 else -math.inf
    return a / b


def generate_items(limit: Any, num_to_skip: Any, count: Any, fetched: Any) -> dict[str, Any]:
    """``Util.generateItems`` (``util.js`` 82-89)."""
    return {
        "limit": limit,
        "begin": _js_min(_number(num_to_skip) + 1, count),
        "end": _js_min(_number(num_to_skip) + fetched, count),
        "total": count,
    }


def generate_pages(count: Any, page: Any, limit: Any) -> dict[str, Any]:
    """``Util.generatePages`` (``util.js`` 98-107)."""
    ratio = _js_div(count, _number(limit))
    total: Any = 1 if ratio < 1 else (math.ceil(ratio) if math.isfinite(ratio) else ratio)
    current = _number(page)
    prev = current - 1
    nxt = current + 1
    return {
        "total": total,
        "current": page,
        "prev": prev,
        "hasPrev": prev > 0,
        "next": nxt,
        "hasNext": nxt <= total,
    }


def _mongo_int(value: Any, stage: str) -> int:
    """A ``$skip``/``$limit`` operand Mongo accepts: a non-negative whole number."""
    if _js_number(value) and math.isfinite(value) and float(value).is_integer() and value >= 0:
        return int(value)
    raise ValueError(f"{stage} must be a non-negative integer")


def _sort_direction(order: Any) -> int:
    """mongoose ``Aggregate.sort``: ``-1``, ``'desc'`` or ``'descending'`` descend."""
    if order in ("desc", "descending") or (_js_number(order) and order == -1):
        return -1
    return 1


def participants_paged(
    deps: CompatDeps,
    *,
    study_id: Any,
    limit: Any,
    page: Any,
    sort: Any,
    order: Any,
    assigned_coach_id: Any,
    participant_number: Any,
    exclude_inactive: Any,
    in_participant_group: Any,
) -> dict[str, Any]:
    """``fetchParticipantsPaged`` (``pageData.js`` 712-785): ``{items, pages, data}``."""
    from .ftmb import pid_to_pgid

    page_limit: Any = limit if js_truthy(limit) else 20
    num_to_skip = (_number(page) - 1) * _number(page_limit)
    sort_order = {js_string_key(sort): _sort_direction(order)}

    to_match: dict[str, Any] = {}
    if js_truthy(study_id):
        to_match["studyId"] = mongoose_object_id(study_id)
    if js_truthy(assigned_coach_id):
        to_match["assignedCoachId"] = mongoose_object_id(assigned_coach_id)
    if js_truthy(participant_number):
        to_match["participantNumber"] = {"$regex": participant_number, "$options": "i"}
    if js_truthy(exclude_inactive):
        to_match["isActive"] = True

    groups = pid_to_pgid(deps, study_id)
    if in_participant_group is not MISSING:
        operator = "$in" if js_truthy(in_participant_group) else "$nin"
        to_match["couchId"] = {operator: js_keys(groups)}

    collection = deps.db[PARTICIPANTS]
    count = collection.count_documents(to_match)
    pipeline: list[dict[str, Any]] = [
        {"$match": to_match},
        {"$lookup": {"from": "studies", "localField": "studyId", "foreignField": "_id", "as": "study"}},
        {"$lookup": {"from": "users", "localField": "userId", "foreignField": "_id", "as": "user"}},
        {"$lookup": {"from": "admins", "localField": "assignedCoachId", "foreignField": "_id", "as": "coach"}},
        {"$sort": sort_order},
        {"$skip": _mongo_int(num_to_skip, "$skip")},
        {"$limit": _mongo_int(page_limit, "$limit")},
    ]
    participants: list[dict[str, Any]] = list(collection.aggregate(pipeline))
    for participant in participants:
        couch_id = participant.get("couchId", MISSING)
        participant["participantGroupId"] = groups.get(js_string_key(couch_id), MISSING)

    return {
        "items": generate_items(page_limit, num_to_skip, count, len(participants)),
        "pages": generate_pages(count, page, page_limit),
        "data": participants,
    }
