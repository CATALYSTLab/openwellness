"""Joi 17 as frame runs it: hapi's query validation and mongo-models documents.

Two callers need the same Joi semantics (research Pitfalls 5 and 6):

* :func:`parse_query` is a route's ``validate.query`` block under hapi's
  defaults (``convert: true``, ``abortEarly``, unknown keys refused). hapi
  hands Joi ``request.query``, where a repeated key is an array. Any failure
  answers production frame's fixed ``400 Invalid request payload input``
  (``api/server/fail-action.js``); staging frame echoes Joi's message, which
  the differ compares by status only.
* :meth:`Schema.validate` on a :func:`j_object` is ``new Model(doc)`` in
  mongo-models 3.0.4: the constructor runs ``schema.validate(doc)``, throws
  on an error (a stored document outside a closed schema is hapi's 500), and
  assigns the converted value (Joi's conversions and defaults).

What is reproduced, per Joi 17's ``lib/validator.js`` order (coerce, then
presence and default, then ``allow``, then the type check and rules):

* ``string``: no conversion from other types; ``''`` refused unless
  allowed; ``length(n)`` in UTF-16 code units; ``lowercase()`` converts.
* ``number``: a string matching Joi's number pattern converts (``' 5 '``,
  ``'1e3'``); NaN, ``Infinity`` and integers past ``MAX_SAFE_INTEGER`` are
  refused.
* ``date``: a ``Date`` passes; a number, or a string of digits, is
  milliseconds since the epoch; another string is parsed as ISO 8601.
  Approximation: V8's lenient ``new Date(string)`` accepts more formats than
  ``datetime.fromisoformat``; such a stored string reads as a refusal here.
* ``object()`` with no keys accepts any object (an ObjectId, a sub-document,
  a Date); with keys, the object is closed, children are validated in schema
  order, defaults are appended in schema order, stored key order is kept.
* ``array().items(x)``, with ``.single()`` wrapping a lone value.

Not reproduced (no route here needs them): ``Joi.boolean()``,
``date().iso()``, ``valid()``/``invalid()``, ``min``/``max``.
"""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Self

from starlette.requests import Request

from ...event_handlers.hapi import HapiReply, boom

__all__ = [
    "INVALID_PAYLOAD",
    "MAX_SAFE",
    "MISSING",
    "JoiError",
    "Schema",
    "j_array",
    "j_date",
    "j_number",
    "j_object",
    "j_one_or_many",
    "j_string",
    "j_string_len",
    "js_length",
    "parse_query",
    "query_dependency",
    "to_number",
]

# production frame's failAction message for every validation failure.
INVALID_PAYLOAD: Final = "Invalid request payload input"

# JavaScript Number.MAX_SAFE_INTEGER; Joi refuses numbers outside it.
MAX_SAFE: Final = 2**53 - 1
# Joi 17 number coercion from a string (lib/types/number.js numberRx).
_NUMBER_RX: Final = re.compile(
    r"^\s*[+-]?(?:(?:\d+(?:\.\d*)?)|(?:\.\d+))(?:e([+-]?\d+))?\s*$", re.IGNORECASE
)
# Joi 17 date: a string of digits is a timestamp (lib/types/date.js parse).
_DATE_NUMBER_RX: Final = re.compile(r"^[+-]?\d+(\.\d+)?$")
# ECMAScript's time value range, in milliseconds.
_MAX_DATE_MS: Final = 8.64e15
_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)


class _Missing:
    """An absent key: JavaScript's ``undefined``."""

    def __repr__(self) -> str:
        return "MISSING"


MISSING: Final = _Missing()


class JoiError(ValueError):
    """A Joi refusal. The message names the rule and key path, never a value."""

    def __init__(self, rule: str, path: str = "") -> None:
        super().__init__(f"{path}: {rule}" if path else rule)
        self.rule = rule
        self.path = path


