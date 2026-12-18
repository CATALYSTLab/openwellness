"""D-26 overflow: the wells study page controller (11-23).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/wells/``
(``wellsPageController.js``, ``wellsPageData.js``, ``wellsPageView.js``) over
the base classes ``pageController.js``, ``pageData.js`` and ``pageView.js``.

Every page id answers frame's body, proven by one golden per page id
(``golden/wells_<pageId>.json``) plus variants where the JS branches on
empty data (``_empty``) or on the latest condition (``_screening``).
The page goldens are derived from the fixture below; ``golden/README.md``
derives each one with line citations.

The tracer golden (``wells_weekly.json``) is tied to its seeded window: the
seeded rows it shows lie inside the page's window, the out-of-window and
other-owner rows do not, and the same seed moved out of the window renders
a different body (see ``test_wells_weekly_golden_covers_the_seeded_window``
and ``test_wells_weekly_with_the_seed_moved_out_of_the_window_differs``).

The process zone is America/Chicago (CST, UTC-6, in December 2019); frame and
``ow_api`` read ``TZ`` from the same ``.env``.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from openwellness_api.compat.shared.errors import compat_logger
from tests.compat.conftest import FrameSeed, fixed_clock
from tests.compat.pages.conftest import WELLS_ID
from tests.compat.pages.fake_couch import FakeBucket, FakeCluster

GOLDEN = Path(__file__).parent / "golden"
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)
SECRET = "secret wells failure text"
ZONE = ZoneInfo("America/Chicago")

# The participants' Mongo ids; each one's couchId is the same hex (frame's
# coachapp sends couchId as ``owner``).
WELLS_PID = "5dd0c0ffee0000000000c001"
WELLS_OTHER_PID = "5dd0c0ffee0000000000c002"
WELLS_EMPTY_PID = "5dd0c0ffee0000000000c003"
WELLS_SCREENING_PID = "5dd0c0ffee0000000000c004"

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the study start (settings.startDate)
MON_1202 = 1575266400  # Mon 2019-12-02 00:00, the run-in start (settings.runInStartDate)
DAY = 86400
HOUR = 3600
MINUTE = 60
DAY_1202 = date(2019, 12, 2)

# The weekly page's rows run from the run-in start's iso week (wellsPageData.js
# 906) to the end of ``endDate``'s iso week (907): Mon 2019-12-02 00:00 to Sun
# 2019-12-15 23:59:59 (``unix()`` drops the milliseconds), split at Mon 12-09.
TWO_WEEKS = "startDate=2019-12-02&endDate=2019-12-15"
WEEK_1 = "startDate=2019-12-02&endDate=2019-12-08"
WINDOW_START = MON_1202
WINDOW_END = MON_1202 + 14 * DAY - 1
WEEK_BOUNDS = ((MON_1202, MON_1202 + 7 * DAY - 1), (MON_1202 + 7 * DAY, MON_1202 + 14 * DAY - 1))

CONDITION_VIEW = ("condition", "byOwnerAndWeekAndCreatedAt")
GOAL_VIEW = ("goal", "byOwnerAndStartDateAndCreatedAt")
USER_FOOD_VIEW = ("userFood", "byOwnerAndDateEatenAndCreatedAt")
FITBIT_RECORD_VIEW = ("fitbitRecord", "byOwnerAndFitbitDateAndCreatedAt")
ACTIVITY_VIEW = ("physicalActivity", "allByOwnerAndDateOfActivityAndCreatedAt")
FITBIT_SLEEP_VIEW = ("fitbitSleepSession", "byOwnerAndDateSleepAndCreatedAt")

# FitbitSleep sessions (documents): (id, days after Mon 12-02 for dateOfSleep, fields).
# Success is min(round(timeInBed / 510 * 100), 100) for a main sleep: fs1 94,
# fs2 100 (106 capped), fs4 82, fs5 88; fs3 is a nap and does not count.
FITBIT_SLEEP: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("fs1", 1, {"isMainSleep": True, "startTime": "2019-12-02T22:30:00.000", "timeInBed": 480, "minutesAsleep": 440}),
    ("fs2", 3, {"isMainSleep": True, "startTime": "2019-12-04T23:00:00.000", "timeInBed": 540, "minutesAsleep": 500}),
    ("fs3", 3, {"isMainSleep": False, "startTime": "2019-12-05T14:00:00.000", "timeInBed": 60, "minutesAsleep": 45}),
    ("fs4", 8, {"isMainSleep": True, "startTime": "2019-12-09T23:30:00.000", "timeInBed": 420, "minutesAsleep": 390}),
    ("fs5", 12, {"isMainSleep": True, "startTime": "2019-12-14T00:15:00.000", "timeInBed": 450, "minutesAsleep": 400}),
)
# Outside the window: Mon 12-16, the day after its last.
FITBIT_SLEEP_PAST_END = (
    "fs6", 14, {"isMainSleep": True, "startTime": "2019-12-15T22:00:00.000", "timeInBed": 300, "minutesAsleep": 280}
)
# Another owner's session inside the window.
FITBIT_SLEEP_OTHER_OWNER = (
    "fs7", 2, {"isMainSleep": True, "startTime": "2019-12-03T21:00:00.000", "timeInBed": 200, "minutesAsleep": 180}
)

# UserFoods: (name, eatenAt, fields). Apple is at week 1's last second (the
# inclusive end key).
FOODS: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("Oatmeal", MON_1202 + DAY + 8 * HOUR + 30 * MINUTE, {"calories": 300.7, "fat": 10}),
    ("Salad", MON_1202 + 3 * DAY + 12 * HOUR + 15 * MINUTE, {"calories": 250, "fat": 10.6}),
    ("Apple", MON_1202 + 7 * DAY - 1, {"calories": 95, "fat": 0.3}),
    ("Pasta", MON_1202 + 9 * DAY + 19 * HOUR, {"calories": 1000, "fat": 40}),
    ("Banana", MON_1202 + 11 * DAY + 10 * HOUR, {"calories": 105, "fat": 0.4}),
)
# Outside the window: eaten at the window's end + 1 (Mon 12-16 00:00).
FOOD_PAST_END = ("Cake", MON_1202 + 14 * DAY, {"calories": 500, "fat": 25})
# Another owner's food inside the window.
FOOD_OTHER_OWNER = ("Soup", MON_1202 + 2 * DAY + 12 * HOUR, {"calories": 200, "fat": 8})

# FitbitRecords: (id, days after Mon 12-02, fields).
FITBIT: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("fr1", 1, {"steps": 5000, "fairlyActiveMinutes": 20, "veryActiveMinutes": 10}),
    ("fr2", 3, {"steps": 7000, "fairlyActiveMinutes": 30, "veryActiveMinutes": 20}),
    ("fr3", 8, {"steps": 6000, "fairlyActiveMinutes": 25, "veryActiveMinutes": 15}),
)
# Outside the window: Mon 12-16, the day after its last.
FITBIT_PAST_END = ("fr4", 14, {"steps": 9999, "fairlyActiveMinutes": 50, "veryActiveMinutes": 50})

# PhysicalActivities: (id, date, met, fields). MET 3 or more counts as MVPA.
ACTIVITIES: tuple[tuple[str, int, Any, dict[str, Any]], ...] = (
    ("act1", MON_1202 + 2 * DAY + 7 * HOUR, 4, {"mvpa": 30, "steps": 1000, "paName": "Walking"}),
    ("act2", MON_1202 + 5 * DAY + 10 * HOUR, 2, {"mvpa": 15, "steps": 2000, "paName": "Yoga"}),
    ("act3", MON_1202 + 8 * DAY + 18 * HOUR, 3.5, {"mvpa": 45, "steps": 3000, "paName": "Running"}),
)
# Outside the window: the window's end + 1.
ACTIVITY_PAST_END = ("act4", MON_1202 + 14 * DAY, 5, {"mvpa": 99, "steps": 9999, "paName": "Rowing"})

# Weekly goals (kind 0, Goal.fetchGoalByType from 0 to the window's end):
# (id, startDate = createdAt, fields). The latest is g2.
WEEKLY_GOALS: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("g1", MON_1125 + 9 * HOUR, {"activity": "150", "weight": 190, "calories": 2000, "fat": 70}),
    ("g2", MON_1202 + 9 * HOUR, {"activity": "180", "weight": 185, "calories": 1800, "fat": 60}),
)
# Sleep goals (kind 1, from 0 to the window's end on the UTC day): (id,
# startDate = createdAt, sleepTime, wakeTime), all UTC instants. sg1 is
# before the daily window's UTC iso week (Mon 12-02 00:00Z), sg2 inside it.
SLEEP_GOALS: tuple[tuple[str, int, int, int], ...] = (
    ("sg1", 1574812800, 1574892000, 1574920800),  # Wed 11-27 00:00Z; 22:00Z to 06:00Z
    ("sg2", 1575417600, 1575498600, 1575527400),  # Wed 12-04 00:00Z; 22:30Z to 06:30Z
)
# Weight (manual) on Tue 12-03 07:15 CST and FitbitWeight (Aria, kg) on Thu 12-05.
WEIGHT = ("w1", MON_1202 + DAY + 7 * HOUR + 15 * MINUTE, 200.5)
FITBIT_WEIGHT = ("fw1", "2019-12-05", "13:30:00", 90, MON_1202 + 3 * DAY + 7 * HOUR + 31 * MINUTE)
# SurveyResults (VAS): (id, surveyDate, createdAt, full, hungry, strong).
SURVEYS: tuple[tuple[str, str, int, int, int, int], ...] = (
    ("sv1", "2019-12-03", MON_1202 + DAY + 20 * HOUR, 3, 2, 4),
    ("sv2", "2019-12-06", MON_1202 + 4 * DAY + 21 * HOUR + 30 * MINUTE, 5, 1, 2),
)

WELLS_NAPS_PID = "5dd0c0ffee0000000000c005"
WELLS_NO_PARTICIPANT_PID = "5dd0c0ffee0000000000c006"
# The participants page (now's iso week, Mon 2026-11-30 to Sun 2026-12-06).
WELLS_ROSTER_PID = "5dd0c0ffee0000000000c007"  # W200: settings from Mon 2026-11-09, week 4
WELLS_ROSTER_NEW_PID = "5dd0c0ffee0000000000c008"  # W201: settings from this Monday, week 1
WELLS_OTHER_STUDY_PID = "5dd0c0ffee0000000000c009"  # X900, uOfK (T-11-71)
OTHER_STUDY_ID = "5e18d28056983e03dfa15307"  # uOfKId in tests/compat/pages/conftest.py
ROSTER_START = int(datetime(2026, 11, 9, tzinfo=ZONE).timestamp())
ROSTER_NEW_START = int(datetime(2026, 11, 30, tzinfo=ZONE).timestamp())
# W200's conditions: (week, appGroup). The page's window is weeks 4 to 5
# (UserSettings.calculateWeekNumber of Mon 11-30 00:00 and Sun 12-06
# 23:59:59.999); week 5's appGroup 2 is the latest. Weeks 3 and 6 lie just
# outside it and must not count.
ROSTER_CONDITIONS: tuple[tuple[int, int], ...] = ((4, 1), (5, 2))
ROSTER_CONDITIONS_OUTSIDE: tuple[tuple[int, int], ...] = ((3, 3), (6, 0))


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


def ymd(days: int) -> str:
    """The ``YYYY-MM-DD`` ``days`` after Mon 2019-12-02."""
    return (DAY_1202 + timedelta(days=days)).isoformat()


def seed_study_participant(db: Any, pid: str, study_id: str = WELLS_ID, **fields: Any) -> None:
    """A participant whose couchId is its own id hex."""
    db["participants"].insert_one({"_id": ObjectId(pid), "couchId": pid, "studyId": ObjectId(study_id), **fields})


def seed_settings(cluster: FakeCluster, owner: str, start: int = MON_1125, run_in: Any = MON_1202) -> None:
    body: dict[str, Any] = {"type": "UserSettings", "owner": owner, "createdAt": start, "startDate": start}
    if run_in is not None:
        body["runInStartDate"] = run_in
    cluster.put(f"settings-{owner}", body)


def seed_condition(bucket: FakeBucket, owner: str, week: int, **values: Any) -> None:
    bucket.add(CONDITION_VIEW, [owner, week, MON_1125 + week], {"week": week, **values})


def seed_typed_goal(cluster: FakeCluster, owner: str, doc_id: str, kind: int, start: int, created: int, **values: Any) -> None:
    """A Goal read by ``Goal.fetchGoalByType`` (N1QL_GOALS_BY_TYPE: ``kind``, ``startDate``, ``createdAt`` ASC)."""
    cluster.put(doc_id, {"type": "Goal", "owner": owner, "kind": kind, "startDate": start, "createdAt": created, **values})


def seed_food(bucket: FakeBucket, owner: str, name: str, eaten_at: int, **values: Any) -> None:
    bucket.add(USER_FOOD_VIEW, [owner, eaten_at, eaten_at + 1], {"eatenAt": eaten_at, "name": name, **values})


def seed_fitbit_record(bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, day: str, **values: Any) -> None:
    bucket.add(FITBIT_RECORD_VIEW, [owner, day, 1], {"fitbitDate": day}, id=doc_id)
    cluster.put(doc_id, {"type": "FitbitRecord", "owner": owner, "fitbitDate": day, **values})


def seed_activity(
    bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, when: int, met: Any, **values: Any
) -> None:
    bucket.add(ACTIVITY_VIEW, [owner, when, when + 1], {"date": when, **values}, id=doc_id)
    cluster.put(doc_id, {"type": "PhysicalActivity", "owner": owner, "date": when, "met": met, **values})


def seed_fitbit_sleep(
    bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, day: str, order: int, **values: Any
) -> None:
    bucket.add(FITBIT_SLEEP_VIEW, [owner, day, order], {}, id=doc_id)
    cluster.put(doc_id, {"type": "FitbitSleep", "owner": owner, "dateOfSleep": day, **values})


def seed_weight(cluster: FakeCluster, owner: str, doc_id: str, created: int, weight: Any) -> None:
    """A Weight read by N1QL_WEIGHTS (``createdAt`` in the unix window)."""
    cluster.put(
        doc_id,
        {"type": "Weight", "owner": owner, "createdAt": created, "createdAtTzOffset": -21600, "weight": weight},
    )


def seed_fitbit_weight(cluster: FakeCluster, owner: str, doc_id: str, day: str, time: str, kg: Any, created: int) -> None:
    """A FitbitWeight read by N1QL_FITBIT_WEIGHTS (``fitbitDate`` in the window's dates)."""
    cluster.put(
        doc_id,
        {"type": "FitbitWeight", "owner": owner, "fitbitDate": day, "time": time, "weight": kg, "createdAt": created},
    )


def seed_survey(cluster: FakeCluster, owner: str, doc_id: str, day: str, created: int, **values: Any) -> None:
    """A SurveyResult read by N1QL_SURVEY_RESULTS (no ``kind``)."""
    cluster.put(doc_id, {"type": "SurveyResult", "owner": owner, "surveyDate": day, "createdAt": created, **values})


def seed_coach_and_user(db: Any) -> tuple[ObjectId, ObjectId]:
    coach = ObjectId()
    db["admins"].insert_one({"_id": coach, "name": {"first": "Grace", "last": "Hopper"}})
    user = ObjectId()
    db["users"].insert_one(
        {
            "_id": user,
            "email": "w100@example.org",
            "username": "w100",
            "location": "Chicago",
            "timeCreated": datetime(2019, 11, 20, 15, 0, tzinfo=UTC),
        }
    )
    return coach, user


def seed_google(db: Any, pid: str) -> None:
    """An active Google Health record synced an hour before the fixed clock, every scope granted."""
    from openwellness_api.compat.coachapp.pages.model_mongo import GOOGLE_SCOPES

    db["fitbits"].insert_one(
        {
            "participantId": pid,
            "provider": "googleHealth",
            "supersededAt": None,
            "scope": " ".join(GOOGLE_SCOPES),
            "lastSyncAt": int(fixed_clock().timestamp()) - 3600,
        }
    )


def seed_wells(db: Any, bucket: FakeBucket, cluster: FakeCluster, pid: str = WELLS_PID, *, shift: int = 0) -> None:
    """The wells fixture: W100 over Mon 2019-12-02 to Sun 2019-12-15, golden/README.md.

    ``shift`` moves the sleep sessions, foods, Fitbit records and activities
    (the rows behind the weekly cells) by that many seconds (a whole number
    of days for the dates).
    """
    coach, user = seed_coach_and_user(db)
    seed_study_participant(
        db,
        pid,
        participantNumber="W100",
        tz="America/New_York",
        assignedCoachId=coach,
        userId=user,
        startWeight=210,
    )
    seed_google(db, pid)
    seed_settings(cluster, pid)
    # Weeks 2 and 3: the latest is Lifestyle + Sleep Ex. (appGroup 2).
    seed_condition(bucket, pid, 2, appGroup=1)
    seed_condition(bucket, pid, 3, appGroup=2)
    days = shift // DAY
    for order, (doc_id, day, fields) in enumerate((*FITBIT_SLEEP, FITBIT_SLEEP_PAST_END)):
        seed_fitbit_sleep(bucket, cluster, pid, f"{doc_id}-{pid}", ymd(day + days), order, **fields)
    doc_id, day, fields = FITBIT_SLEEP_OTHER_OWNER
    seed_fitbit_sleep(bucket, cluster, WELLS_OTHER_PID, f"{doc_id}-{WELLS_OTHER_PID}", ymd(day), 0, **fields)
    for name, eaten_at, fields in (*FOODS, FOOD_PAST_END):
        seed_food(bucket, pid, name, eaten_at + shift, **fields)
    name, eaten_at, fields = FOOD_OTHER_OWNER
    seed_food(bucket, WELLS_OTHER_PID, name, eaten_at, **fields)
    for doc_id, day, fields in (*FITBIT, FITBIT_PAST_END):
        seed_fitbit_record(bucket, cluster, pid, f"{doc_id}-{pid}", ymd(day + days), **fields)
    for doc_id, when, met, fields in (*ACTIVITIES, ACTIVITY_PAST_END):
        seed_activity(bucket, cluster, pid, f"{doc_id}-{pid}", when + shift, met, **fields)
    for doc_id, start, fields in WEEKLY_GOALS:
        seed_typed_goal(cluster, pid, f"{doc_id}-{pid}", 0, start, start, **fields)
    for doc_id, start, sleep, wake in SLEEP_GOALS:
        seed_typed_goal(cluster, pid, f"{doc_id}-{pid}", 1, start, start, sleepTime=sleep, wakeTime=wake)
    doc_id, created, weight = WEIGHT
    seed_weight(cluster, pid, f"{doc_id}-{pid}", created, weight)
    doc_id, day, time, kg, created = FITBIT_WEIGHT
    seed_fitbit_weight(cluster, pid, f"{doc_id}-{pid}", day, time, kg, created)
    for doc_id, day, created, full, hungry, strong in SURVEYS:
        seed_survey(cluster, pid, f"{doc_id}-{pid}", day, created, full=full, hungry=hungry, strong=strong)


def seed_wells_empty(db: Any, cluster: FakeCluster) -> None:
    """W101: settings only (no condition, goal, food, record, activity, sleep, weight or survey)."""
    seed_study_participant(db, WELLS_EMPTY_PID, participantNumber="W101")
    seed_settings(cluster, WELLS_EMPTY_PID)


def seed_wells_screening(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """W102: settings and a Screening condition (``appGroup`` 0) in week 2, no data."""
    seed_study_participant(db, WELLS_SCREENING_PID, participantNumber="W102")
    seed_settings(cluster, WELLS_SCREENING_PID)
    seed_condition(bucket, WELLS_SCREENING_PID, 2, appGroup=0)


def seed_wells_naps(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """W105: settings and one nap (no main sleep) on Tue 12-03."""
    seed_study_participant(db, WELLS_NAPS_PID, participantNumber="W105")
    seed_settings(cluster, WELLS_NAPS_PID)
    seed_fitbit_sleep(
        bucket, cluster, WELLS_NAPS_PID, f"nap-{WELLS_NAPS_PID}", ymd(1), 0,
        isMainSleep=False, startTime="2019-12-03T13:00:00.000", timeInBed=60, minutesAsleep=50,
    )


def seed_roster(db: Any, bucket: FakeBucket, cluster: FakeCluster, *, shift_weeks: int = 0) -> None:
    """The participants page: W200 and W201 in wells, golden/README.md.

    ``shift_weeks`` moves W200's conditions by that many weeks.
    """
    coach = ObjectId()
    db["admins"].insert_one({"_id": coach, "name": {"first": "Ada", "last": "Lovelace"}})
    seed_study_participant(db, WELLS_ROSTER_PID, participantNumber="W200", assignedCoachId=coach)
    seed_settings(cluster, WELLS_ROSTER_PID, ROSTER_START, ROSTER_START)
    for week, group in (*ROSTER_CONDITIONS, *ROSTER_CONDITIONS_OUTSIDE):
        seed_condition(bucket, WELLS_ROSTER_PID, week + shift_weeks, appGroup=group)
    seed_study_participant(db, WELLS_ROSTER_NEW_PID, participantNumber="W201")
    seed_settings(cluster, WELLS_ROSTER_NEW_PID, ROSTER_NEW_START, ROSTER_NEW_START)


def seed_other_study(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """X900: a uOfK participant with settings and a condition in the window (T-11-71)."""
    seed_study_participant(db, WELLS_OTHER_STUDY_PID, OTHER_STUDY_ID, participantNumber="X900")
    seed_settings(cluster, WELLS_OTHER_STUDY_PID, ROSTER_START, ROSTER_START)
    seed_condition(bucket, WELLS_OTHER_STUDY_PID, 4, appGroup=1)


# --------------------------------------------------------------------------- #
# Registry (D-26)
# --------------------------------------------------------------------------- #

PAGE_IDS = ["weekly", "dailySummary", "dailyActivity", "dailyNutrition", "dailySleep", "info", "participants"]


def test_controller_for_gives_wells_its_controller() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.wells import WellsPageController

    controller = registry.controller_for(WELLS_ID)

    assert registry.PORTED["wells"] is WellsPageController
    assert type(controller) is WellsPageController
    assert controller.study_id == WELLS_ID
    assert controller.namespace == "wells"
    assert controller.rel_href == "/rels/wells/rel"
    # wellsPageData.js 37-52: pageIDs in frame's order.
    assert list(controller.page_data_cls({}).page_ids) == PAGE_IDS
    assert list(controller.pages()["_links"]) == ["self", "curies", *(f"wells:{p}" for p in PAGE_IDS)]
    # pageController.js pages() 107-122 over wellsPageData's pageIDs, from frame's code.
    assert controller.pages() == golden("pages_links_wells.json")


def test_wells_fetch_weights_is_all_weights_not_the_base_reader(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    # wellsPageData.js 1214-1222 overrides pageData.js 879-887: every weight
    # of the window (Participant.fetchAllWeight), not the latest per day.
    from openwellness_api.compat.coachapp.pages import model_queries
    from openwellness_api.compat.coachapp.pages.studies.wells import WellsPageData

    _, cluster = couch
    for doc_id, created, weight in (("w-a", MON_1202 + 7 * HOUR, 200), ("w-b", MON_1202 + 19 * HOUR, 199.5)):
        cluster.put(
            doc_id,
            {"type": "Weight", "owner": WELLS_PID, "createdAt": created, "createdAtTzOffset": -21600, "weight": weight},
        )
    data = WellsPageData({"cbAdmin": deps, "owner": WELLS_PID, "startDate": "2019-12-02", "endDate": "2019-12-08"})

    got = data.fetch_weights()

    assert got is data.weights
    assert got == model_queries.all_weights(deps, WELLS_PID, MON_1202, MON_1202 + 7 * DAY - 1)
    assert [w["weight"] for w in got] == [200, 199.5]
    # The base reader keeps one weight for the day.
    assert len(model_queries.weights_by_day(deps, WELLS_PID, MON_1202, MON_1202 + 7 * DAY - 1)) == 1
    # No weight: [] (frame's `if (!this.weights) this.weights = []`).
    empty = WellsPageData({"cbAdmin": deps, "owner": WELLS_EMPTY_PID, "startDate": "2019-12-02", "endDate": "2019-12-08"})
    assert empty.fetch_weights() == []


# --------------------------------------------------------------------------- #
# weekly (the tracer)
# --------------------------------------------------------------------------- #


def test_wells_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_wells(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={WELLS_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("wells_weekly.json")


def _js_round(value: float) -> int:
    return math.floor(value + 0.5)


def _week_cells(start: int, end: int) -> dict[str, int]:
    """The weekly row's cells from the seed constants (wellsPageData.js 89-95, 284-297; pageData.js 183-223)."""
    first, last = datetime.fromtimestamp(start, ZONE).date(), datetime.fromtimestamp(end, ZONE).date()

    def in_days(days: int) -> bool:
        return first <= DAY_1202 + timedelta(days=days) <= last

    mains = [f for _, days, f in FITBIT_SLEEP if in_days(days) and f["isMainSleep"]]
    records = [f for _, days, f in FITBIT if in_days(days)]
    activities = [(met, f) for _, when, met, f in ACTIVITIES if start <= when <= end]
    foods = [f for _, eaten_at, f in FOODS if start <= eaten_at <= end]
    success = [min(_js_round(f["timeInBed"] / 510 * 100), 100) for f in mains]
    return {
        "success": int(sum(success) / len(mains)),
        "calories": int(sum(f["calories"] for f in foods)),
        "mvpa": sum(r["fairlyActiveMinutes"] + r["veryActiveMinutes"] for r in records)
        + sum(f["mvpa"] for met, f in activities if met >= 3),
        "steps": sum(r["steps"] for r in records),
    }


def test_wells_weekly_golden_covers_the_seeded_window() -> None:
    # The review note on the pages PR: the populated golden must be shown to
    # come from rows inside the seeded window.
    #
    # 1. Every row behind the golden's cells lies inside the page's window,
    #    and the rows that must not count lie outside it (one past the end,
    #    or another owner's).
    for _, eaten_at, _ in FOODS:
        assert WINDOW_START <= eaten_at <= WINDOW_END
    for _, when, _, _ in ACTIVITIES:
        assert WINDOW_START <= when <= WINDOW_END
    for _, days, _ in (*FITBIT, *FITBIT_SLEEP):
        assert 0 <= days <= 13
    assert FOOD_PAST_END[1] == WINDOW_END + 1
    assert ACTIVITY_PAST_END[1] == WINDOW_END + 1
    assert FITBIT_PAST_END[1] == 14
    assert FITBIT_SLEEP_PAST_END[1] == 14
    assert WINDOW_START <= FOOD_OTHER_OWNER[1] <= WINDOW_END
    assert 0 <= FITBIT_SLEEP_OTHER_OWNER[1] <= 13
    # 2. Each iso-week row holds seeded rows, and the golden's cells are
    #    their totals: non-zero values that only those rows can produce.
    rows = golden("wells_weekly.json")[1]["content"][1:]
    assert len(rows) == len(WEEK_BOUNDS)
    for row, (start, end) in zip(rows, WEEK_BOUNDS, strict=True):
        cells = _week_cells(start, end)
        assert all(value > 0 for value in cells.values()), cells
        _week, _range, success, calories, mvpa, steps = row["content"]
        assert (success, calories, mvpa, steps) == (cells["success"], cells["calories"], cells["mvpa"], cells["steps"])
    # 3. Every seeded row counts somewhere: the two weeks together hold all
    #    of them (Apple at the first week's last second included).
    assert sum(_week_cells(*bounds)["steps"] for bounds in WEEK_BOUNDS) == sum(f["steps"] for _, _, f in FITBIT)
    assert sum(
        1 for _, eaten_at, _ in FOODS for start, end in WEEK_BOUNDS if start <= eaten_at <= end
    ) == len(FOODS)


def test_wells_weekly_with_the_seed_moved_out_of_the_window_differs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # The same seed two weeks later: no sleep session, food, Fitbit record or
    # activity is in the window, so every total is 0 and the body is not the
    # golden.
    bucket, cluster = couch
    seed_wells(frame_db, bucket, cluster, shift=14 * DAY)

    resp = get_page(client, frame_seed, "weekly", f"owner={WELLS_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body != golden("wells_weekly.json")
    rows = body[1]["content"][1:]
    assert len(rows) == 2
    for row in rows:
        _week, _range, success, calories, mvpa, steps = row["content"]
        assert (success, calories, mvpa, steps) == ("No Sessions", 0, 0, 0)


# --------------------------------------------------------------------------- #
# Getters (frame's code, generate_goldens.js section 11)
# --------------------------------------------------------------------------- #

# wellsPageData fetched field -> the port's attribute.
_FIELDS = {
    "foods": "foods",
    "weights": "weights",
    "conditions": "conditions",
    "fitbitSleepSessions": "fitbit_sleep_sessions",
    "goals": "goals",
    "surveyResults": "survey_results",
}
_GETTERS = {
    "calories": "calories",
    "fat": "fat",
    "totalcalories": "totalcalories",
    "totalfat": "totalfat",
    "weight": "weight",
    "goalWeight": "goal_weight",
    "numSessions": "num_sessions",
    "inbedtimeforday": "inbedtimeforday",
    "successforday": "successforday",
    "asleepforday": "asleepforday",
}
_STATS = {
    "successStat": "success_stat",
    "efficiencyStat": "efficiency_stat",
    "timeinbedStat": "timeinbed_stat",
    "timeasleepStat": "timeasleep_stat",
    "wasoStat": "waso_stat",
}
# generate_goldens.js section 11's wellsCases, as Python values.
_GETTER_CASES: dict[str, dict[str, Any]] = {
    "empty": {"foods": [], "weights": [], "conditions": [], "fitbitSleepSessions": [], "goals": [], "surveyResults": {}},
    "full": {
        "foods": [{"calories": 300.7, "fat": 10}, {"calories": 250, "fat": 10.6}, {"calories": 95, "fat": 0.3}],
        "weights": [{"weight": 200.5}, {"weight": 198.414}],
        "conditions": [{"week": 2, "appGroup": 1}, {"week": 3, "appGroup": 2}],
        "fitbitSleepSessions": [
            {"isMainSleep": True, "timeInBed": 480, "minutesAsleep": 440},
            {"isMainSleep": True, "timeInBed": 540, "minutesAsleep": 500},
            {"isMainSleep": False, "timeInBed": 60, "minutesAsleep": 45},
        ],
        "goals": [{"weight": 185, "activity": "180"}],
        "surveyResults": {
            "2019-12-03": {"full": 3, "hungry": 2, "strong": 4},
            "2019-12-06": {"full": 5, "hungry": 1, "strong": 2},
        },
    },
    "napsOnly": {
        "foods": [{"calories": "12", "fat": "x"}],
        "weights": [{}],
        "conditions": [{"appGroup": 0}],
        "fitbitSleepSessions": [{"isMainSleep": False, "timeInBed": 60, "minutesAsleep": 45}],
        "goals": [{"weight": 0}],
        "surveyResults": {"a": {}},
    },
    "odd": {
        "foods": [{"calories": 1}],
        "weights": [{"weight": "190"}],
        "conditions": [{"appGroup": "1"}],
        "fitbitSleepSessions": [
            {"isMainSleep": True, "timeInBed": 600, "minutesAsleep": "500"},
            {"isMainSleep": 1, "timeInBed": None, "minutesAsleep": 0},
        ],
        "goals": {},
        "surveyResults": {},
    },
    "missingGroup": {
        "foods": [], "weights": [], "conditions": [{"week": 2}], "fitbitSleepSessions": [], "goals": None, "surveyResults": {}
    },
    "nullCondition": {
        "foods": [], "weights": [], "conditions": [None], "fitbitSleepSessions": [], "goals": [], "surveyResults": {}
    },
    "screening": {
        "foods": [], "weights": [], "conditions": [{"appGroup": 3}, {"appGroup": 7}], "fitbitSleepSessions": [],
        "goals": [], "surveyResults": {},
    },
}


def _attempt(call: Any) -> Any:
    try:
        return call()
    except TypeError:
        return {"error": "TypeError"}


def _show(value: Any) -> Any:
    from openwellness_api.compat.shared.joi import MISSING

    return "<undefined>" if value is MISSING else value


def test_wells_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.wells import WellsPageData

    cases = golden("wells_getters.json")
    assert set(_GETTER_CASES) == set(cases)
    for name, fetched in _GETTER_CASES.items():
        d = WellsPageData({})
        for field, value in fetched.items():
            setattr(d, _FIELDS[field], value)
        got: dict[str, Any] = {"appGroup": _attempt(d.app_group)}
        for key, attr in _GETTERS.items():
            got[key] = _show(_attempt(lambda attr=attr: getattr(d, attr)))
        for key, attr in _STATS.items():
            method = getattr(d, attr)
            got[key] = [_show(_attempt(lambda t=t, m=method: m(t))) for t in ("Avg", "Max", "Min", "x")]
        got["calculateWeekNumber"] = _attempt(d.calculate_week_number)
        got["goalFor"] = [_attempt(lambda m=m: d.fetch_goal_for(m)) for m in ("calories", "fat", "weight", "sleep")]
        got["surveyMetric"] = [_show(_attempt(lambda t=t: d.survey_metric(t))) for t in ("full", "hungry", "strong", "x")]
        if name == "empty":
            got["weightDate"] = d.weight_date("America/New_York")
            got["surveyDate"] = d.survey_date("America/New_York")
        got["convertToHoursandMins"] = [
            d.convert_to_hours_and_mins(x) for x in (480, 440, 0, 59, 61.5, -30, "125", math.nan, math.inf)
        ]
        assert js_json(got) == cases[name], name


# --------------------------------------------------------------------------- #
# The daily pages
# --------------------------------------------------------------------------- #

DAILY_PAGE_IDS = ["dailySummary", "dailyActivity", "dailyNutrition", "dailySleep"]


@pytest.mark.parametrize("page_id", DAILY_PAGE_IDS)
def test_wells_daily_pages_answer_frames_body(
    page_id: str, client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_wells(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={WELLS_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"wells_{page_id}.json")


@pytest.mark.parametrize("page_id", ["weekly", *DAILY_PAGE_IDS])
def test_wells_pages_with_no_data_answer_frames_empty_body(
    page_id: str, client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_wells_empty(frame_db, cluster)
    query = TWO_WEEKS if page_id == "weekly" else WEEK_1

    resp = get_page(client, frame_seed, page_id, f"owner={WELLS_EMPTY_PID}&{query}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"wells_{page_id}_empty.json")


def test_wells_weekly_for_a_screening_condition_shows_start_intervention(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # wellsPageView.js 211-213: appGroup 0 adds the Start Intervention button.
    bucket, cluster = couch
    seed_wells_screening(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={WELLS_SCREENING_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == golden("wells_weekly_screening.json")
    assert body[0]["content"][0]["title"] == "Start Intervention"


def test_wells_chart_rows_take_the_later_definitions(
    deps: Any, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # wellsPageData.js defines _fetchDailyActivityChartsData at 1031 and 1113
    # and _fetchDailyNutritionChartsDailyData at 1070 and 1120. A class body
    # keeps the later of two methods of one name. The two texts differ only by
    # a commented-out heart-record read, so each pair reads the same; the
    # port has the later ones (Fitbit records then activities; foods then
    # weights) and never reads heart records.
    from openwellness_api.compat.coachapp import summary
    from openwellness_api.compat.coachapp.pages.studies.wells import WellsPageData

    bucket, cluster = couch
    seed_wells(frame_db, bucket, cluster)
    row = WellsPageData({"cbAdmin": deps, "owner": WELLS_PID, "startDate": "2019-12-03", "endDate": "2019-12-03"})

    row._fetch_daily_activity_charts_data()
    assert [(design, view) for design, view, _ in bucket.calls] == [FITBIT_RECORD_VIEW, ACTIVITY_VIEW]
    assert [r["steps"] for r in row.fitbit_records] == [5000]
    assert not hasattr(row, "fitbit_heart_records")
    assert cluster.calls and all("FitbitHeartRecord" not in statement for statement, _ in cluster.calls)

    bucket.calls.clear()
    cluster.calls.clear()
    row._fetch_daily_nutrition_charts_daily_data()
    assert [(design, view) for design, view, _ in bucket.calls] == [USER_FOOD_VIEW]
    weights = [summary.N1QL_WEIGHTS, summary.N1QL_FITBIT_WEIGHTS]
    assert [statement for statement, _ in cluster.calls] == [t.replace("{keyspace}", "`spring`") for t in weights]
    assert [f["name"] for f in row.foods] == ["Oatmeal"]
    assert [w["weight"] for w in row.weights] == [200.5]
    assert "1113" in (WellsPageData._fetch_daily_activity_charts_data.__doc__ or "")
    assert "1120" in (WellsPageData._fetch_daily_nutrition_charts_daily_data.__doc__ or "")


def test_wells_goal_reads_include_the_goal_on_frames_end_bound(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # goal.js 56-77 compares startDate with >= start and <= end.
    # fetchAllWeeklyGoals (1160-1166): kind 0, 0 to Moment(endDate).endOf('day').unix().
    # fetchAllSleepGoals (1203-1208): kind 1, 0 to Moment(endDate).utc().endOf('day').unix().
    from openwellness_api.compat.coachapp.pages.studies.wells import WellsPageData

    _, cluster = couch
    weekly_end = MON_1202 + 7 * DAY - 1  # Sun 12-08 23:59:59 CST
    sleep_end = 1575935999  # Mon 12-09 23:59:59 UTC: 12-08 23:59:59.999 CST is 12-09 05:59Z
    seed_typed_goal(cluster, WELLS_PID, "wk-at-end", 0, weekly_end, 1)
    seed_typed_goal(cluster, WELLS_PID, "wk-past-end", 0, weekly_end + 1, 2)
    seed_typed_goal(cluster, WELLS_PID, "wk-at-start", 0, 0, 3)
    seed_typed_goal(cluster, WELLS_PID, "sl-at-end", 1, sleep_end, 4)
    seed_typed_goal(cluster, WELLS_PID, "sl-past-end", 1, sleep_end + 1, 5)
    data = WellsPageData({"cbAdmin": deps, "owner": WELLS_PID, "startDate": "2019-12-02", "endDate": "2019-12-08"})

    # ORDER BY createdAt ASC: wk-at-end was created first (1), wk-at-start last (3).
    assert [g["id"] for g in data.fetch_all_weekly_goals()] == ["wk-at-end", "wk-at-start"]
    assert data.goals is data.field("goals")
    assert [g["id"] for g in data.fetch_all_sleep_goals()] == ["sl-at-end"]
    assert data.sleep_goals is data.field("sleep_goals")


# --------------------------------------------------------------------------- #
# Reads and D-12
# --------------------------------------------------------------------------- #


def test_wells_holds_no_n1ql_constant_and_the_pages_statements_are_distinct() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    pages = "openwellness_api.compat.coachapp.pages"
    collected = [(module, name, text) for module, name, text in n1ql_explain.collect() if module.startswith(pages)]

    # The goal reads are slot1_b's N1QL_GOALS_BY_TYPE (11-14); the weights
    # are summary's N1QL_WEIGHTS and N1QL_FITBIT_WEIGHTS (all_weights, 11-20).
    for module in (f"{pages}.studies.wells", f"{pages}.studies.wells_view"):
        assert [name for mod, name, _ in collected if mod == module] == []
    assert "N1QL_GOALS_BY_TYPE" in {name for module, name, _ in collected if module == f"{pages}.studies.slot1_b"}
    texts = [text for _, _, text in collected]
    assert len(set(texts)) == len(texts)


def test_wells_answers_an_unknown_page_id_with_the_empty_content(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_wells(frame_db, bucket, cluster)
    view_calls, query_calls = len(bucket.calls), len(cluster.calls)

    resp = get_page(client, frame_seed, "dailyStress", f"owner={WELLS_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.json() == []
    assert (len(bucket.calls), len(cluster.calls)) == (view_calls, query_calls)


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        ("weekly", f"owner={WELLS_PID}&{TWO_WEEKS}"),
        ("dailySummary", f"owner={WELLS_PID}&{WEEK_1}"),
        ("dailyActivity", f"owner={WELLS_PID}&{WEEK_1}"),
        ("dailyNutrition", f"owner={WELLS_PID}&{WEEK_1}"),
        ("dailySleep", f"owner={WELLS_PID}&{WEEK_1}"),
    ],
)
def test_wells_a_failing_goal_read_is_d12s_400_with_one_line(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    from openwellness_api.compat.coachapp.pages.studies import slot1_b

    bucket, cluster = couch
    seed_wells(frame_db, bucket, cluster)
    original = cluster.query

    def failing(statement: str, options: Any = None) -> Any:
        if 'type="Goal"' in statement:
            raise RuntimeError(SECRET)
        return original(statement, options)

    cluster.query = failing  # type: ignore[method-assign]
    assert 'type="Goal"' in slot1_b.N1QL_GOALS_BY_TYPE

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={WELLS_ID}"
    ]
    assert SECRET not in resp.text
    for record in capture.records:
        assert SECRET not in record.getMessage()


@pytest.mark.parametrize(
    ("page_id", "query", "step", "error"),
    [
        # Object.prototype names validate, then this[f]() throws TypeError.
        ("constructor", f"owner={WELLS_PID}&{WEEK_1}", "page_data", "TypeError"),
        # _validateInputFor (1235-1257): no owner.
        ("weekly", f"studyId={WELLS_ID}&{WEEK_1}", "page_data", "PageInputError"),
        # fetchCoach reads participant.assignedCoachId of a missing participant.
        ("dailySummary", f"studyId={WELLS_ID}&owner={WELLS_NO_PARTICIPANT_PID}&{WEEK_1}", "page_data", "TypeError"),
        # minTime (556-588): reduce with no initial value over no main sleep.
        ("dailySleep", f"owner={WELLS_NAPS_PID}&{WEEK_1}", "page_view", "TypeError"),
    ],
)
def test_wells_page_errors_are_d12s_400(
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
    seed_wells(frame_db, bucket, cluster)
    seed_wells_naps(frame_db, bucket, cluster)
    seed_settings(cluster, WELLS_NO_PARTICIPANT_PID)

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step={step} error={error} record={WELLS_ID}"
    ]


READ_ONLY_PAGES: list[tuple[str, str]] = [
    ("weekly", f"owner={WELLS_PID}&{TWO_WEEKS}"),
    ("dailySummary", f"owner={WELLS_PID}&{WEEK_1}"),
    ("dailyActivity", f"owner={WELLS_PID}&{WEEK_1}"),
    ("dailyNutrition", f"owner={WELLS_PID}&{WEEK_1}"),
    ("dailySleep", f"owner={WELLS_PID}&{WEEK_1}"),
    ("info", f"owner={WELLS_PID}"),
    ("participants", f"studyId={WELLS_ID}"),
]


def test_wells_page_reads_only_read(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # R3 is a read batch: every statement a wells page issues is a SELECT,
    # and the Mongo collections are unchanged (the auth session aside).
    bucket, cluster = couch
    seed_wells(frame_db, bucket, cluster)
    seed_roster(frame_db, bucket, cluster)
    headers = {"Authorization": frame_seed.root_session()}
    before = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}

    for page_id, query in READ_ONLY_PAGES:
        resp = client.get(f"/api/pages/{page_id}?{query}", headers=headers)
        assert resp.status_code == 200, page_id

    assert cluster.calls
    assert all(statement.lstrip().upper().startswith("SELECT") for statement, _ in cluster.calls)
    after = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}
    assert {k: v for k, v in after.items() if k != "sessions"} == {k: v for k, v in before.items() if k != "sessions"}



# --------------------------------------------------------------------------- #
# info
# --------------------------------------------------------------------------- #


def test_wells_info_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_wells(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "info", f"owner={WELLS_PID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("wells_info.json")


def test_wells_info_with_no_user_or_coach_is_d12s_page_view_400(
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    # pageView.js 128-170 reads user.location and coach.name: W101 has neither.
    _, cluster = couch
    seed_wells_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, "info", f"owner={WELLS_EMPTY_PID}")

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_view error=TypeError record={WELLS_ID}"
    ]


# --------------------------------------------------------------------------- #
# participants
# --------------------------------------------------------------------------- #


def test_wells_participants_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_roster(frame_db, bucket, cluster)
    seed_other_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={WELLS_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("wells_participants.json")


def test_wells_participants_lists_only_the_requested_study(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # T-11-71: another study's participant (X900, uOfK) is never listed.
    bucket, cluster = couch
    seed_roster(frame_db, bucket, cluster)
    seed_other_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={WELLS_ID}")

    assert resp.status_code == 200, resp.text
    numbers = [row["content"][0] for row in resp.json()[0]["content"][1:]]
    assert numbers == ["W200", "W201"]
    assert WELLS_OTHER_STUDY_PID not in resp.text
    assert "X900" not in resp.text


def test_wells_participants_for_a_study_with_none_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_other_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={WELLS_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("wells_participants_empty.json")


def _settings_week(start: datetime, compare: datetime) -> int:
    """UserSettings.calculateWeekNumber (user-settings.js 64-78), independently of the port."""
    days = int((compare - start).total_seconds() // DAY)
    divided = math.floor(days / 7 + 0.5)
    if compare.isoweekday() == 7 and days % 7 == 0:
        return divided
    return divided + 1


def _roster_cells() -> dict[str, Any]:
    """W200's cells from the seed constants (wellsPageData.js 61-83, 199-206, 848-877)."""
    now = fixed_clock().astimezone(ZONE)
    monday = datetime.combine(now.date() - timedelta(days=now.isoweekday() - 1), datetime.min.time(), ZONE)
    sunday_end = monday + timedelta(days=7) - timedelta(milliseconds=1)
    start = datetime.fromtimestamp(ROSTER_START, ZONE)
    week = math.floor((monday - start) / timedelta(weeks=1)) + 1
    first, last = _settings_week(start, monday), _settings_week(start, sunday_end)
    inside = [(w, group) for w, group in ROSTER_CONDITIONS if first <= w <= last]
    latest_group = max(inside)[1] if inside else None
    labels = {0: "Screening", 1: "Lifestyle", 2: "Lifestyle + Sleep Ex.", 3: "Failed/Ineligible"}
    return {
        "monday": monday,
        "window": (first, last),
        "week": week,
        "condition": labels[latest_group] if latest_group is not None else "No Condition",
    }


def test_wells_participants_golden_covers_the_seeded_window() -> None:
    # 1. The rows behind W200's cells lie inside the page's window (now's iso
    #    week, weeks 4 to 5); the rows that must not count lie just outside it.
    cells = _roster_cells()
    assert cells["monday"] == datetime(2026, 11, 30, tzinfo=ZONE)
    assert cells["window"] == (4, 5)
    first, last = cells["window"]
    assert all(first <= week <= last for week, _ in ROSTER_CONDITIONS)
    assert [week for week, _ in ROSTER_CONDITIONS_OUTSIDE] == [first - 1, last + 1]
    # 2. The golden's cells are what those rows give: week 4 from the
    #    settings, the latest condition in the window (week 5, appGroup 2).
    assert (cells["week"], cells["condition"]) == (4, "Lifestyle + Sleep Ex.")
    row = golden("wells_participants.json")[0]["content"][1]["content"]
    assert row == ["W200", "Lovelace, Ada", cells["week"], cells["condition"]]


def test_wells_participants_with_the_seed_moved_out_of_the_window_differs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # W200's conditions three weeks later (7, 8 and 6, 9): none is in weeks 4 to 5.
    bucket, cluster = couch
    seed_roster(frame_db, bucket, cluster, shift_weeks=3)

    resp = get_page(client, frame_seed, "participants", f"studyId={WELLS_ID}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body != golden("wells_participants.json")
    row = body[0]["content"][1]["content"]
    assert row == ["W200", "Lovelace, Ada", 4, "No Condition"]


@pytest.mark.parametrize(("page_id", "query"), [("info", f"owner={WELLS_PID}"), ("participants", f"studyId={WELLS_ID}")])
def test_wells_a_failing_settings_read_is_d12s_400_with_one_line(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    from openwellness_api.compat.coachapp.pages import couch as couch_reads

    bucket, cluster = couch
    seed_wells(frame_db, bucket, cluster)
    seed_roster(frame_db, bucket, cluster)
    original = cluster.query

    def failing(statement: str, options: Any = None) -> Any:
        if 'type="UserSettings"' in statement:
            raise RuntimeError(SECRET)
        return original(statement, options)

    cluster.query = failing  # type: ignore[method-assign]
    assert 'type="UserSettings"' in couch_reads.N1QL_USER_SETTINGS

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={WELLS_ID}"
    ]
    assert SECRET not in resp.text


def test_wells_has_a_golden_for_each_page_id() -> None:
    from openwellness_api.compat.coachapp.pages.studies.wells import WellsPageData

    page_ids = list(WellsPageData({}).page_ids)
    named = {path.stem.removeprefix("wells_") for path in GOLDEN.glob("wells_*.json")}
    variants = {name for name in named if name.endswith(("_empty", "_screening"))} | {"getters"}
    assert sorted(named - variants) == sorted(page_ids)
    assert len(named - variants) == len(page_ids) == 7
