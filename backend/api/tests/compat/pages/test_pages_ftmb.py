"""The FTMB literal page routes (R3, 11-13).

Frame (``api`` @ ``59dc146``):

- ``api/server/api/pages.js`` 153-159 (``fetchDayData``) and 423-451
  (``GET /pages/daily/ftmb``): ``auth.scope: 'admin'``; ``validate.query:
  {owner: Joi.string().required(), start: Joi.number().required(), end:
  Joi.number().required()}``; ``pre: [Preware.requireAdminGroup('root')]``
  (line 439). The handler answers ``[FTMBDaily.generateHeader()]
  .concat(rows)`` for ``new FTMBDaily(owner, -1,
  Moment.unix(start).startOf('isoweek'), Moment.unix(end).endOf('isoweek'))``
  after ``fetch()``. No ``try``/``catch``: a failed read is hapi's 500.
- ``api/server/models/pages/ftmbDatum.js`` (the reads, 193-255, and the
  per-date accessors, 292-351) and ``ftmbDaily.js`` (header 14-25, fetch
  27-35, rows 37-52, ``goalTypeOn`` 54-169).

The process zone is America/Chicago (frame and ``ow_api`` read ``TZ`` from
the same ``.env``). The golden derivation is in ``golden/README.md``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.compat.conftest import FrameSeed, fixed_clock
from tests.compat.pages.fake_couch import FakeBucket, FakeCluster

GOLDEN = Path(__file__).parent / "golden"
JSON_UTF8 = "application/json; charset=utf-8"
BAD_REQUEST = {"statusCode": 400, "error": "Bad Request", "message": "Invalid request payload input"}
INTERNAL = {
    "statusCode": 500,
    "error": "Internal Server Error",
    "message": "An internal server error occurred",
}
MISSING_AUTH = {"statusCode": 401, "error": "Unauthorized", "message": "Missing authentication"}
INSUFFICIENT_SCOPE = {"statusCode": 403, "error": "Forbidden", "message": "Insufficient scope"}
NOT_ROOT = {"statusCode": 403, "error": "Forbidden", "message": "Missing required group membership."}
NOT_FOUND = {"statusCode": 404, "error": "Not Found", "message": "Not Found"}

OWNER = "5a0c3e2b9f1d4c0012345678"
OTHER = "5a0c3e2b9f1d4c0087654321"

FITBIT_VIEW = ("fitbitRecord", "summariesByOwnerAndFitbitDateAndCreatedAt")
GOAL_VIEW = ("goal", "byOwnerAndStartDateAndCreatedAt")
SURVEY_VIEW = ("surveyResult", "byOwnerAndSurveyDateAndCreatedAt")
PA_VIEW = ("physicalActivity", "allByOwnerAndDateOfActivityAndCreatedAt")

# America/Chicago (CST, UTC-6), December 2019.
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
WED_1204 = 1575439200  # Wed 2019-12-04 00:00
WED_1204_NOON = 1575482400  # Wed 2019-12-04 12:00
THU_1205_22 = 1575604800  # Thu 2019-12-05 22:00 = Fri 2019-12-06 04:00 UTC
FRI_1206_09 = 1575644400  # Fri 2019-12-06 09:00 = 15:00 UTC
SAT_1207 = 1575698400  # Sat 2019-12-07 00:00 = 06:00 UTC
SAT_1207_1830 = 1575765000  # Sat 2019-12-07 18:30 = Sun 2019-12-08 00:30 UTC
SUN_1208_END = 1575871199  # Sun 2019-12-08 23:59:59 (.999 floored)
MON_1209 = 1575871200  # Mon 2019-12-09 00:00
TUE_1210 = 1575957600  # Tue 2019-12-10 00:00 = 06:00 UTC
TUE_1210_NOON = 1575979200  # Tue 2019-12-10 12:00


def seed_fit2thrive(bucket: FakeBucket, cluster: FakeCluster) -> None:
    """Two weeks of one participant's FTMB data (golden/README.md)."""
    # Fitbit daily summaries: the view's key holds the Fitbit date; frame
    # files each under the UTC date of its ``date`` (ftmbDatum.js:213).
    bucket.add(FITBIT_VIEW, [OWNER, "2019-12-02", 1575300000], {"date": MON_1202, "steps": 4000, "mvpa": 20})
    bucket.add(FITBIT_VIEW, [OWNER, "2019-12-05", 1575610000], {"date": THU_1205_22, "steps": 1849, "mvpa": 15})
    bucket.add(FITBIT_VIEW, [OWNER, "2019-12-07", 1575700000], {"date": SAT_1207, "steps": 2500, "mvpa": 30})
    bucket.add(FITBIT_VIEW, [OWNER, "2019-12-10", 1575960000], {"date": TUE_1210, "steps": 7001, "mvpa": 40})
    bucket.add(FITBIT_VIEW, [OTHER, "2019-12-03", 1575400000], {"date": MON_1202, "steps": 9, "mvpa": 9})
    # Goals: the view row's value carries the id; the document is read by id.
    for doc_id, start, steps in (
        ("goal-1", MON_1202, 1664),
        ("goal-2", WED_1204, 1479),
        ("goal-3", SAT_1207, 3210),
        ("goal-4", MON_1209, 5000),
    ):
        bucket.add(GOAL_VIEW, [OWNER, start, start + 100], {"id": doc_id})
        cluster.put(doc_id, {"type": "Goal", "owner": OWNER, "startDate": start, "steps": steps}, rev=f"2-{doc_id}")
    # Survey results, latest per day (group_level 2), read by id.
    for doc_id, day, rating, met, goal_type, based_on in (
        ("survey-1", "2019-12-02", 3, True, 1, 1849),
        ("survey-2", "2019-12-04", 4, False, 1, 1700),
        ("survey-3", "2019-12-07", 2, False, 4, 3210),
        ("survey-4", "2019-12-08", 1, True, 5, 2000),
    ):
        bucket.add(SURVEY_VIEW, [OWNER, day, 1575300000], {"id": doc_id})
        cluster.put(
            doc_id,
            {
                "type": "SurveyResult",
                "owner": OWNER,
                "surveyDate": day,
                "symptomRating": rating,
                "goalWasMet": met,
                "goalType": goal_type,
                "calculatedSteps": based_on,
            },
        )
    # Manual activities, summed per UTC date (physical-activity.js:127-143).
    bucket.add(PA_VIEW, [OWNER, FRI_1206_09, 1575650000], {"date": FRI_1206_09, "steps": 500, "mvpa": 10})
    bucket.add(PA_VIEW, [OWNER, FRI_1206_09 + 3600, 1575650001], {"date": FRI_1206_09 + 3600, "steps": 300, "mvpa": 5})
    bucket.add(PA_VIEW, [OWNER, SAT_1207_1830, 1575770000], {"date": SAT_1207_1830, "steps": 700, "mvpa": 12})


