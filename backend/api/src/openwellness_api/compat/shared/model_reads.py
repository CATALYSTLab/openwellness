"""``Model.findById(id)`` as frame's handlers use it, answered the hapi way.

mongo-models 3.0.4 ``findById`` queries ``{_id: Model._idClass(id)}``
(``Mongodb.ObjectID`` unless the model sets ``_idClass = String``) and builds
the result with ``new Model(doc)``, which throws when the model's Joi schema
refuses the stored document. A mongoose model casts the id the mongoose way
and does not validate on read. Frame's handlers then answer
``Boom.notFound(<message>)`` for no document, or the document, which hapi
renders with ``JSON.stringify``.

Answers:

- an id the cast refuses: hapi's 500, no ``compat_error`` line (client input);
- a read error, a schema refusal or a render failure: hapi's 500 and one
  ``compat_error`` line (D-12), with the record id when it is an ObjectId;
- no document: ``404`` with the route's own Boom message.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from starlette.responses import Response

from ...event_handlers.hapi import boom, internal
from .deps import CompatDeps
from .errors import log_compat_error
from .joi import JoiError, Schema
from .js_json import JsJSONResponse, to_js

__all__ = ["find_by_id_reply", "string_id"]


def string_id(value: str) -> str:
    """``_idClass = String``: the id as given, never refused."""
    return str(value)


def find_by_id_reply(
    deps: CompatDeps,
    *,
    route: str,
    collection: str,
    raw_id: str,
    cast: Callable[[str], Any],
    schema: Schema | None,
    not_found: str,
) -> Response:
    """The reply frame's ``findById`` handler gives for ``raw_id``."""
    try:
        ident = cast(raw_id)
    except InvalidId:
        return internal()
    record = str(ident) if isinstance(ident, ObjectId) else None
    try:
        doc: dict[str, Any] | None = deps.db[collection].find_one({"_id": ident})
    except Exception as exc:
        log_compat_error(route=route, step="find", exc=exc, record=record)
        return internal()
    if doc is None:
        return boom(404, not_found)
    if schema is not None:
        try:
            doc = schema.validate(doc)
        except JoiError as exc:
            log_compat_error(route=route, step="validate", exc=exc, record=record)
            return internal()
    try:
        return JsJSONResponse(to_js(doc))
    except Exception as exc:
        log_compat_error(route=route, step="render", exc=exc, record=record)
        return internal()