def js_length(value: str) -> int:
    """String length in UTF-16 code units, as JavaScript counts it."""
    return len(value.encode("utf-16-le", "surrogatepass")) // 2


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def to_number(value: Any) -> int | float:
    """``Joi.number()`` with ``convert``: the number, or ``JoiError``.

    An integral result is an ``int`` (JavaScript has one number type; the
    renderers print ``12.0`` as ``12`` either way).
    """
    if isinstance(value, str):
        if not _NUMBER_RX.match(value):
            raise JoiError("number.base")
        number = float(value.strip())
        if not math.isfinite(number):
            # "1e309": parseFloat gives Infinity, and Joi's round-trip
            # check ("Infinity" is not the input's digits) says unsafe.
            raise JoiError("number.unsafe")
        if number.is_integer():
            if abs(number) > MAX_SAFE:
                raise JoiError("number.unsafe")
            return int(number)
        return number
    if not _is_number(value):
        raise JoiError("number.base")
    if isinstance(value, float) and math.isnan(value):
        raise JoiError("number.base")
    if isinstance(value, float) and not math.isfinite(value):
        raise JoiError("number.infinity")
    if abs(value) > MAX_SAFE:
        raise JoiError("number.unsafe")
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _same(allowed: Any, value: Any) -> bool:
    if allowed is None:
        return value is None
    return type(allowed) is type(value) and allowed == value


class Schema:
    """One Joi schema. Builders mutate and return ``self`` (module constants)."""

    def __init__(self) -> None:
        self._required = False
        self._default: Any = MISSING
        self._allow: tuple[Any, ...] = ()

    def required(self) -> Self:
        self._required = True
        return self

    def default(self, value: Any) -> Self:
        """A value (deep-copied per use) or a factory (``joistick/new-*``)."""
        self._default = value
        return self

    def allow(self, *values: Any) -> Self:
        self._allow = self._allow + values
        return self

    def validate(self, value: Any, path: str = "") -> Any:
        """The converted value, ``MISSING`` for an absent optional key."""
        if value is not MISSING:
            value = self._coerce(value)
        if value is MISSING:
            if self._required:
                raise JoiError("any.required", path)
            return self._make_default(path)
        if any(_same(allowed, value) for allowed in self._allow):
            return value
        return self._check(value, path)

    def _make_default(self, path: str) -> Any:
        default = self._default
        if default is MISSING:
            return MISSING
        if callable(default):
            return default()
        return copy.deepcopy(default)

    def _coerce(self, value: Any) -> Any:
        return value

    def _check(self, value: Any, path: str) -> Any:
        return value


class _String(Schema):
    def __init__(self, length: int | None = None, lowercase: bool = False) -> None:
        super().__init__()
        self._length = length
        self._lowercase = lowercase

    def lowercase(self) -> Self:
        self._lowercase = True
        return self

    def _coerce(self, value: Any) -> Any:
        if self._lowercase and isinstance(value, str):
            return value.lower()
        return value

    def _check(self, value: Any, path: str) -> Any:
        if not isinstance(value, str):
            raise JoiError("string.base", path)
        if value == "":
            raise JoiError("string.empty", path)
        if self._length is not None and js_length(value) != self._length:
            raise JoiError("string.length", path)
        return value


class _Number(Schema):
    def _coerce(self, value: Any) -> Any:
        if isinstance(value, str) and _NUMBER_RX.match(value):
            try:
                return to_number(value)
            except JoiError:
                return value
        return value

    def _check(self, value: Any, path: str) -> Any:
        if isinstance(value, str):
            # A string _coerce could not convert.
            raise JoiError("number.base", path)
        try:
            return to_number(value)
        except JoiError as exc:
            raise JoiError(exc.rule, path) from None


def _date_from_ms(ms: float, path: str) -> datetime:
    if not math.isfinite(ms) or abs(ms) > _MAX_DATE_MS:
        raise JoiError("date.base", path)
    # JavaScript Dates hold whole milliseconds.
    return _EPOCH + timedelta(milliseconds=math.trunc(ms))


class _Date(Schema):
    def _coerce(self, value: Any) -> Any:
        if _is_number(value):
            return _date_from_ms(float(value), "")
        if isinstance(value, str):
            text = value.strip()
            if not text:
                raise JoiError("date.base")
            if _DATE_NUMBER_RX.match(value):
                return _date_from_ms(float(value), "")
            try:
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                raise JoiError("date.base") from None
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        return value

    def validate(self, value: Any, path: str = "") -> Any:
        try:
            return super().validate(value, path)
        except JoiError as exc:
            raise JoiError(exc.rule, path) from None

    def _check(self, value: Any, path: str) -> Any:
        if not isinstance(value, datetime):
            raise JoiError("date.base", path)
        return value


