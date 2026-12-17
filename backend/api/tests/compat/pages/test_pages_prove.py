"""D-26 overflow: the prove study page controller (11-21).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/prove/``
(``paPageController.js``, ``paPageData.js``, ``paPageView.js``) over the base
classes ``pageController.js``, ``pageData.js`` and ``pageView.js``, and the
model ``api/server/models/couchbase/prove/paSessionSurvey.js``.

Every page id answers frame's body, proven by one golden per page id
(``golden/prove_<pageId>.json``) plus an empty-data golden where the JS has
an empty branch. The page goldens are derived from the fixture below (every
row passes through Moment, which the golden generator stubs);
``golden/README.md`` derives each one with line citations.
``pages_links_prove.json`` comes from frame's own controller, run by
``golden/generate_goldens.js`` section 8.

The tracer golden (``prove_weekly.json``) is tied to its seeded window: the
seeded rows it shows lie inside the page's window, the out-of-window and
other-owner rows do not, and the same seed moved out of the window renders
a different body (see ``test_prove_weekly_golden_covers_the_seeded_window``
and ``test_prove_weekly_with_the_seed_moved_out_of_the_window_differs``).

D-26 fallback: every ``STUDY_KEYS`` name not in ``registry.PORTED`` gets the
base ``PageController`` (the keys are derived, not listed).

The process zone is America/Chicago (CST, UTC-6, in December 2019); frame and
``ow_api`` read ``TZ`` from the same ``.env``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from openwellness_api.compat.shared.errors import compat_logger
from tests.compat.conftest import FrameSeed, fixed_clock
from tests.compat.pages.conftest import STUDY_KEYS_ENV
from tests.compat.pages.fake_couch import FakeBucket, FakeCluster

GOLDEN = Path(__file__).parent / "golden"
PROVE_ID = STUDY_KEYS_ENV["proveId"]
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)
SECRET = "secret prove failure text"

# The participants' Mongo ids; each one's couchId is the same hex (frame's
# coachapp sends couchId as ``owner``).
PROVE_PID = "5dd0c0ffee0000000000a001"
PROVE_OTHER_PID = "5dd0c0ffee0000000000a002"
PROVE_EMPTY_PID = "5dd0c0ffee0000000000a003"

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the intervention start
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
DAY = 86400
HOUR = 3600
MINUTE = 60

# The weekly page's window: Mon 2019-12-02 00:00 to Sun 2019-12-15
# 23:59:59 (``endDate`` is ``Moment('2019-12-15').endOf('day')``; ``unix()``
# drops the milliseconds). Its two iso-week rows split at Mon 12-09 00:00.
TWO_WEEKS = "startDate=2019-12-02&endDate=2019-12-15"
WEEK_1 = "startDate=2019-12-02&endDate=2019-12-08"
WINDOW_START = MON_1202
WINDOW_END = MON_1202 + 14 * DAY - 1
WEEK_BOUNDS = ((MON_1202, MON_1202 + 7 * DAY - 1), (MON_1202 + 7 * DAY, MON_1202 + 14 * DAY - 1))

SESSION_VIEW = ("surveyResult", "byOwnerAndConfirmedEndAndMinutesAndCreatedAt")
ACTIGRAPH_VIEW = ("actigraphMinutes", "byOwnerAndStartAndEndTimeStamp")
CONDITION_VIEW = ("condition", "byOwnerAndWeekAndCreatedAt")
GOAL_VIEW = ("goal", "byOwnerAndStartDateAndCreatedAt")
DAILY_STATE_VIEW = ("dailyState", "byOwnerAndDateAndCreatedAt")
USER_FOOD_VIEW = ("userFood", "byOwnerAndDateEatenAndCreatedAt")

# PASessionSurveys: (id, createdAt, confirmedEndSessionTimestamp, fields).
# s2 ends exactly at week 1's last second (the inclusive end key); s4 holds
# frame's odd values (negative minutes count 0; a string high intensity is
# 0 through the ``highIntensityMins`` getter; a negative low intensity is
# skipped; no steps count 0).
SURVEYS: tuple[tuple[str, int, int, dict[str, Any]], ...] = (
    (
        "s1",
        MON_1202 + DAY + 7 * HOUR,  # Tue 12-03 07:00
        MON_1202 + DAY + 7 * HOUR + 40 * MINUTE,
        {"minutesWalkingSession": 40, "highIntensityMinutes": 12, "lowIntensityMinutes": 25, "steps": 3200},
    ),
    (
        "s2",
        MON_1202 + 7 * DAY - 40 * MINUTE,  # Sun 12-08 23:20
        MON_1202 + 7 * DAY - 1,  # Sun 12-08 23:59:59
        {"minutesWalkingSession": 30, "highIntensityMinutes": 5, "lowIntensityMinutes": 20, "steps": 2500},
    ),
    (
        "s3",
        MON_1202 + 9 * DAY + 18 * HOUR,  # Wed 12-11 18:00
        MON_1202 + 9 * DAY + 18 * HOUR + 45 * MINUTE,
        {"minutesWalkingSession": 45, "highIntensityMinutes": 15, "lowIntensityMinutes": 28, "steps": 4100},
    ),
    (
        "s4",
        MON_1202 + 11 * DAY + 7 * HOUR,  # Fri 12-13 07:00
        MON_1202 + 11 * DAY + 7 * HOUR + 30 * MINUTE,
        {"minutesWalkingSession": -5, "highIntensityMinutes": "7", "lowIntensityMinutes": -1},
    ),
)
# Outside the window: confirmed at the window's end + 1 (Mon 12-16 00:00).
SURVEY_PAST_END = (
    "s5",
    MON_1202 + 14 * DAY - 30 * MINUTE,
    MON_1202 + 14 * DAY,
    {"minutesWalkingSession": 99, "highIntensityMinutes": 99, "lowIntensityMinutes": 99, "steps": 9999},
)
# Another owner's survey inside the window.
SURVEY_OTHER_OWNER = (
    "s6",
    MON_1202 + 2 * DAY + 8 * HOUR,
    MON_1202 + 2 * DAY + 9 * HOUR,
    {"minutesWalkingSession": 60, "highIntensityMinutes": 30, "lowIntensityMinutes": 30, "steps": 7000},
)

# ActigraphRecords: (id, start timestamp, fields).
ACTIGRAPH: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("a1", MON_1202 + DAY + 7 * HOUR + 5 * MINUTE, {"steps": 120, "intensity": 2, "timestampSubjectTZ": "2019-12-03T07:05:00"}),
    ("a2", MON_1202 + DAY + 7 * HOUR + 6 * MINUTE, {"steps": 95, "intensity": 1, "timestampSubjectTZ": "2019-12-03T07:06:00"}),
    ("a3", MON_1202 + 9 * DAY + 18 * HOUR + 10 * MINUTE, {"steps": 150, "intensity": 3, "timestampSubjectTZ": "2019-12-11T18:10:00"}),
)
ACTIGRAPH_PAST_END = ("a4", MON_1202 + 14 * DAY, {"steps": 999, "intensity": 4, "timestampSubjectTZ": "2019-12-16T00:00:00"})


@pytest.fixture(autouse=True)
def chicago(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "America/Chicago")


@pytest.fixture
def couch() -> tuple[FakeBucket, FakeCluster]:
    return FakeBucket(), FakeCluster()


@pytest.fixture
def deps(frame_db: Any, couch: tuple[FakeBucket, FakeCluster]) -> Any:
    from openwellness_api.compat.shared.deps import CompatDeps

    bucket, cluster = couch
    return CompatDeps(db=frame_db, bucket=bucket, clock=fixed_clock, cluster=cluster)


@pytest.fixture
def client(frame_db: Any, couch: tuple[FakeBucket, FakeCluster]) -> Iterator[TestClient]:
    from openwellness_api.compat.shared.deps import CompatDeps
    from openwellness_api.main import create_app

    app = create_app()
    bucket, cluster = couch
    app.state.compat_deps = CompatDeps(db=frame_db, bucket=bucket, clock=fixed_clock, cluster=cluster)
    yield TestClient(app, raise_server_exceptions=False)


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def lines(self) -> list[str]:
        return [record.getMessage() for record in self.records]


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


def golden(name: str) -> Any:
    return json.loads((GOLDEN / name).read_text())


def get_page(client: TestClient, frame_seed: FrameSeed, page_id: str, query: str) -> Any:
    return client.get(f"/api/pages/{page_id}?{query}", headers={"Authorization": frame_seed.root_session()})


def js_json(value: Any) -> Any:
    """What ``JSON.stringify`` writes for a page value (undefined dropped, NaN null)."""
    from openwellness_api.compat.coachapp.pages.components import js_plain
    from openwellness_api.compat.shared.js_json import JsJSONResponse

    return json.loads(bytes(JsJSONResponse(js_plain(value)).body))


# --------------------------------------------------------------------------- #
# Seeds
# --------------------------------------------------------------------------- #


def seed_study_participant(db: Any, pid: str, **fields: Any) -> None:
    """A prove participant whose couchId is its own id hex."""
    db["participants"].insert_one({"_id": ObjectId(pid), "couchId": pid, "studyId": ObjectId(PROVE_ID), **fields})


def seed_settings(cluster: FakeCluster, owner: str, start: int = MON_1125) -> None:
    cluster.put(
        f"settings-{owner}",
        {"type": "UserSettings", "owner": owner, "createdAt": start, "startDate": start},
    )


def seed_condition(bucket: FakeBucket, owner: str, week: int, **values: Any) -> None:
    bucket.add(CONDITION_VIEW, [owner, week, MON_1125 + week], {"week": week, **values})


def seed_goal(bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, start: int, **values: Any) -> None:
    bucket.add(GOAL_VIEW, [owner, start, start + 1], {"id": doc_id})
    cluster.put(doc_id, {"type": "Goal", "owner": owner, "startDate": start, **values})


def seed_daily_state(bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, date: str, **flags: Any) -> None:
    bucket.add(DAILY_STATE_VIEW, [owner, date, 1], {}, id=doc_id)
    cluster.put(doc_id, {"type": "DailyState", "owner": owner, "date": date, **flags})


def seed_session_survey(
    bucket: FakeBucket,
    cluster: FakeCluster,
    owner: str,
    doc_id: str,
    created: int,
    confirmed_end: int,
    **fields: Any,
) -> None:
    """A PASessionSurvey: the view row keyed ``[owner, confirmedEnd, minutes, createdAt]``, value ``{id}``."""
    minutes = fields.get("minutesWalkingSession", 0)
    bucket.add(SESSION_VIEW, [owner, confirmed_end, minutes, created], {"id": doc_id}, id=f"row-{doc_id}")
    cluster.put(
        doc_id,
        {
            "type": "SurveyResult",
            "owner": owner,
            "studyId": PROVE_ID,
            "createdAt": created,
            "confirmedEndSessionTimestamp": confirmed_end,
            **fields,
        },
    )


def seed_actigraph(bucket: FakeBucket, owner: str, doc_id: str, start: int, **fields: Any) -> None:
    bucket.add(ACTIGRAPH_VIEW, [owner, start], dict(fields), id=doc_id)


def seed_food(bucket: FakeBucket, owner: str, eaten_at: int, **values: Any) -> None:
    bucket.add(USER_FOOD_VIEW, [owner, eaten_at, eaten_at + 1], {"eatenAt": eaten_at, **values})


def seed_weight(cluster: FakeCluster, owner: str, doc_id: str, created: int, weight: Any) -> None:
    """A manual Weight; ``createdAtTzOffset`` CST, so its ``ymd`` is the CST date."""
    cluster.put(
        doc_id,
        {"type": "Weight", "owner": owner, "createdAt": created, "createdAtTzOffset": -21600, "weight": weight},
    )


def seed_fitbit_weight(cluster: FakeCluster, owner: str, doc_id: str, day: str, time: str, created: int, kg: Any) -> None:
    """A FitbitWeight (Aria) on ``day``: ``weight`` in kg, read as ``kg * 2.2046``."""
    cluster.put(
        doc_id,
        {
            "type": "FitbitWeight",
            "owner": owner,
            "fitbitDate": day,
            "date": day,
            "time": time,
            "createdAt": created,
            "weight": kg,
        },
    )


def seed_prove(
    db: Any, bucket: FakeBucket, cluster: FakeCluster, pid: str = PROVE_PID, *, shift: int = 0
) -> None:
    """The prove fixture: P100 over Mon 2019-12-02 to Sun 2019-12-15, golden/README.md.

    ``shift`` moves the session surveys and the Actigraph records (the rows
    behind the weekly totals) by that many seconds.
    """
    seed_study_participant(db, pid, participantNumber="P100", startWeight=210)
    seed_settings(cluster, pid)
    seed_condition(bucket, pid, 2, appGroup=1, weightDelta=-1.5, wave=1)
    seed_condition(bucket, pid, 3, appGroup=1, weightDelta=-2.25, wave=1)
    seed_condition(bucket, pid, 4, appGroup=2, weightDelta=0.5, wave=1)
    # Mon 12-02 09:00 and Tue 12-10 09:00.
    seed_goal(
        bucket, cluster, pid, f"goal-1-{pid}", MON_1202 + 9 * HOUR,
        activity="150", highIntensity="100", lowIntensity="40", calories=1600, fat=55, protein=80, weight=195,
    )
    seed_goal(
        bucket, cluster, pid, f"goal-2-{pid}", MON_1202 + 8 * DAY + 9 * HOUR,
        activity="180", highIntensity="110", lowIntensity="45", calories=1500, fat=50, protein=85, weight=192,
    )
    # Thu 12-05 calls for nothing; Thu 12-12 for inadequate minutes; Mon
    # 12-16 (past the window) for nothing.
    seed_daily_state(bucket, cluster, pid, f"ds-1-{pid}", "2019-12-05", inadequateMinutes=False, noSessions=False)
    seed_daily_state(bucket, cluster, pid, f"ds-2-{pid}", "2019-12-12", inadequateMinutes=True, noSessions=False)
    seed_daily_state(bucket, cluster, pid, f"ds-3-{pid}", "2019-12-16", inadequateMinutes=False)
    for doc_id, created, confirmed_end, fields in (*SURVEYS, SURVEY_PAST_END):
        seed_session_survey(bucket, cluster, pid, f"{doc_id}-{pid}", created + shift, confirmed_end + shift, **fields)
    doc_id, created, confirmed_end, fields = SURVEY_OTHER_OWNER
    seed_session_survey(bucket, cluster, PROVE_OTHER_PID, doc_id, created, confirmed_end, **fields)
    for doc_id, start, fields in (*ACTIGRAPH, ACTIGRAPH_PAST_END):
        seed_actigraph(bucket, pid, f"{doc_id}-{pid}", start + shift, **fields)
    # Tue 12-03 12:30, Thu 12-05 08:15, Wed 12-11 19:00 (past the daily window).
    seed_food(bucket, pid, MON_1202 + DAY + 45000, name="Oatmeal", calories=300.7, fat=10, protein=12.5)
    seed_food(bucket, pid, MON_1202 + 3 * DAY + 29700, name="Salad", calories=250, fat=10.6, protein=8)
    seed_food(bucket, pid, MON_1202 + 9 * DAY + 68400, name="Pasta", calories=1000, fat=40, protein=30)
    # A manual weight Tue 12-03 07:00 and an Aria weight Thu 12-05 07:30.
    seed_weight(cluster, pid, f"weight-1-{pid}", MON_1202 + DAY + 7 * HOUR, 205.5)
    seed_fitbit_weight(cluster, pid, f"fw-1-{pid}", "2019-12-05", "07:30:00", MON_1202 + 3 * DAY + 27000, 92.5)


def seed_prove_empty(db: Any, cluster: FakeCluster) -> None:
    """P101: settings only (no condition, goal, daily state, survey, record, food or weight)."""
    seed_study_participant(db, PROVE_EMPTY_PID, participantNumber="P101")
    seed_settings(cluster, PROVE_EMPTY_PID)


# --------------------------------------------------------------------------- #
# Registry (D-26)
# --------------------------------------------------------------------------- #

# The D-26 overflow keys later plans port (11-24); cpap is accept-base.
# 11-22 ported uOfK and fitForTreatment, 11-23 wells, 11-24 smarter; each
# plan drops its own keys here.
LATER_OVERFLOW = {"optin"}


def test_every_study_key_not_ported_gets_the_base_controller() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.controller import PageController

    unported = [name for name, _key in registry.STUDY_KEYS if name not in registry.PORTED]
    keys = dict(registry.STUDY_KEYS)
    assert len(unported) == len(registry.STUDY_KEYS) - len(registry.PORTED)
    for name in unported:
        study_id = STUDY_KEYS_ENV[keys[name]]
        controller = registry.controller_for(study_id)
        assert type(controller) is PageController, name
        assert controller.namespace == "default"
        assert controller.study_id == study_id


def test_prove_and_the_slot_keys_are_ported_and_nothing_else_is_assumed() -> None:
    # The six slot keys, prove, the 11-22 keys, wells and smarter; the later
    # overflow plans may add only their own keys, and cpap stays on the base (D-26).
    from openwellness_api.compat.coachapp.pages import registry

    assert set(registry.PORTED) - LATER_OVERFLOW == {
        "evo",
        "stellar",
        "fitToThriveMind",
        "myActivity",
        "optToMove",
        "fitForSurgery",
        "prove",
        "uOfK",
        "fitForTreatment",
        "wells",
        "smarter",
    }
    assert set(registry.PORTED) <= {name for name, _ in registry.STUDY_KEYS}
    unported = {name for name, _ in registry.STUDY_KEYS if name not in registry.PORTED}
    assert "cpap" in unported
    assert unported <= LATER_OVERFLOW | {"cpap"}


def test_controller_for_gives_prove_its_controller_and_frames_links() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.prove import ProvePageController

    controller = registry.controller_for(PROVE_ID)

    assert type(controller) is ProvePageController
    assert controller.study_id == PROVE_ID
    assert controller.namespace == "pa"
    assert controller.rel_href == "/rels/prove/rel"
    # paPageData.js 17-25: pageIDs in frame's order.
    assert list(controller.page_data_cls({}).page_ids) == ["weekly", "dailySummary", "dailyNutrition", "dailyActivity"]
    # pageController.js pages() 107-122 over paPageData's pageIDs, from frame's code.
    assert controller.pages() == golden("pages_links_prove.json")


# --------------------------------------------------------------------------- #
# weekly (the tracer)
# --------------------------------------------------------------------------- #


def test_prove_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_prove(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={PROVE_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("prove_weekly.json")


def _js_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _week_totals(start: int, end: int) -> dict[str, int]:
    """The weekly row's survey and Actigraph totals from the seed constants (paPageData.js 118-231)."""
    surveys = [fields for _, _, confirmed, fields in SURVEYS if start <= confirmed <= end]
    records = [fields for _, ts, fields in ACTIGRAPH if start <= ts <= end]
    return {
        "logged": sum(max(fields["minutesWalkingSession"], 0) for fields in surveys),
        "low": sum(f["lowIntensityMinutes"] for f in surveys if _js_number(f["lowIntensityMinutes"]) and f["lowIntensityMinutes"] >= 0),
        "high": sum(f["highIntensityMinutes"] for f in surveys if _js_number(f["highIntensityMinutes"]) and f["highIntensityMinutes"] >= 0),
        "steps": sum(fields["steps"] for fields in records),
    }


