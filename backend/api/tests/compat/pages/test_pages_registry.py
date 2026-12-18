"""D-12 page errors and the STUDY_SPECIFIC registry (11-12 Task 3).

Frame: ``api/server/api/pages.js`` 507-511 wraps ``controller.pageFor``
in ``try { ... } catch (error) { return Boom.badRequest(error) }``, which
echoes the internal error's message to the coach. D-12: ow answers the same
400 Boom with the fixed message ``Page could not be generated.`` and writes
one ``compat_error`` line naming the step, the exception class and the
study id, never the exception text.

The registry reads ``STUDY_SPECIFIC`` once per process (``functools.cache``;
the tests clear it). A missing or malformed key sends every study to the
base controller and logs one warning naming the key, never its value.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openwellness_api.compat.shared.errors import compat_logger
from tests.compat.conftest import FrameSeed
from tests.compat.pages.conftest import STUDY_KEYS_ENV, WELLS_ID, seed_participant

SECRET = "secret page text"
PAGE_ERROR = {"statusCode": 400, "error": "Bad Request", "message": "Page could not be generated."}
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def lines(self) -> list[str]:
        return [record.getMessage() for record in self.records]

    def assert_never_holds(self, text: str) -> None:
        for record in self.records:
            assert text not in record.getMessage()
            assert text not in str(record.args)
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
def ported(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from openwellness_api.compat.coachapp.pages import registry

    table: dict[str, Any] = {}
    monkeypatch.setattr(registry, "PORTED", table)
    return table


# --------------------------------------------------------------------------- #
# D-12
# --------------------------------------------------------------------------- #


def _raising_data(exc: BaseException) -> type[Any]:
    from openwellness_api.compat.coachapp.pages.page_data import PageData

    class _Data(PageData):
        def fetch_for(self, page_id: str) -> None:
            raise exc

    return _Data


def test_a_page_data_read_that_raises_is_the_fixed_400_and_one_line(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    pages_study: str,
    capture: _Capture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openwellness_api.compat.coachapp.pages.controller import PageController

    monkeypatch.setattr(PageController, "page_data_cls", _raising_data(RuntimeError(SECRET)))

    resp = compat_client.get(
        f"/api/pages/weekly?studyId={pages_study}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert resp.headers["content-type"] == "application/json; charset=utf-8"
    assert SECRET not in resp.text
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=RuntimeError record={pages_study}"
    ]
    assert capture.records[0].levelno == logging.ERROR
    capture.assert_never_holds(SECRET)


def test_a_page_view_that_raises_names_its_step(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    pages_study: str,
    capture: _Capture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openwellness_api.compat.coachapp.pages.controller import PageController
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    class _View(PageView):
        def generate_content(self, page_id: str) -> Any:
            raise KeyError(SECRET)

    monkeypatch.setattr(PageController, "page_view_cls", _View)

    resp = compat_client.get(
        f"/api/pages/info?studyId={pages_study}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 400
    assert resp.json() == PAGE_ERROR
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_view error=KeyError record={pages_study}"
    ]
    capture.assert_never_holds(SECRET)


def test_the_record_is_the_owners_study(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    pages_study: str,
    capture: _Capture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openwellness_api.compat.coachapp.pages.controller import PageController

    monkeypatch.setattr(PageController, "page_data_cls", _raising_data(ValueError(SECRET)))
    owner = seed_participant(frame_db, pages_study)

    resp = compat_client.get(
        f"/api/pages/dailySummary?owner={owner}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 400
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ValueError record={pages_study}"
    ]
    assert owner not in capture.lines()[0]


def test_the_page_error_message_is_a_module_constant() -> None:
    from openwellness_api.compat.coachapp.pages import routes

    assert routes.PAGE_ERROR_MESSAGE == "Page could not be generated."


# --------------------------------------------------------------------------- #
# Registry over STUDY_SPECIFIC
# --------------------------------------------------------------------------- #


def test_a_ported_controller_serves_its_study_and_only_its_study(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    pages_study: str,
    ported: dict[str, Any],
) -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.controller import PageController
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    class _WellsView(PageView):
        def generate_content(self, page_id: str) -> Any:
            return [{"study": "wells", "page": page_id}]

    class _WellsController(PageController):
        namespace = "wells"
        page_view_cls = _WellsView

    ported["wells"] = _WellsController

    assert type(registry.controller_for(WELLS_ID)) is _WellsController
    for name, key in registry.STUDY_KEYS:
        if name != "wells":
            assert type(registry.controller_for(STUDY_KEYS_ENV[key])) is PageController
    assert type(registry.controller_for(pages_study)) is PageController

    header = frame_seed.root_session()
    wells = compat_client.get(f"/api/pages/weekly?studyId={WELLS_ID}", headers={"Authorization": header})
    base = compat_client.get(f"/api/pages/weekly?studyId={pages_study}", headers={"Authorization": header})

    assert wells.json() == [{"study": "wells", "page": "weekly"}]
    assert base.content == b"[]"


def test_an_unported_key_gets_the_base_even_when_a_later_key_is_ported(
    ported: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # forStudy returns the first matching key's controller: cpap (not
    # ported) wins over wells sharing its id, so the study gets the base.
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.controller import PageController

    class _Wells(PageController):
        namespace = "wells"

    ported["wells"] = _Wells
    monkeypatch.setenv("STUDY_SPECIFIC", json.dumps({**STUDY_KEYS_ENV, "cpapId": WELLS_ID}))
    registry.clear_cache()

    assert type(registry.controller_for(WELLS_ID)) is PageController


def test_study_specific_is_read_once_per_process(monkeypatch: pytest.MonkeyPatch, ported: dict[str, Any]) -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.controller import PageController

    class _Wells(PageController):
        namespace = "wells"

    ported["wells"] = _Wells
    assert type(registry.controller_for(WELLS_ID)) is _Wells

    # A later change to the environment is not seen until the cache clears.
    monkeypatch.setenv("STUDY_SPECIFIC", json.dumps({**STUDY_KEYS_ENV, "wellsId": "other"}))
    assert type(registry.controller_for(WELLS_ID)) is _Wells

    registry.clear_cache()
    assert type(registry.controller_for(WELLS_ID)) is PageController


@pytest.mark.parametrize(
    "raw",
    [None, "", "not json " + SECRET, json.dumps([SECRET]), json.dumps({"smartId": 5, "wellsId": SECRET})],
    ids=["missing", "empty", "not-json", "not-object", "bad-legacy-key"],
)
def test_an_unusable_study_specific_gives_every_study_the_base_and_one_warning(
    monkeypatch: pytest.MonkeyPatch, capture: _Capture, ported: dict[str, Any], raw: str | None
) -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.controller import PageController

    class _Wells(PageController):
        namespace = "wells"

    ported["wells"] = _Wells
    if raw is None:
        monkeypatch.delenv("STUDY_SPECIFIC", raising=False)
    else:
        monkeypatch.setenv("STUDY_SPECIFIC", raw)
    registry.clear_cache()

    for study_id in (WELLS_ID, SECRET, "x"):
        assert type(registry.controller_for(study_id)) is PageController

    assert len(capture.records) == 1
    record = capture.records[0]
    assert record.levelno == logging.WARNING
    assert "STUDY_SPECIFIC" in record.getMessage()
    capture.assert_never_holds(SECRET)


def test_an_unusable_study_specific_still_answers_the_base_page(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    pages_study: str,
    monkeypatch: pytest.MonkeyPatch,
    capture: _Capture,
) -> None:
    from openwellness_api.compat.coachapp.pages import registry

    monkeypatch.delenv("STUDY_SPECIFIC", raising=False)
    registry.clear_cache()

    resp = compat_client.get(
        f"/api/pages/participants?studyId={pages_study}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 200
    assert resp.content == b"[]"


def test_a_non_string_study_key_matches_no_study(
    monkeypatch: pytest.MonkeyPatch, ported: dict[str, Any]
) -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.controller import PageController

    class _Wells(PageController):
        namespace = "wells"

    ported["wells"] = _Wells
    monkeypatch.setenv("STUDY_SPECIFIC", json.dumps({**STUDY_KEYS_ENV, "wellsId": 12345}))
    registry.clear_cache()

    assert type(registry.controller_for("12345")) is PageController