_PRIMITIVES: Final = (bool, int, float, str, list, tuple)


class _Object(Schema):
    def __init__(self, keys: Mapping[str, Schema] | None = None) -> None:
        super().__init__()
        self._keys = dict(keys) if keys is not None else None
        self._unknown = False

    def unknown(self) -> Self:
        self._unknown = True
        return self

    def default(self, value: Any = MISSING) -> Self:
        """``object.default()`` with no value builds the object from its keys'
        defaults (Joi 17); with a value, as any schema."""
        if value is MISSING:
            return super().default(lambda: self._check({}, ""))
        return super().default(value)

    def _check(self, value: Any, path: str) -> Any:
        if value is None or isinstance(value, _PRIMITIVES):
            raise JoiError("object.base", path)
        if self._keys is None:
            # Joi.object() without keys: any object, unchanged (ObjectId,
            # Date and sub-documents alike).
            return value
        if not isinstance(value, dict):
            raise JoiError("object.base", path)
        out = dict(value)
        prefix = f"{path}." if path else ""
        for key, child in self._keys.items():
            result = child.validate(out.get(key, MISSING), prefix + key)
            if result is not MISSING:
                out[key] = result
        if not self._unknown:
            for key in out:
                if key not in self._keys:
                    raise JoiError("object.unknown", prefix + str(key))
        return out


class _Array(Schema):
    def __init__(self, items: Schema, single: bool = False) -> None:
        super().__init__()
        self._items = items
        self._single = single

    def _check(self, value: Any, path: str) -> Any:
        if not isinstance(value, list):
            if not self._single:
                raise JoiError("array.base", path)
            value = [value]
        prefix = f"{path}." if path else ""
        out: list[Any] = []
        for index, item in enumerate(value):
            result = self._items.validate(item, f"{prefix}{index}")
            if result is MISSING:
                raise JoiError("array.sparse", f"{prefix}{index}")
            out.append(result)
        return out


def j_string() -> _String:
    """``Joi.string()``."""
    return _String()


def j_string_len(length: int) -> _String:
    """``Joi.string().length(n)``."""
    return _String(length=length)


def j_number(default: Any = MISSING) -> _Number:
    """``Joi.number()``, optionally ``.default(value)``."""
    schema = _Number()
    if default is not MISSING:
        schema.default(default)
    return schema


def j_date() -> _Date:
    """``Joi.date()``."""
    return _Date()


def j_object(keys: Mapping[str, Schema] | None = None) -> _Object:
    """``Joi.object()`` (any object) or ``Joi.object({...})`` (closed)."""
    return _Object(keys)


def j_array(items: Schema) -> _Array:
    """``Joi.array().items(schema)``."""
    return _Array(items)


def j_one_or_many(items: Schema) -> _Array:
    """``Joi.array().items(schema).single()``: one value or a repeated key."""
    return _Array(items, single=True)


def _raw_query(request: Request) -> dict[str, Any]:
    """``request.query`` as hapi builds it: a repeated key is an array."""
    query: dict[str, Any] = {}
    for key, value in request.query_params.multi_items():
        if key in query:
            prev = query[key]
            query[key] = [*prev, value] if isinstance(prev, list) else [prev, value]
        else:
            query[key] = value
    return query


def parse_query(
    request: Request, spec: Mapping[str, Schema], *, allow_unknown: bool = False
) -> dict[str, Any]:
    """Validate ``request.query`` against a route's ``validate.query`` keys.

    Returns the converted query with defaults filled. Raises ``HapiReply``
    with production frame's 400 on any refusal, unknown keys included
    unless ``allow_unknown``.
    """
    schema = _Object(spec)
    if allow_unknown:
        schema.unknown()
    try:
        result: dict[str, Any] = schema.validate(_raw_query(request))
    except JoiError:
        raise HapiReply(boom(400, INVALID_PAYLOAD)) from None
    return result


def query_dependency(
    spec: Mapping[str, Schema], *, allow_unknown: bool = False
) -> Callable[[Request], dict[str, Any]]:
    """A FastAPI dependency running :func:`parse_query` for one route.

    Declared between the scope and group dependencies, it runs where hapi
    validates: after the scope check, before the route's ``pre``.
    """

    def dependency(request: Request) -> dict[str, Any]:
        return parse_query(request, spec, allow_unknown=allow_unknown)

    return dependency