def test_prove_weekly_golden_covers_the_seeded_window() -> None:
    # The review note on the pages PR: the populated golden must be shown to
    # come from rows inside the seeded window.
    #
    # 1. Every row behind the golden's totals lies inside the page's window,
    #    and the rows that must not count lie outside it (past the end, or
    #    another owner's).
    for _, _, confirmed, _ in SURVEYS:
        assert WINDOW_START <= confirmed <= WINDOW_END
    for _, ts, _ in ACTIGRAPH:
        assert WINDOW_START <= ts <= WINDOW_END
    assert SURVEY_PAST_END[2] == WINDOW_END + 1
    assert ACTIGRAPH_PAST_END[1] == WINDOW_END + 1
    # 2. Each iso-week row holds seeded rows, and the golden's cells are
    #    their totals: non-zero values that only those rows can produce.
    rows = golden("prove_weekly.json")[1]["content"][1:]
    assert len(rows) == len(WEEK_BOUNDS)
    for row, (start, end) in zip(rows, WEEK_BOUNDS, strict=True):
        totals = _week_totals(start, end)
        assert all(value > 0 for value in totals.values()), totals
        _week, _range, logged, low, high, _goal, steps, _delta = row["content"]
        assert (logged, low, high, steps) == (totals["logged"], totals["low"], totals["high"], totals["steps"])
    # 3. Every seeded row counts somewhere: the two weeks together hold all
    #    of them (s2 at the first week's last second included).
    assert sum(_week_totals(*bounds)["logged"] for bounds in WEEK_BOUNDS) == sum(
        max(fields["minutesWalkingSession"], 0) for *_, fields in SURVEYS
    )


