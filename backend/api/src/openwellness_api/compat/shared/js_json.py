"""Mongo documents rendered as hapi renders them with ``JSON.stringify``.

Frame returns mongo-models and mongoose documents from its handlers, and hapi
serializes them with ``JSON.stringify`` (research Pitfall 8):

- an ``ObjectId`` becomes its 24-hex string;
- a ``Date`` becomes ``toISOString()``: UTC, always three fractional
  digits, ``Z``;
- every stored field is kept, ``__v`` included, in stored order (pymongo
  returns BSON order);
- numbers print as JavaScript prints them (``12.0`` reads ``12``).

A type ``to_js`` does not know raises ``TypeError`` rather than guessing a
rendering; the route turns that into frame's internal 500 and a logged
``compat_error`` line.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from typing import Any, Final

from bson import ObjectId
from starlette.responses import JSONResponse

from ...event_handlers.hapi import HAPI_HEADERS, JSON_UTF8, js_string

# From 1e21 up, JSON.stringify writes an integral double in exponent form.
_JS_EXPONENT_FORM: Final = 1e21


def iso_ms(value: datetime) -> str:
    """``Date.prototype.toISOString``; a naive datetime is UTC (pymongo's)."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    value = value.astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def to_js(value: Any) -> Any:
    """A Mongo value as the JSON-shaped value ``JSON.stringify`` would write."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return iso_ms(value)
    if isinstance(value, dict):
        return {str(k): to_js(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_js(item) for item in value]
    raise TypeError(f"no JavaScript rendering for {type(value).__name__}")


def _number(value: float) -> str:
    # JSON.stringify writes NaN and Infinity as null; finite numbers as
    # Number.prototype.toString does.
    if not math.isfinite(value):
        return "null"
    return js_string(value)


def js_dumps(value: Any) -> str:
    """``JSON.stringify`` of a value ``to_js`` produced (compact, raw UTF-8)."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        if abs(value) < _JS_EXPONENT_FORM:
            return str(value)
        return _number(float(value))
    if isinstance(value, float):
        return _number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict):
        return "{" + ",".join(
            json.dumps(str(k), ensure_ascii=False) + ":" + js_dumps(v) for k, v in value.items()
        ) + "}"
    if isinstance(value, list):
        return "[" + ",".join(js_dumps(item) for item in value) + "]"
    raise TypeError(f"not JSON-shaped: {type(value).__name__}")


class JsJSONResponse(JSONResponse):
    """A hapi 200 JSON reply: ``JSON.stringify`` bytes, hapi's headers."""

    media_type = JSON_UTF8

    def __init__(self, content: Any, status_code: int = 200) -> None:
        super().__init__(content, status_code=status_code, headers=HAPI_HEADERS)

    def render(self, content: Any) -> bytes:
        return js_dumps(content).encode("utf-8")
