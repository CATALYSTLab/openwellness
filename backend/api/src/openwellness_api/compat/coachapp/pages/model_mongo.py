"""frame's Mongo model reads behind the base PageData readers (11-20).

Frame (``api`` @ ``59dc146``): ``api/server/models/mongoose/participant.js``
and the mongo-models classes under ``api/server/models/``. Each function
reads what frame's model method reads and returns what it resolves to, as a
dict with frame's field names. Every function here only reads (``find_one``,
``find``, ``aggregate``, ``count_documents``).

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
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any, Final

from ...shared.deps import CompatDeps
from ...shared.ids import mongoose_object_id
from ...shared.joi import MISSING

__all__ = [
    "PARTICIPANTS",
    "PARTICIPANT_DEFAULTS",
    "participant_by_id",
]

# Mongoose model ``Participant`` pluralizes to the ``participants`` collection.
PARTICIPANTS: Final = "participants"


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
