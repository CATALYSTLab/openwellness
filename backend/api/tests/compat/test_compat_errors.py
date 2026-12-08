"""D-12's compat error line, and the JSON serializer against frame's shapes.

D-12: where a compat handler fails, the client gets frame's 500 Boom body
with a fixed message, and the operator gets one de-identified line on the
``openwellness_api.compat`` logger:
``compat_error route=<template> step=<step> error=<ExceptionClass> record=<id or ->``.
The exception text never reaches the client or the log (T-11-10).

Lines are captured with a handler attached to that logger, not caplog alone:
``install_compat_logger`` turns propagation off so the line reaches stdout
(and Loki) exactly once.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openwellness_api.compat.shared.errors import (
    FIXED_INTERNAL_MESSAGE,
    compat_logger,
    install_compat_logger,
    log_compat_error,
)
from openwellness_api.compat.shared.js_json import js_dumps, to_js

from .conftest import FrameSeed

LINE = re.compile(
    r"^compat_error route=\S+ step=\S+ error=[A-Za-z_][A-Za-z0-9_]* record=(\S+|-)$"
)
SECRET = "secret text"
INTERNAL = {
    "statusCode": 500,
    "error": "Internal Server Error",
    "message": "An internal server error occurred",
}


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def lines(self) -> list[str]:
        return [record.getMessage() for record in self.records]

    def assert_no_secret(self) -> None:
        for record in self.records:
            assert SECRET not in record.getMessage()
            assert SECRET not in str(record.args)
            assert record.exc_info is None
            assert record.exc_text is None


@pytest.fixture
def capture() -> Iterator[_Capture]:
    handler = _Capture()
    level = compat_logger.level
    compat_logger.addHandler(handler)
    compat_logger.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        compat_logger.removeHandler(handler)
        compat_logger.setLevel(level)


@pytest.fixture
def restore_compat_logger() -> Iterator[None]:
    handlers = list(compat_logger.handlers)
    propagate = compat_logger.propagate
    level = compat_logger.level
    try:
        yield
    finally:
        compat_logger.handlers[:] = handlers
        compat_logger.propagate = propagate
        compat_logger.setLevel(level)


# --------------------------------------------------------------------------- #
# The line
# --------------------------------------------------------------------------- #


def test_log_compat_error_writes_one_de_identified_line(capture: _Capture) -> None:
    log_compat_error(
        route="/api/studies/{id}",
        step="find",
        exc=RuntimeError(SECRET),
        record="5f0000000000000000000001",
    )

    assert capture.lines() == [
        "compat_error route=/api/studies/{id} step=find error=RuntimeError "
        "record=5f0000000000000000000001"
    ]
    assert capture.records[0].levelno == logging.ERROR
    assert capture.records[0].name == "openwellness_api.compat"
    assert LINE.match(capture.lines()[0])
    capture.assert_no_secret()


def test_a_missing_record_is_a_dash(capture: _Capture) -> None:
    log_compat_error(route="/api/studies/{id}", step="find", exc=KeyError(SECRET))

    assert capture.lines() == [
        "compat_error route=/api/studies/{id} step=find error=KeyError record=-"
    ]
    capture.assert_no_secret()


def test_fixed_internal_message_is_booms_500_default() -> None:
    assert FIXED_INTERNAL_MESSAGE == "An internal server error occurred"


def test_install_compat_logger_gives_one_stdout_handler_and_stops_propagation(
    restore_compat_logger: None,
) -> None:
    install_compat_logger()
    install_compat_logger()

    stdout = [
        h
        for h in compat_logger.handlers
        if isinstance(h, logging.StreamHandler) and h.stream is sys.stdout
    ]
    assert len(stdout) == 1
    assert compat_logger.propagate is False
    assert compat_logger.isEnabledFor(logging.ERROR)


# --------------------------------------------------------------------------- #
# The study handler fails as D-12 says
# --------------------------------------------------------------------------- #


class _Failing:
    """A collection whose ``find_one`` raises, or returns ``doc``."""

    def __init__(self, inner: Any, exc: Exception | None = None, doc: Any = None) -> None:
        self._inner = inner
        self._exc = exc
        self._doc = doc

    def __getattr__(self, attr: str) -> Any:
        return getattr(self._inner, attr)

    def find_one(self, *args: Any, **kwargs: Any) -> Any:
        if self._exc is not None:
            raise self._exc
        return self._doc


class _Db:
    def __init__(self, inner: Any, overrides: dict[str, Any]) -> None:
        self._inner = inner
        self._overrides = overrides

    def __getitem__(self, name: str) -> Any:
        return self._overrides.get(name) or self._inner[name]


def _client_with(frame_db: Any, overrides: dict[str, Any]) -> TestClient:
    from openwellness_api.compat.shared.deps import CompatDeps
    from openwellness_api.main import create_app

    from .conftest import fixed_clock

    app: FastAPI = create_app()
    app.state.compat_deps = CompatDeps(
        db=_Db(frame_db, overrides), bucket=None, clock=fixed_clock
    )
    return TestClient(app, raise_server_exceptions=False)


def test_a_failing_study_read_is_a_fixed_500_and_one_line(
    frame_db: Any, frame_seed: FrameSeed, capture: _Capture
) -> None:
    header = frame_seed.root_session()
    study_id = str(ObjectId())
    client = _client_with(
        frame_db, {"studies": _Failing(frame_db["studies"], exc=RuntimeError(SECRET))}
    )

    resp = client.get(f"/api/studies/{study_id}", headers={"Authorization": header})

    assert resp.status_code == 500
    assert resp.json() == INTERNAL
    assert SECRET not in resp.text
    assert capture.lines() == [
        f"compat_error route=/api/studies/{{id}} step=find error=RuntimeError record={study_id}"
    ]
    capture.assert_no_secret()


def test_an_unrenderable_study_is_a_fixed_500_and_one_line(
    frame_db: Any, frame_seed: FrameSeed, capture: _Capture
) -> None:
    header = frame_seed.root_session()
    study_id = ObjectId()
    client = _client_with(
        frame_db,
        # Joi.object() passes any object through for ``_id``; to_js cannot
        # render this one.
        {"studies": _Failing(frame_db["studies"], doc={"_id": object(), "appId": "a"})},
    )

    resp = client.get(f"/api/studies/{study_id}", headers={"Authorization": header})

    assert resp.status_code == 500
    assert resp.json() == INTERNAL
    assert capture.lines() == [
        f"compat_error route=/api/studies/{{id}} step=render error=TypeError record={study_id}"
    ]


def test_a_study_the_schema_refuses_is_a_fixed_500_and_one_line(
    frame_db: Any, frame_seed: FrameSeed, capture: _Capture
) -> None:
    # new Study(doc) throws on the unknown key (11-08); only the class is logged.
    header = frame_seed.root_session()
    study_id = ObjectId()
    client = _client_with(
        frame_db,
        {"studies": _Failing(frame_db["studies"], doc={"_id": study_id, "appId": "a", "x": SECRET})},
    )

    resp = client.get(f"/api/studies/{study_id}", headers={"Authorization": header})

    assert resp.status_code == 500
    assert resp.json() == INTERNAL
    assert capture.lines() == [
        f"compat_error route=/api/studies/{{id}} step=validate error=JoiError record={study_id}"
    ]
    capture.assert_no_secret()


def test_a_failing_session_read_is_a_fixed_500_and_one_line(
    frame_db: Any, frame_seed: FrameSeed, capture: _Capture
) -> None:
    header = frame_seed.root_session()
    client = _client_with(
        frame_db, {"sessions": _Failing(frame_db["sessions"], exc=RuntimeError(SECRET))}
    )

    resp = client.get(f"/api/studies/{ObjectId()}", headers={"Authorization": header})

    assert resp.status_code == 500
    assert resp.json() == INTERNAL
    assert len(capture.lines()) == 1
    assert capture.lines()[0].startswith(
        "compat_error route=/api/studies/{id} step=session error=RuntimeError record="
    )
    assert LINE.match(capture.lines()[0])
    capture.assert_no_secret()


def test_a_twelve_character_study_id_is_looked_up_like_frame(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    """js-bson 1.x casts a 12-character id; frame answers its 404."""
    resp = compat_client.get(
        "/api/studies/abcdefghijkl", headers={"Authorization": frame_seed.root_session()}
    )

    assert resp.status_code == 404
    assert resp.json()["message"] == "Document not found"


# --------------------------------------------------------------------------- #
# to_js / js_dumps (Pitfall 8)
# --------------------------------------------------------------------------- #


def test_aware_datetime_is_to_iso_string() -> None:
    assert to_js(datetime(2026, 1, 2, 3, 4, 5, 678000, tzinfo=UTC)) == "2026-01-02T03:04:05.678Z"


def test_naive_datetime_is_utc() -> None:
    assert to_js(datetime(2026, 1, 2, 3, 4, 5, 678999)) == "2026-01-02T03:04:05.678Z"


def test_offset_datetime_is_converted_to_utc() -> None:
    chicago = timezone(timedelta(hours=-6))
    assert to_js(datetime(2026, 1, 1, 18, 0, 0, tzinfo=chicago)) == "2026-01-02T00:00:00.000Z"


def test_object_id_is_its_hex() -> None:
    oid = ObjectId("5768375f41538f075174a3d1")
    assert to_js(oid) == "5768375f41538f075174a3d1"


def test_nested_documents_convert_and_keep_v_and_null() -> None:
    oid = ObjectId()
    doc = {
        "_id": oid,
        "__v": 0,
        "description": None,
        "tags": [],
        "weeks": [{"at": datetime(2026, 1, 1), "ids": [oid]}],
    }

    assert to_js(doc) == {
        "_id": str(oid),
        "__v": 0,
        "description": None,
        "tags": [],
        "weeks": [{"at": "2026-01-01T00:00:00.000Z", "ids": [str(oid)]}],
    }


def test_an_unknown_type_raises_rather_than_guessing() -> None:
    with pytest.raises(TypeError):
        to_js({"x": object()})


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (12.0, "12"),
        (0.1, "0.1"),
        (1e21, "1e+21"),
        (1e-7, "1e-7"),
        (float("nan"), "null"),
        (-0.0, "0"),
        # A Mongo Int64 reaches frame as a JavaScript number (a double).
        (2**53 + 1, "9007199254740992"),
        ("é ", '"é "'),
        ({"a": [1, None, True]}, '{"a":[1,null,true]}'),
    ],
)
def test_js_dumps_writes_what_json_stringify_writes(value: Any, text: str) -> None:
    assert js_dumps(value) == text


def test_the_study_route_answers_json_stringify_numbers(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    study_id = frame_seed.seed_study(appId="a", endInterventionWeek=12.0)

    resp = compat_client.get(
        f"/api/studies/{study_id}", headers={"Authorization": frame_seed.root_session()}
    )

    assert b'"endInterventionWeek":12}' in resp.content