def test_prove_weekly_with_the_seed_moved_out_of_the_window_differs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # The same seed two weeks later: no session survey or Actigraph record
    # is in the window, so the totals are 0 and the body is not the golden.
    bucket, cluster = couch
    seed_prove(frame_db, bucket, cluster, shift=14 * DAY)

    resp = get_page(client, frame_seed, "weekly", f"owner={PROVE_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body != golden("prove_weekly.json")
    for row in body[1]["content"][1:]:
        _week, _range, logged, low, high, _goal, steps, _delta = row["content"]
        assert (logged, low, high, steps) == (0, 0, 0, 0)


# --------------------------------------------------------------------------- #
# Getters, goldens and the other page ids (Task 2)
# --------------------------------------------------------------------------- #

# paPageData getter -> the port's attribute, for prove_getters.json.
_GETTERS = {
    "calories": "calories",
    "fat": "fat",
    "protein": "protein",
    "condition": "condition",
    "group": "group",
    "goalHighIntensity": "goal_high_intensity",
    "goalLowIntensity": "goal_low_intensity",
    "goalMinutes": "goal_minutes",
    "highIntensityMinutes": "high_intensity_minutes",
    "lowIntensityMinutes": "low_intensity_minutes",
    "numSessions": "num_sessions",
    "shouldCall": "should_call",
    "totalConfirmedMinutes": "total_confirmed_minutes",
    "totalConfirmedSteps": "total_confirmed_steps",
    "totalMinutes": "total_minutes",
    "totalSteps": "total_steps",
    "wave": "wave",
    "weight": "weight",
    "weightType": "weight_type",
    "weightDelta": "weight_delta",
}

# generate_goldens.js section 8 (paCases), the same fetched objects.
_GETTER_CASES: dict[str, dict[str, Any]] = {
    "empty": {"conditions": [], "goals": {}, "foods": [], "surveys": [], "a_records": [], "daily_states": [], "weights": []},
    "full": {
        "conditions": [
            {"week": 2, "appGroup": 1, "wave": 1, "weightDelta": -1.5},
            {"week": 3, "appGroup": 2, "wave": 2, "weightDelta": -2.25},
        ],
        "goals": {
            "2019-12-02": {"activity": "150", "highIntensity": "100", "lowIntensity": "40", "calories": 1600},
            "2019-12-10": {"activity": "180", "highIntensity": "110.7", "lowIntensity": 45, "calories": 1500},
        },
        "foods": [{"calories": 300.7, "fat": 10, "protein": 12.5}, {"calories": 250, "fat": 10.6, "protein": 8}],
        "surveys": [
            {"minutesWalkingSession": 40, "highIntensityMins": 12, "lowIntensityMinutes": 25, "steps": 3200},
            {"minutesWalkingSession": -5, "highIntensityMins": 0, "lowIntensityMinutes": -1},
        ],
        "a_records": [{"steps": 120}, {"steps": 95}, {}],
        "daily_states": [{"inadequateMinutes": True}, {"noMinutes": False, "noSessions": 0}],
        "weights": [{"weight": 205.5, "type": "Weight"}, {"weight": 203.9, "type": "FitbitWeight"}],
    },
    "strings": {
        "conditions": [{"appGroup": 3, "wave": "4", "weightDelta": "1"}],
        "goals": {"a": {}},
        "foods": [{"calories": "12", "fat": "x", "protein": 1}],
        "surveys": [{"minutesWalkingSession": "5", "highIntensityMins": 3, "lowIntensityMinutes": "4", "steps": "7"}],
        "a_records": [{"steps": "9"}],
        "daily_states": [{"excessiveWeightLoss": 1}],
        "weights": [{}],
    },
    "unknown": {
        "conditions": [{"appGroup": 0}, {"appGroup": "1"}],
        "goals": [{"activity": "x", "highIntensity": None}],
        "foods": [],
        "surveys": [{"highIntensityMins": -2, "lowIntensityMinutes": None, "minutesWalkingSession": None}],
        "a_records": [],
        "daily_states": [None],
        "weights": [{"weight": 0, "type": "FitbitWeight"}],
    },
    "unfetched": {"conditions": [], "goals": {}, "foods": [], "a_records": [], "weights": []},
}


def _attempt(data: Any, name: str) -> Any:
    try:
        return getattr(data, name)
    except TypeError:
        return {"error": "TypeError"}


def test_prove_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.prove import ProvePageData

    cases = golden("prove_getters.json")
    assert set(_GETTER_CASES) == set(cases)
    for name, fetched in _GETTER_CASES.items():
        data = ProvePageData({})
        for field, value in fetched.items():
            setattr(data, field, value)
        got = {key: _attempt(data, attr) for key, attr in _GETTERS.items()}
        got["goalFor"] = data.fetch_goal_for("calories")
        assert js_json(got) == cases[name], name


def test_one_golden_per_page_id() -> None:
    from openwellness_api.compat.coachapp.pages import registry

    page_ids = list(registry.PORTED["prove"].page_data_cls({}).page_ids)
    page_goldens = {path.name for path in GOLDEN.glob("prove_*.json") if path.stem[len("prove_") :] in page_ids}
    without_empty = [
        path.name for path in GOLDEN.glob("prove_*.json") if not path.stem.endswith("_empty") and path.stem != "prove_getters"
    ]

    assert page_goldens == {f"prove_{page_id}.json" for page_id in page_ids}
    assert len(without_empty) == len(page_ids)


@pytest.mark.parametrize("page_id", ["dailySummary", "dailyNutrition", "dailyActivity"])
def test_prove_daily_pages_answer_frames_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    bucket, cluster = couch
    seed_prove(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={PROVE_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"prove_{page_id}.json")


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        ("weekly", TWO_WEEKS),
        ("dailySummary", WEEK_1),
        ("dailyNutrition", WEEK_1),
        ("dailyActivity", WEEK_1),
    ],
)
def test_prove_pages_with_no_data_answer_frames_empty_body(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    _, cluster = couch
    seed_prove_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={PROVE_EMPTY_PID}&{query}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"prove_{page_id}_empty.json")


