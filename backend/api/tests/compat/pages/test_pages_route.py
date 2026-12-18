"""``GET /api/pages/{pageId}`` through ``create_app()`` (R3, 11-12 Task 1).

Frame: ``api/server/api/pages.js`` 455-512 (frame ``api`` @ ``59dc146``).
``auth.scope: 'admin'``; query with ``allowUnknown``; ``pre:
[requireAdminGroup('root'), participant = Participant.findById(owner),
fullQuery]``; the handler takes the study from the owner participant, else
from ``studyId``, else answers 400 ``Missing studyId OR valid owner``, then
``PageController.forStudy(studyId).pageFor(input, pageId)``.

For a study with no controller, frame's base PageData fetches nothing and
the base PageView's ``generateContent`` returns its empty ``content``
(``pageView.js:17-28``): every page id answers ``[]``.
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from bson import ObjectId
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

from tests.compat.conftest import FrameSeed
from tests.compat.pages.conftest import seed_participant

JSON_UTF8 = "application/json; charset=utf-8"
BAD_REQUEST_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Invalid request payload input"}'
)
MISSING_STUDY = {
    "statusCode": 400,
    "error": "Bad Request",
    "message": "Missing studyId OR valid owner",
}
INTERNAL = {
    "statusCode": 500,
    "error": "Internal Server Error",
    "message": "An internal server error occurred",
}
MISSING_AUTH = {"statusCode": 401, "error": "Unauthorized", "message": "Missing authentication"}
INSUFFICIENT_SCOPE = {"statusCode": 403, "error": "Forbidden", "message": "Insufficient scope"}
NOT_ROOT = {
    "statusCode": 403,
    "error": "Forbidden",
    "message": "Missing required group membership.",
}

# The most requested page id in production (11-LIVE-EVIDENCE.md E3).
FIRST_PAGE_ID = "participants"


def _get(client: TestClient, path: str, header: str | None) -> Any:
    headers = {"Authorization": header} if header is not None else {}
    return client.get(path, headers=headers)


def test_a_study_with_no_controller_answers_the_base_pages_empty_content(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str
) -> None:
    resp = _get(
        compat_client,
        f"/api/pages/{FIRST_PAGE_ID}?studyId={pages_study}",
        frame_seed.root_session(),
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.content == b"[]"


def test_head_answers_like_get(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str
) -> None:
    resp = compat_client.head(
        f"/api/pages/{FIRST_PAGE_ID}?studyId={pages_study}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 200


def test_the_owner_participants_study_is_used(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    pages_study: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openwellness_api.compat.coachapp.pages import routes

    seen: list[str] = []
    real = routes.controller_for

    def spy(study_id: str) -> Any:
        seen.append(study_id)
        return real(study_id)

    monkeypatch.setattr(routes, "controller_for", spy)
    owner = seed_participant(frame_db, pages_study)
    other = frame_seed.seed_study(name="Other")

    resp = _get(
        compat_client,
        f"/api/pages/weekly?owner={owner}&studyId={other}",
        frame_seed.root_session(),
    )

    assert resp.status_code == 200
    assert resp.content == b"[]"
    # The owner's study wins over studyId (pages.js:498-501).
    assert seen == [pages_study]


def test_an_unknown_owner_falls_back_to_study_id(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str
) -> None:
    resp = _get(
        compat_client,
        f"/api/pages/info?owner={ObjectId()}&studyId={pages_study}",
        frame_seed.root_session(),
    )

    assert resp.status_code == 200
    assert resp.content == b"[]"


@pytest.mark.parametrize(
    "query",
    ["", "?sort=name", f"?owner={'0' * 24}", "?startDate=2026-01-01&limit=5"],
    ids=["no-query", "no-study", "unknown-owner", "other-keys"],
)
def test_no_study_and_no_valid_owner_is_frames_400(
    compat_client: TestClient, frame_seed: FrameSeed, query: str
) -> None:
    resp = _get(compat_client, f"/api/pages/info{query}", frame_seed.root_session())

    assert resp.status_code == 400
    assert resp.json() == MISSING_STUDY


def test_an_owner_mongoose_cannot_cast_is_hapis_500(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str
) -> None:
    # Participant.findById('not-an-id') is a CastError in the pre: hapi's 500.
    resp = _get(
        compat_client,
        f"/api/pages/info?owner=not-an-id&studyId={pages_study}",
        frame_seed.root_session(),
    )

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


def test_an_owner_participant_without_a_study_is_hapis_500(
    compat_client: TestClient, frame_seed: FrameSeed, frame_db: Any, pages_study: str
) -> None:
    # participant.studyId.toString() on undefined throws outside the try.
    owner = seed_participant(frame_db, None)

    resp = _get(
        compat_client,
        f"/api/pages/info?owner={owner}&studyId={pages_study}",
        frame_seed.root_session(),
    )

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


def test_a_failed_participant_read_is_hapis_500_and_one_line(
    compat_app: FastAPI,
    frame_seed: FrameSeed,
    frame_db: Any,
    pages_study: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # The pre's findById rejects (Mongo timed out or unreachable): hapi's 500.
    secret = "mongo.internal:27017 timed out"

    class Participants:
        def find_one(self, *_args: Any, **_kwargs: Any) -> Any:
            raise ServerSelectionTimeoutError(secret)

    class Db:
        def __getitem__(self, name: str) -> Any:
            return Participants() if name == "participants" else frame_db[name]

    deps = compat_app.state.compat_deps
    compat_app.state.compat_deps = dataclasses.replace(deps, db=Db())
    client = TestClient(compat_app, raise_server_exceptions=False)

    with caplog.at_level("ERROR", logger="openwellness_api.compat"):
        resp = _get(
            client,
            f"/api/pages/info?owner={ObjectId()}&studyId={pages_study}",
            frame_seed.root_session(),
        )

    assert resp.status_code == 500
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.json() == INTERNAL
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [
        "compat_error route=/api/pages/{pageId} step=participant "
        "error=ServerSelectionTimeoutError record=-"
    ]
    assert secret not in caplog.text


@pytest.mark.parametrize(
    "query",
    [
        "order=0",
        "order=2",
        "order=-2",
        "order=x",
        "limit=x",
        "page=x",
        "excludeInactive=yes",
        "owner=",
        "studyId=",
        "sort=a&sort=b",
    ],
)
def test_a_query_joi_refuses_is_production_frames_400(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str, query: str
) -> None:
    resp = _get(
        compat_client,
        f"/api/pages/info?studyId={pages_study}&{query}"
        if not query.startswith("studyId=")
        else f"/api/pages/info?{query}",
        frame_seed.root_session(),
    )

    assert resp.status_code == 400
    assert resp.content == BAD_REQUEST_BYTES


@pytest.mark.parametrize(
    "query",
    ["order=-1", "order=1", "order=0.5", "excludeInactive=TRUE", "excludeInactive=false"],
)
def test_query_values_joi_accepts_pass(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str, query: str
) -> None:
    resp = _get(
        compat_client,
        f"/api/pages/info?studyId={pages_study}&{query}",
        frame_seed.root_session(),
    )

    assert resp.status_code == 200


def test_an_unknown_query_key_is_accepted(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str
) -> None:
    resp = _get(
        compat_client,
        f"/api/pages/info?studyId={pages_study}&whatever=1&cbAdmin=x",
        frame_seed.root_session(),
    )

    assert resp.status_code == 200
    assert resp.content == b"[]"


def test_the_query_defaults_reach_the_controller(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    pages_study: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openwellness_api.compat.coachapp.pages.controller import PageController

    inputs: list[dict[str, Any]] = []
    real = PageController.page_data_for

    def spy(self: PageController, page_input: dict[str, Any], page_id: str) -> Any:
        inputs.append(dict(page_input))
        return real(self, page_input, page_id)

    # The route runs pageFor's two steps itself (D-12 names the failing one).
    monkeypatch.setattr(PageController, "page_data_for", spy)

    resp = _get(
        compat_client,
        f"/api/pages/info?studyId={pages_study}&extra=kept",
        frame_seed.root_session(),
    )

    assert resp.status_code == 200
    (got,) = inputs
    assert got["sort"] == "_id"
    assert got["order"] == 1
    assert got["limit"] == 20
    assert got["page"] == 1
    assert got["excludeInactive"] is False
    assert got["studyId"] == pages_study
    assert got["extra"] == "kept"
    assert got["admin"]["groups"] == {"root": "Root"}


def test_no_session_is_missing_authentication(
    compat_client: TestClient, pages_study: str
) -> None:
    resp = _get(compat_client, f"/api/pages/info?studyId={pages_study}", None)

    assert resp.status_code == 401
    assert resp.json() == MISSING_AUTH


def test_a_participant_session_is_insufficient_scope(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str
) -> None:
    header = frame_seed.seed_session(frame_seed.seed_participant_user())

    resp = _get(compat_client, f"/api/pages/info?studyId={pages_study}", header)

    assert resp.status_code == 403
    assert resp.json() == INSUFFICIENT_SCOPE


def test_a_non_root_admin_is_refused_by_the_group_check(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str
) -> None:
    header = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    resp = _get(compat_client, f"/api/pages/info?studyId={pages_study}", header)

    assert resp.status_code == 403
    assert resp.json() == NOT_ROOT


def test_a_non_root_admin_is_refused_before_the_owner_is_read(
    compat_client: TestClient, frame_seed: FrameSeed
) -> None:
    # requireAdminGroup is the first pre: a bad owner never reaches findById.
    header = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    resp = _get(compat_client, "/api/pages/info?owner=not-an-id", header)

    assert resp.status_code == 403
    assert resp.json() == NOT_ROOT


def test_controller_for_gives_the_base_controller_to_every_study() -> None:
    # A study under no STUDY_SPECIFIC key gets the base. The per-key D-26
    # fallback (every key not in PORTED) is test_pages_slot1.py's (11-14).
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.controller import PageController

    for study_id in ("unknown", str(ObjectId())):
        controller = registry.controller_for(study_id)
        assert type(controller) is PageController
        assert controller.study_id == study_id
        assert controller.namespace == "default"


def test_study_keys_follow_frames_for_study_order() -> None:
    from openwellness_api.compat.coachapp.pages import registry

    assert [name for name, _ in registry.STUDY_KEYS] == [
        "prove",
        "myActivity",
        "cpap",
        "optin",
        "evo",
        "uOfK",
        "fitForSurgery",
        "optToMove",
        "stellar",
        "fitForTreatment",
        "fitToThriveMind",
        "smarter",
        "wells",
    ]
    assert dict(registry.STUDY_KEYS)["wells"] == "wellsId"
    assert dict(registry.STUDY_KEYS)["optin"] == "mPower2Id"


def test_the_pages_prefix_keeps_its_catch_all(compat_client: TestClient) -> None:
    resp = compat_client.post("/api/pages/info")

    assert resp.status_code == 404
