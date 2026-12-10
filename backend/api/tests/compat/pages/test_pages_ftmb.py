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


# --------------------------------------------------------------------------- #
# GET /api/pages/weeklyBreakdown/ftmb (pages.js 120-151, 196-224)
# --------------------------------------------------------------------------- #

WEEKLY = "/api/pages/weeklyBreakdown/ftmb"
WED_0108_NOON = 1578506400  # Wed 2020-01-08 12:00
WED_1127_NOON = 1574877600  # Wed 2019-11-27 12:00
SETTINGS_KEY = "settings-1"


def seed_settings(cluster: FakeCluster, start_date: Any = MON_1202) -> None:
    cluster.put(SETTINGS_KEY, {"type": "UserSettings", "owner": OWNER, "startDate": start_date, "createdAt": 1575000000})
    cluster.put("settings-old", {"type": "UserSettings", "owner": OWNER, "startDate": 1, "createdAt": 1})
    cluster.put("settings-other", {"type": "UserSettings", "owner": OTHER, "startDate": 2, "createdAt": 2})


def _weekly(start: int = WED_1204_NOON, end: int = TUE_1210_NOON) -> str:
    return f"{WEEKLY}?owner={OWNER}&start={start}&end={end}"


def test_weekly_ftmb_answers_the_golden_body(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_fit2thrive(bucket, cluster)
    seed_settings(cluster)

    resp = _get(client, _weekly(), frame_seed.root_session())

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.json() == _golden("ftmb_weekly.json")


def test_weekly_ftmb_for_a_week_with_no_data(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_fit2thrive(bucket, cluster)
    seed_settings(cluster)

    resp = _get(client, _weekly(WED_0108_NOON, WED_0108_NOON), frame_seed.root_session())

    assert resp.status_code == 200
    assert resp.json() == _golden("ftmb_weekly_empty.json")


def test_weekly_ftmb_reads_the_newest_user_settings_by_owner(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages import couch as couch_reads

    bucket, cluster = couch
    seed_settings(cluster)

    resp = _get(client, _weekly(), frame_seed.root_session())

    assert resp.status_code == 200
    settings = [
        (statement, params)
        for statement, params in cluster.calls
        if statement == couch_reads.N1QL_USER_SETTINGS.replace("{keyspace}", "`spring`")
    ]
    assert settings == [(settings[0][0], {"owner": OWNER})]
    # Week 1 and week 2 of the participant (startDate Mon 2019-12-02).
    assert [row[0] for row in resp.json()[1:]] == [1, 2]


def test_weekly_ftmb_without_user_settings_is_hapis_500(
    client: TestClient, frame_seed: FrameSeed, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("ERROR", logger="openwellness_api.compat"):
        resp = _get(client, _weekly(), frame_seed.root_session())

    assert resp.status_code == 500
    assert resp.json() == INTERNAL
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [
        "compat_error route=/api/pages/weeklyBreakdown/ftmb step=user_settings error=LookupError record=-"
    ]


def test_weekly_ftmb_with_the_start_week_after_the_end_week_is_hapis_500(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_settings(cluster)

    # Week 2 (12-09) to week 0 (the week before startDate): pages.js:132-134.
    resp = _get(client, _weekly(TUE_1210_NOON, WED_1127_NOON), frame_seed.root_session())

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


def test_weekly_ftmb_with_the_start_week_equal_to_the_end_week_is_the_header(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_settings(cluster)

    # Mon 12-09 is week 2; Sun 12-08's end is week 2 too: no week < 2 is left.
    resp = _get(client, _weekly(TUE_1210_NOON, WED_1204_NOON), frame_seed.root_session())

    assert resp.status_code == 200
    assert resp.json() == [_golden("ftmb_weekly.json")[0]]


@pytest.mark.parametrize(
    "query",
    [
        f"owner={OWNER}&start={WED_1204_NOON}",
        f"owner={OWNER}&end={WED_1204_NOON}",
        f"start={WED_1204_NOON}&end={WED_1204_NOON}",
        f"owner={OWNER}&start={WED_1204_NOON}&end=later",
        f"owner={OWNER}&start={WED_1204_NOON}&end={WED_1204_NOON}&studyId=x",
    ],
    ids=["no-end", "no-start", "no-owner", "end-not-a-number", "unknown-key"],
)
def test_weekly_ftmb_query_joi_refuses_is_production_frames_400(
    client: TestClient, frame_seed: FrameSeed, query: str
) -> None:
    resp = _get(client, f"{WEEKLY}?{query}", frame_seed.root_session())

    assert resp.status_code == 400
    assert resp.json() == BAD_REQUEST


def test_weekly_ftmb_guard(client: TestClient, frame_seed: FrameSeed) -> None:
    participant = frame_seed.seed_session(frame_seed.seed_participant_user())
    non_root = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    assert _get(client, _weekly(), None).json() == MISSING_AUTH
    assert _get(client, _weekly(), participant).json() == INSUFFICIENT_SCOPE
    assert _get(client, _weekly(), non_root).json() == NOT_ROOT


def test_weekly_ftmb_head_answers_like_get(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_settings(cluster)

    resp = client.head(_weekly(), headers={"Authorization": frame_seed.root_session()})

    assert resp.status_code == 200


def test_weekly_ftmb_deeper_path_is_the_catch_all_404(client: TestClient, frame_seed: FrameSeed) -> None:
    resp = _get(client, f"{WEEKLY}/x", frame_seed.root_session())

    assert resp.status_code == 404
    assert resp.json() == NOT_FOUND


# --------------------------------------------------------------------------- #
# Frame's own Moment-free FTMB code (golden/generate_goldens.js, section 4)
# --------------------------------------------------------------------------- #

UNDEFINED = "<undefined>"

# generate_goldens.js `datasets`, the same objects.
DATASETS: dict[str, dict[str, Any]] = {
    "empty": {"fitbitRecords": {}, "activities": {}, "surveyResults": {}, "goals": {}},
    "numbers": {
        "fitbitRecords": {
            "2019-12-02": {"steps": 4000, "mvpa": 20},
            "2019-12-06": {"steps": 1849, "mvpa": 15},
            "2019-12-07": {"steps": 2500, "mvpa": 30},
        },
        "activities": {"2019-12-06": {"steps": 800, "mvpa": 15}, "2019-12-08": {"steps": 700, "mvpa": 12}},
        "surveyResults": {
            "2019-12-02": {"symptomRating": 3, "calculatedSteps": 1849},
            "2019-12-04": {"symptomRating": 4, "calculatedSteps": 1700},
            "2019-12-07": {"symptomRating": 2, "calculatedSteps": 3210},
        },
        "goals": {"2019-12-02": {"steps": 1664}, "2019-12-04": {"steps": 0}},
    },
    "roundingAndGaps": {
        "fitbitRecords": {"a": {"steps": 1, "mvpa": 1}, "b": {"steps": 2}, "c": None},
        "activities": {"a": {"steps": 0.125, "mvpa": 2}},
        "surveyResults": {"a": {"symptomRating": 1}, "b": {"symptomRating": 2}, "c": {}},
        "goals": {"a": {"steps": 3}},
    },
    "strings": {
        "fitbitRecords": {"a": {"steps": "10", "mvpa": "5"}},
        "activities": {"a": {"steps": 2, "mvpa": 1}},
        "surveyResults": {"a": {"symptomRating": "4"}},
        "goals": {},
    },
}


def _shown(value: Any) -> Any:
    """generate_goldens.js `show`, then JSON.stringify's view."""
    from openwellness_api.compat.coachapp.pages.components import js_plain
    from openwellness_api.compat.shared.joi import MISSING
    from openwellness_api.compat.shared.js_json import js_dumps

    if value is MISSING:
        return UNDEFINED
    return json.loads(js_dumps(js_plain(value)))


def _datum(cls: Any, data: dict[str, Any], *args: Any) -> Any:
    from datetime import UTC, datetime

    moment = datetime(2019, 12, 2, tzinfo=UTC)
    datum = cls("owner", *args, moment, moment)
    datum.fitbit_records = json.loads(json.dumps(data["fitbitRecords"]))
    datum.activities = json.loads(json.dumps(data["activities"]))
    datum.survey_results = json.loads(json.dumps(data["surveyResults"]))
    datum.goals = json.loads(json.dumps(data["goals"]))
    return datum


def test_goal_type_on_matches_frames_switches() -> None:
    from openwellness_api.compat.coachapp.pages.ftmb import FtmbDaily

    cases = _golden("ftmb_goal_types.json")
    assert len(cases) == 6 * 10 * 8 + 1
    daily = _datum(FtmbDaily, DATASETS["empty"], -1)
    for met, rating, goal_type, expected in cases:
        if met == "<no survey>":
            daily.survey_results = {}
        else:
            survey: dict[str, Any] = {}
            for key, value in (("goalWasMet", met), ("symptomRating", rating), ("goalType", goal_type)):
                if value != UNDEFINED:
                    survey[key] = value
            daily.survey_results = {"2019-12-02": survey}
        got = _shown(daily.goal_type_on("2019-12-02"))
        assert got == expected, (met, rating, goal_type)


@pytest.mark.parametrize("name", list(DATASETS))
def test_ftmb_getters_match_frames(name: str) -> None:
    from openwellness_api.compat.coachapp.pages.ftmb import FtmbWeekly

    expected = _golden("ftmb_getters.json")[name]
    datum = _datum(FtmbWeekly, DATASETS[name], 3)

    assert _shown(datum.mvpa) == expected["mvpa"]
    assert _shown(datum.fitbit_steps) == expected["fitbitSteps"]
    assert _shown(datum.manual_steps) == expected["manualSteps"]
    assert _shown(datum.total_steps) == expected["totalSteps"]
    assert _shown(datum.average_daily_steps) == expected["averageDailySteps"]
    assert _shown(datum.average_symptom_rating) == expected["averageSymptomRating"]
    assert datum.num_surveys == expected["numSurveys"]
    for date, row in expected["perDate"].items():
        assert [
            datum.is_self_selected(date),
            _shown(datum.fitbit_steps_on(date)),
            _shown(datum.manual_steps_on(date)),
            _shown(datum.total_steps_on(date)),
            _shown(datum.steps_based_on(date)),
            _shown(datum.steps_goal_on(date)),
            _shown(datum.symptom_rating_on(date)),
        ] == row, date


def test_ftmb_headers_match_frames() -> None:
    from openwellness_api.compat.coachapp.pages.ftmb import FtmbDaily, FtmbParticipantList, FtmbWeekly

    headers = _golden("ftmb_participant_list.json")["headers"]

    assert FtmbDaily.generate_header() == headers["daily"]
    assert FtmbWeekly.generate_header() == headers["weekly"]
    assert FtmbParticipantList.generate_header() == headers["participantList"]


@pytest.mark.parametrize(
    ("name", "group"),
    [
        ("named", {"info": {"groupname": "Walkers"}}),
        ("unnamed", {"info": {"groupname": 7}}),
        ("noInfo", {}),
        ("none", None),
    ],
)
def test_ftmb_participant_list_row_matches_frames(name: str, group: Any) -> None:
    from openwellness_api.compat.coachapp.pages.ftmb import FtmbParticipantList

    datum = _datum(FtmbParticipantList, DATASETS["numbers"])
    datum.participant_group = group

    assert _shown(datum.generate_displayed()) == _golden("ftmb_participant_list.json")["rows"][name]


# --------------------------------------------------------------------------- #
# FTMBParticipantList's reads (ftmbDatum.js 237-240, participantGroup.js)
# --------------------------------------------------------------------------- #

PG_VIEW = ("participantGroup", "byStudyAndCreatedAt")
STUDY = "5f00000000000000000000aa"


def _deps(frame_db: Any, couch: tuple[FakeBucket, FakeCluster]) -> Any:
    from openwellness_api.compat.shared.deps import CompatDeps

    bucket, cluster = couch
    return CompatDeps(db=frame_db, bucket=bucket, clock=fixed_clock, cluster=cluster)


def _seed_group(frame_db: Any, couch: tuple[FakeBucket, FakeCluster], group_type: str = "ParticipantGroup") -> None:
    from bson import ObjectId

    bucket, cluster = couch
    frame_db["participants"].insert_one({"_id": ObjectId(OWNER), "studyId": ObjectId(STUDY)})
    bucket.add(PG_VIEW, [STUDY, 1], {"participantIds": [OTHER]}, id="group-a")
    bucket.add(PG_VIEW, [STUDY, 2], {"participantIds": [OWNER, OTHER]}, id="group-b")
    cluster.put("group-b", {"type": group_type, "studyId": STUDY, "info": {"groupname": "Walkers"}})


def test_participant_group_is_the_group_listing_the_owner(
    frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages.ftmb import participant_group_for

    _seed_group(frame_db, couch)
    bucket, _ = couch

    group = participant_group_for(_deps(frame_db, couch), OWNER)

    assert group is not None
    assert group["id"] == "group-b"
    assert group["info"] == {"groupname": "Walkers"}
    ((_, _, opts),) = [c for c in bucket.calls if (c[0], c[1]) == PG_VIEW]
    assert opts["startkey"] == [STUDY, 0]
    assert opts["endkey"] == [STUDY, 99999999999999]


@pytest.mark.parametrize("case", ["unknown-participant", "not-a-group", "no-group-lists-the-owner"])
def test_participant_group_is_null(frame_db: Any, couch: tuple[FakeBucket, FakeCluster], case: str) -> None:
    from bson import ObjectId

    from openwellness_api.compat.coachapp.pages.ftmb import participant_group_for

    if case == "not-a-group":
        _seed_group(frame_db, couch, group_type="Condition")
    elif case == "no-group-lists-the-owner":
        frame_db["participants"].insert_one({"_id": ObjectId(OWNER), "studyId": ObjectId(STUDY)})

    assert participant_group_for(_deps(frame_db, couch), OWNER) is None


def test_participant_list_fetch_reads_every_source(
    frame_db: Any, couch: tuple[FakeBucket, FakeCluster], monkeypatch: pytest.MonkeyPatch
) -> None:
    from openwellness_api.compat.coachapp.pages.ftmb import FtmbParticipantList
    from openwellness_api.compat.coachapp.pages.moment import from_unix

    monkeypatch.setenv("TZ", "America/Chicago")
    seed_fit2thrive(*couch)
    _seed_group(frame_db, couch)
    start, end = from_unix(MON_1202), from_unix(SUN_1208_END)
    assert start is not None and end is not None
    datum = FtmbParticipantList(OWNER, start, end)

    datum.fetch(_deps(frame_db, couch))

    assert datum.generate_displayed() == {
        "avgSymptom": "2.50",
        "numSurveys": 4,
        "steps": 9849,
        "mvpa": 92,
        "socialGroup": "Walkers",
    }