def test_prove_answers_an_unknown_page_id_with_the_empty_content(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_prove(frame_db, bucket, cluster)
    view_calls, query_calls = len(bucket.calls), len(cluster.calls)

    resp = get_page(client, frame_seed, "participants", f"owner={PROVE_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.json() == []
    assert (len(bucket.calls), len(cluster.calls)) == (view_calls, query_calls)


# --------------------------------------------------------------------------- #
# PASessionSurvey.fetchByConfirmedEndAndMinutes
# --------------------------------------------------------------------------- #


def _session_calls(bucket: FakeBucket) -> list[dict[str, Any]]:
    return [opts for design, view, opts in bucket.calls if (design, view) == SESSION_VIEW]


def test_session_surveys_issue_frames_view(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    from couchbase.views import ViewScanConsistency

    from openwellness_api.compat.coachapp.pages.studies.prove import SESSION_SURVEY_VIEW, session_surveys_between

    bucket, _ = couch
    assert SESSION_SURVEY_VIEW == SESSION_VIEW

    session_surveys_between(deps, PROVE_PID, MON_1202, MON_1202 + 7 * DAY - 1)

    [opts] = _session_calls(bucket)
    assert opts == {
        "startkey": [PROVE_PID, MON_1202, 0, 0],
        "endkey": [PROVE_PID, MON_1202 + 7 * DAY - 1, 99999999999999, 99999999999999],
        "inclusive_end": True,
        "scan_consistency": ViewScanConsistency.REQUEST_PLUS,
        "reduce": False,
    }


def test_session_surveys_range_is_inclusive_and_keyed_by_owner(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    from openwellness_api.compat.coachapp.pages.studies.prove import session_surveys_between

    bucket, cluster = couch
    start, end = MON_1202, MON_1202 + 7 * DAY - 1
    seed_session_survey(bucket, cluster, PROVE_PID, "at-start", start - 600, start, minutesWalkingSession=10)
    seed_session_survey(bucket, cluster, PROVE_PID, "before", start - 900, start - 1, minutesWalkingSession=11)
    seed_session_survey(bucket, cluster, PROVE_PID, "at-end", end - 600, end, minutesWalkingSession=12)
    seed_session_survey(bucket, cluster, PROVE_PID, "past-end", end - 300, end + 1, minutesWalkingSession=13)
    seed_session_survey(bucket, cluster, PROVE_OTHER_PID, "other", start + 60, start + 600, minutesWalkingSession=14)

    got = session_surveys_between(deps, PROVE_PID, start, end)

    # View key order: [owner, confirmedEnd, minutes, createdAt].
    assert [survey["id"] for survey in got] == ["at-start", "at-end"]


def test_session_surveys_in_view_key_order(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    from openwellness_api.compat.coachapp.pages.studies.prove import session_surveys_between

    bucket, cluster = couch
    end = MON_1202 + HOUR
    # Same confirmedEnd: minutes, then createdAt, decide.
    seed_session_survey(bucket, cluster, PROVE_PID, "m20", MON_1202 + 60, end, minutesWalkingSession=20)
    seed_session_survey(bucket, cluster, PROVE_PID, "m10-late", MON_1202 + 120, end, minutesWalkingSession=10)
    seed_session_survey(bucket, cluster, PROVE_PID, "m10-early", MON_1202 + 30, end, minutesWalkingSession=10)
    seed_session_survey(bucket, cluster, PROVE_PID, "earlier", MON_1202, MON_1202 + 600, minutesWalkingSession=50)

    got = session_surveys_between(deps, PROVE_PID, MON_1202, MON_1202 + DAY)

    assert [survey["id"] for survey in got] == ["earlier", "m10-early", "m10-late", "m20"]


def test_session_surveys_with_no_rows_are_empty(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    from openwellness_api.compat.coachapp.pages.studies.prove import session_surveys_between

    _, cluster = couch

    assert session_surveys_between(deps, PROVE_PID, MON_1202, MON_1202 + DAY) == []
    # No document read is issued for no rows.
    assert cluster.calls == []


def test_session_survey_shape_and_getters(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    from openwellness_api.compat.coachapp.pages.page_data import js_prop
    from openwellness_api.compat.coachapp.pages.studies.prove import PASessionSurveyObject, session_surveys_between

    bucket, cluster = couch
    seed_session_survey(
        bucket, cluster, PROVE_PID, "s-a", MON_1202 + 60, MON_1202 + 600,
        minutesWalkingSession=10, highIntensityMinutes=4.5, lowIntensityMinutes="6",
    )
    seed_session_survey(bucket, cluster, PROVE_PID, "s-b", MON_1202 + 70, MON_1202 + 700, minutesWalkingSession=11)

    first, second = session_surveys_between(deps, PROVE_PID, MON_1202, MON_1202 + DAY)

    assert isinstance(first, PASessionSurveyObject)
    # new PASessionSurvey(owner, studyId, props): Base's fields, the
    # document's, id from the row's value, then SurveyResult's type.
    assert list(first)[:5] == ["owner", "studyId", "updatedBy", "createdAt", "updatedAt"]
    assert first["owner"] == PROVE_PID
    assert first["studyId"] == PROVE_ID
    assert first["createdAt"] == MON_1202 + 60
    assert first["id"] == "s-a"
    assert first["type"] == "SurveyResult"
    assert first["_sync"] == {"rev": "1-abc"}
    # paSessionSurvey.js 45-53: a number, else 0.
    assert (js_prop(first, "highIntensityMins"), js_prop(first, "lowIntensityMins")) == (4.5, 0)
    assert (js_prop(second, "highIntensityMins"), js_prop(second, "lowIntensityMins")) == (0, 0)


@pytest.mark.parametrize(
    "breaks",
    ["absent document", "failed document read", "null value", "getter-only property"],
)
def test_session_surveys_catch_nothing(breaks: str, deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    from openwellness_api.compat.coachapp.pages.couch import ReadFailed
    from openwellness_api.compat.coachapp.pages.studies.prove import session_surveys_between

    bucket, cluster = couch
    seed_session_survey(bucket, cluster, PROVE_PID, "s-ok", MON_1202 + 60, MON_1202 + 600, minutesWalkingSession=10)
    if breaks == "absent document":
        bucket.add(SESSION_VIEW, [PROVE_PID, MON_1202 + 700, 5, MON_1202], {"id": "s-gone"})
    elif breaks == "failed document read":
        cluster.fail = True
    elif breaks == "null value":
        bucket.add(SESSION_VIEW, [PROVE_PID, MON_1202 + 700, 5, MON_1202], None)
    else:
        seed_session_survey(
            bucket, cluster, PROVE_PID, "s-own", MON_1202 + 70, MON_1202 + 700, minutesWalkingSession=5, highIntensityMins=3
        )

    with pytest.raises(ReadFailed):
        session_surveys_between(deps, PROVE_PID, MON_1202, MON_1202 + DAY)


# --------------------------------------------------------------------------- #
# D-11 and D-12
# --------------------------------------------------------------------------- #


def test_prove_holds_no_n1ql_constant_and_the_pages_statements_are_distinct() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    pages = "openwellness_api.compat.coachapp.pages"
    collected = [(module, name, text) for module, name, text in n1ql_explain.collect() if module.startswith(pages)]

    # prove's one read is a view; it adds no statement.
    assert [name for module, name, _ in collected if module == f"{pages}.studies.prove"] == []
    texts = [text for _, _, text in collected]
    assert texts
    assert len(set(texts)) == len(texts)


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        ("weekly", TWO_WEEKS),
        ("dailySummary", WEEK_1),
        ("dailyNutrition", WEEK_1),
        ("dailyActivity", WEEK_1),
    ],
)
def test_prove_a_failing_session_survey_read_is_d12s_400_with_one_line(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    bucket, cluster = couch
    seed_prove(frame_db, bucket, cluster)
    original = bucket.view_query

    def failing(design: str, view: str, options: Any) -> Any:
        if (design, view) == SESSION_VIEW:
            raise RuntimeError(SECRET)
        return original(design, view, options)

    bucket.view_query = failing  # type: ignore[method-assign]

    resp = get_page(client, frame_seed, page_id, f"owner={PROVE_PID}&{query}")

    if page_id == "dailyNutrition":
        # _fetchDailyNutrition (361-382) reads no session survey.
        assert resp.status_code == 200
        assert capture.lines() == []
        return
    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={PROVE_ID}"
    ]
    assert SECRET not in resp.text
    for record in capture.records:
        assert SECRET not in record.getMessage()


@pytest.mark.parametrize(
    ("page_id", "query", "step", "error"),
    [
        # Object.prototype names validate, then this[f]() throws TypeError.
        ("constructor", f"owner={PROVE_PID}&{WEEK_1}", "page_data", "TypeError"),
        # _validateInputFor (306-317): no owner.
        ("weekly", f"studyId={PROVE_ID}&{WEEK_1}", "page_data", "PageInputError"),
        # An owner with no participant: the view reads participant.couchId.
        ("weekly", f"studyId={PROVE_ID}&owner={PROVE_OTHER_PID}&{TWO_WEEKS}", "page_view", "TypeError"),
    ],
)
def test_prove_page_errors_are_d12s_400(
    page_id: str,
    query: str,
    step: str,
    error: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    bucket, cluster = couch
    seed_prove(frame_db, bucket, cluster)
    seed_settings(cluster, PROVE_OTHER_PID)

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step={step} error={error} record={PROVE_ID}"
    ]


def test_prove_page_reads_only_read(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # R3 is a read batch: every statement a prove page issues is a SELECT,
    # and the Mongo collections are unchanged.
    bucket, cluster = couch
    seed_prove(frame_db, bucket, cluster)
    # Log in once, before the snapshot (the test's own session documents).
    headers = {"Authorization": frame_seed.root_session()}
    before = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}

    for page_id, query in (("weekly", TWO_WEEKS), ("dailySummary", WEEK_1), ("dailyNutrition", WEEK_1), ("dailyActivity", WEEK_1)):
        resp = client.get(f"/api/pages/{page_id}?owner={PROVE_PID}&{query}", headers=headers)
        assert resp.status_code == 200

    assert cluster.calls
    assert all(statement.lstrip().upper().startswith("SELECT") for statement, _ in cluster.calls)
    after = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}
    # The route's auth touches the frame session's lastActive (as frame's
    # does); every other collection is unchanged.
    assert {k: v for k, v in after.items() if k != "sessions"} == {k: v for k, v in before.items() if k != "sessions"}