@pytest.fixture
def couch() -> tuple[FakeBucket, FakeCluster]:
    return FakeBucket(), FakeCluster()


@pytest.fixture
def client(
    frame_db: Any, couch: tuple[FakeBucket, FakeCluster], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    from openwellness_api.compat.shared.deps import CompatDeps
    from openwellness_api.main import create_app

    monkeypatch.setenv("TZ", "America/Chicago")
    app = create_app()
    bucket, cluster = couch
    app.state.compat_deps = CompatDeps(db=frame_db, bucket=bucket, clock=fixed_clock, cluster=cluster)
    yield TestClient(app, raise_server_exceptions=False)


def _get(client: TestClient, path: str, header: str | None) -> Any:
    headers = {"Authorization": header} if header is not None else {}
    return client.get(path, headers=headers)


def _golden(name: str) -> Any:
    return json.loads((GOLDEN / name).read_text())


def _daily(start: int = WED_1204_NOON, end: int = WED_1204_NOON) -> str:
    return f"/api/pages/daily/ftmb?owner={OWNER}&start={start}&end={end}"


# --------------------------------------------------------------------------- #
# GET /api/pages/daily/ftmb
# --------------------------------------------------------------------------- #


def test_daily_ftmb_answers_the_golden_body(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    seed_fit2thrive(*couch)

    resp = _get(client, _daily(), frame_seed.root_session())

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.json() == _golden("ftmb_daily.json")


def test_daily_ftmb_reads_what_frames_models_read(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_fit2thrive(bucket, cluster)

    resp = _get(client, _daily(), frame_seed.root_session())

    assert resp.status_code == 200
    calls = {(design, view): opts for design, view, opts in bucket.calls}
    # FitbitRecord.fetchSummariesInRange: local dates of start and end, group_level 2.
    fitbit = calls[FITBIT_VIEW]
    assert fitbit["startkey"] == [OWNER, "2019-12-02", 0]
    assert fitbit["endkey"] == [OWNER, "2019-12-08", 99999999999]
    assert fitbit["inclusive_end"] is True
    assert fitbit["group_level"] == 2
    # Goal.fetchForParticipant: unix bounds, group_level 2, stale BEFORE.
    goal = calls[GOAL_VIEW]
    assert goal["startkey"] == [OWNER, MON_1202, 0]
    assert goal["endkey"] == [OWNER, SUN_1208_END, 999999999999]
    assert goal["group_level"] == 2
    assert "scan_consistency" in goal
    # SurveyResult.fetchWithRange(..., false): group_level 2 with reduce, stale BEFORE.
    survey = calls[SURVEY_VIEW]
    assert survey["startkey"] == [OWNER, "2019-12-02", 0]
    assert survey["endkey"] == [OWNER, "2019-12-08", 99999999999999]
    assert survey["group_level"] == 2
    assert survey["reduce"] is True
    assert "scan_consistency" in survey
    # PhysicalActivity.fetchAll: unix bounds, map rows.
    activity = calls[PA_VIEW]
    assert activity["startkey"] == [OWNER, MON_1202, 0]
    assert activity["endkey"] == [OWNER, SUN_1208_END, 99999999999]
    assert "group_level" not in activity
    # Documents are read by key (no index); every statement is a constant.
    from openwellness_api.compat.coachapp.pages import couch as couch_reads

    statements = {statement for statement, _ in cluster.calls}
    assert statements == {couch_reads.N1QL_DOCS_BY_ID.replace("{keyspace}", "`spring`")}


def test_daily_ftmb_spans_every_iso_week_from_start_to_end(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    seed_fit2thrive(*couch)

    # Sunday noon to Tuesday noon: the iso weeks of 12-02 and 12-09.
    resp = _get(client, _daily(SAT_1207 + 36 * 3600, TUE_1210_NOON), frame_seed.root_session())

    assert resp.status_code == 200
    body = resp.json()
    assert [row[0] for row in body[1:]] == [f"12/{d}/2019" for d in range(2, 16)]
    assert body[1:8] == _golden("ftmb_daily.json")[1:]
    assert body[9] == ["12/10/2019", None, None, False, 7001, 0, None, None]


def test_daily_ftmb_with_no_data_is_the_header_and_seven_empty_days(
    client: TestClient, frame_seed: FrameSeed
) -> None:
    resp = _get(client, _daily(), frame_seed.root_session())

    assert resp.status_code == 200
    body = resp.json()
    assert body[0] == _golden("ftmb_daily.json")[0]
    assert body[1:] == [
        [f"12/{d}/2019", None, None, False, 0, 0, None, None] for d in range(2, 9)
    ]


def test_head_answers_like_get(client: TestClient, frame_seed: FrameSeed) -> None:
    resp = client.head(_daily(), headers={"Authorization": frame_seed.root_session()})

    assert resp.status_code == 200


@pytest.mark.parametrize(
    "query",
    [
        f"owner={OWNER}&start={WED_1204_NOON}",
        f"owner={OWNER}&end={WED_1204_NOON}",
        f"start={WED_1204_NOON}&end={WED_1204_NOON}",
        f"owner={OWNER}&start=monday&end={WED_1204_NOON}",
        f"owner={OWNER}&start={WED_1204_NOON}&end={WED_1204_NOON}&extra=1",
    ],
    ids=["no-end", "no-start", "no-owner", "start-not-a-number", "unknown-key"],
)
def test_a_query_joi_refuses_is_production_frames_400(
    client: TestClient, frame_seed: FrameSeed, query: str
) -> None:
    resp = _get(client, f"/api/pages/daily/ftmb?{query}", frame_seed.root_session())

    assert resp.status_code == 400
    assert resp.json() == BAD_REQUEST


def test_no_session_is_missing_authentication(client: TestClient) -> None:
    resp = _get(client, _daily(), None)

    assert resp.status_code == 401
    assert resp.json() == MISSING_AUTH


def test_a_participant_session_is_insufficient_scope(client: TestClient, frame_seed: FrameSeed) -> None:
    header = frame_seed.seed_session(frame_seed.seed_participant_user())

    resp = _get(client, _daily(), header)

    assert resp.status_code == 403
    assert resp.json() == INSUFFICIENT_SCOPE


def test_a_non_root_admin_is_refused_by_the_group_check(client: TestClient, frame_seed: FrameSeed) -> None:
    header = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    resp = _get(client, _daily(), header)

    assert resp.status_code == 403
    assert resp.json() == NOT_ROOT


def test_get_pages_daily_reaches_the_page_id_handler(
    client: TestClient, frame_seed: FrameSeed, pages_study: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openwellness_api.compat.coachapp.pages.controller import PageController

    seen: list[str] = []
    real = PageController.page_data_for

    def spy(self: PageController, page_input: dict[str, Any], page_id: str) -> Any:
        seen.append(page_id)
        return real(self, page_input, page_id)

    monkeypatch.setattr(PageController, "page_data_for", spy)

    resp = _get(client, f"/api/pages/daily?studyId={pages_study}", frame_seed.root_session())

    assert resp.status_code == 200
    assert resp.content == b"[]"
    assert seen == ["daily"]


def test_a_deeper_path_is_the_catch_all_404(client: TestClient, frame_seed: FrameSeed) -> None:
    resp = _get(client, f"/api/pages/daily/ftmb/x?owner={OWNER}", frame_seed.root_session())

    assert resp.status_code == 404
    assert resp.json() == NOT_FOUND


def test_a_view_error_is_hapis_500_and_one_compat_error_line(
    client: TestClient,
    frame_seed: FrameSeed,
    couch: tuple[FakeBucket, FakeCluster],
    caplog: pytest.LogCaptureFixture,
) -> None:
    bucket, cluster = couch
    seed_fit2thrive(bucket, cluster)
    bucket.fail = SURVEY_VIEW

    with caplog.at_level("ERROR", logger="openwellness_api.compat"):
        resp = _get(client, _daily(), frame_seed.root_session())

    assert resp.status_code == 500
    assert resp.json() == INTERNAL
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [
        "compat_error route=/api/pages/daily/ftmb step=surveyResult/byOwnerAndSurveyDateAndCreatedAt "
        "error=RuntimeError record=-"
    ]
    assert "view engine down" not in caplog.text


def test_a_goal_whose_document_is_gone_is_hapis_500(
    client: TestClient,
    frame_seed: FrameSeed,
    couch: tuple[FakeBucket, FakeCluster],
    caplog: pytest.LogCaptureFixture,
) -> None:
    bucket, cluster = couch
    seed_fit2thrive(bucket, cluster)
    # couchbase-admin.js getDoc: Sync Gateway answers 404, Wreck rejects.
    del cluster.docs["goal-2"]

    with caplog.at_level("ERROR", logger="openwellness_api.compat"):
        resp = _get(client, _daily(), frame_seed.root_session())

    assert resp.status_code == 500
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [
        "compat_error route=/api/pages/daily/ftmb step=N1QL_DOCS_BY_ID error=LookupError record=-"
    ]


def test_an_activity_value_that_is_not_an_object_is_hapis_500(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_fit2thrive(bucket, cluster)
    # physical-activity.js:110 assigns result.met on the row value (strict mode).
    bucket.add(PA_VIEW, [OWNER, FRI_1206_09, 1575650009], 12)

    resp = _get(client, _daily(), frame_seed.root_session())

    assert resp.status_code == 500
    assert resp.json() == INTERNAL
