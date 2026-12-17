"""D-26 overflow: the smarter study page controller (11-24).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/smarter/``
(``smarterPageController.js``, ``smarterPageData.js``,
``smarterPageView.js``) over the base classes ``pageController.js``,
``pageData.js`` and ``pageView.js``. Frame's smarter files are stellar's
with named changes (``diff -w``: 122 changed lines in the PageData, 241 in
the PageView), so the port subclasses ``studies/slot1_b.py``'s stellar
classes and overrides only the changes.

Every page id answers frame's body, proven by one golden per page id
(``golden/smarter_<pageId>.json``) plus variants where the JS branches on
empty data (``_empty``), the latest condition (``_runin``) or the
participant's zone (``_tz``). ``golden/README.md`` derives each one with
line citations.

The tracer golden (``smarter_weekly.json``) is tied to its seeded window:
the seeded rows it shows lie inside the page's window, the out-of-window and
other-owner rows do not, and the same seed moved out of the window renders a
different body (see ``test_smarter_weekly_golden_covers_the_seeded_window``
and ``test_smarter_weekly_with_the_seed_moved_out_of_the_window_differs``).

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
from tests.compat.pages.conftest import STUDY_KEYS_ENV
from tests.compat.pages.fake_couch import FakeBucket, FakeCluster

GOLDEN = Path(__file__).parent / "golden"
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)
SECRET = "secret smarter failure text"
ZONE = ZoneInfo("America/Chicago")
SMARTER_ID = STUDY_KEYS_ENV["smarterId"]

# The participants' Mongo ids; each one's couchId is the same hex (frame's
# coachapp sends couchId as ``owner``).
SMARTER_PID = "5dd0c0ffee00000000001a01"
SMARTER_OTHER_PID = "5dd0c0ffee00000000001a02"

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the intervention start (settings.startDate)
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
DAY = 86400
HOUR = 3600
MINUTE = 60
DAY_1202 = date(2019, 12, 2)

# The weekly page's rows (smarterPageData.js 296-320) run from startDate's iso
# week to the end of endDate's: Mon 2019-12-02 00:00 to Sun 2019-12-15
# 23:59:59 (``unix()`` drops the milliseconds), split at Mon 12-09.
TWO_WEEKS = "startDate=2019-12-02&endDate=2019-12-15"
WEEK_1 = "startDate=2019-12-02&endDate=2019-12-08"
WINDOW_START = MON_1202
WINDOW_END = MON_1202 + 14 * DAY - 1
WEEK_BOUNDS = ((MON_1202, MON_1202 + 7 * DAY - 1), (MON_1202 + 7 * DAY, MON_1202 + 14 * DAY - 1))
# fetchWeeklyGoals (507-513) reads each row's goals over its UTC days:
# startDate.clone().utc().startOf('day') to endDate.clone().utc().endOf('day').
# Mon 00:00 CST is 06:00Z (so the UTC day starts six hours earlier); Sun
# 23:59:59.999 CST is Mon 05:59:59.999Z (so the UTC day ends 18 hours later).
GOAL_BOUNDS = ((1575244800, 1575935999), (1575849600, 1576540799))

CONDITION_VIEW = ("condition", "byOwnerAndWeekAndCreatedAt")
USER_FOOD_VIEW = ("userFood", "byOwnerAndDateEatenAndCreatedAt")
FITBIT_RECORD_VIEW = ("fitbitRecord", "byOwnerAndFitbitDateAndCreatedAt")
ACTIVITY_VIEW = ("physicalActivity", "allByOwnerAndDateOfActivityAndCreatedAt")

# FitbitRecords: (id, days after Mon 12-02, fields).
FITBIT: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("fr1", 1, {"steps": 4000, "fairlyActiveMinutes": 10, "veryActiveMinutes": 5}),
    ("fr2", 3, {"steps": 6500, "fairlyActiveMinutes": 20, "veryActiveMinutes": 0}),
    ("fr3", 8, {"steps": 5000, "fairlyActiveMinutes": 15, "veryActiveMinutes": 10}),
)
# Outside the window: Mon 12-16, the day after its last.
FITBIT_PAST_END = ("fr4", 14, {"steps": 9999, "fairlyActiveMinutes": 50, "veryActiveMinutes": 50})
# Another owner's record inside the window.
FITBIT_OTHER_OWNER = ("fr5", 2, {"steps": 7777, "fairlyActiveMinutes": 40, "veryActiveMinutes": 40})

# PhysicalActivities: (id, date, met, fields). MET 3 or more counts as MVPA
# (pageData.js 212-216), so Yoga (MET 2) is read and not counted.
ACTIVITIES: tuple[tuple[str, int, Any, dict[str, Any]], ...] = (
    ("act1", MON_1202 + 2 * DAY + 7 * HOUR, 4, {"mvpa": 30, "steps": 3000, "paName": "Walking"}),
    ("act2", MON_1202 + 5 * DAY + 10 * HOUR, 2, {"mvpa": 15, "paName": "Yoga"}),
    ("act3", MON_1202 + 8 * DAY + 18 * HOUR, 3.5, {"mvpa": 45, "paName": "Running"}),
)
# Outside the window: the window's end + 1 (Mon 12-16 00:00).
ACTIVITY_PAST_END = ("act4", MON_1202 + 14 * DAY, 5, {"mvpa": 99, "steps": 9999, "paName": "Rowing"})

# Manual weights: (id, createdAt, weight). The week's latest minus the
# participant's start weight (210) is the row's weight delta.
WEIGHTS: tuple[tuple[str, int, Any], ...] = (
    ("w1", MON_1202 + DAY + 7 * HOUR, 205.5),
    ("w2", MON_1202 + 4 * DAY + 7 * HOUR + 30 * MINUTE, 204),
    ("w3", MON_1202 + 10 * DAY + 7 * HOUR, 202.25),
)
# Outside the window: the window's end + 1.
WEIGHT_PAST_END = ("w4", MON_1202 + 14 * DAY, 150)

# Weekly goals (kind 0, Goal.fetchGoalByType): (id, startDate = createdAt,
# fields). g1 (Tue 12-03 09:00 CST) lies only in week 2's UTC days, g2 (Wed
# 12-11 09:00 CST) only in week 3's.
WEEKLY_GOALS: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("g1", MON_1202 + DAY + 9 * HOUR, {"activity": "150", "calories": 1800, "fat": 60, "protein": 90, "weight": 195}),
    ("g2", MON_1202 + 9 * DAY + 9 * HOUR, {"activity": "120", "calories": 1700, "fat": 55, "protein": 85, "weight": 194}),
)
# Outside the window: one second after week 3's last UTC day (Tue 12-17 00:00:00Z).
GOAL_PAST_END = ("g3", GOAL_BOUNDS[1][1] + 1, {"activity": "999"})
# Another owner's goal inside week 2.
GOAL_OTHER_OWNER = ("g4", MON_1202 + 2 * DAY, {"activity": "888"})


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


def seed_study_participant(db: Any, pid: str, study_id: str = SMARTER_ID, **fields: Any) -> None:
    """A participant whose couchId is its own id hex."""
    db["participants"].insert_one({"_id": ObjectId(pid), "couchId": pid, "studyId": ObjectId(study_id), **fields})


def seed_settings(cluster: FakeCluster, owner: str, start: int = MON_1125) -> None:
    cluster.put(f"settings-{owner}", {"type": "UserSettings", "owner": owner, "createdAt": start, "startDate": start})


def seed_condition(bucket: FakeBucket, owner: str, week: int, **values: Any) -> None:
    bucket.add(CONDITION_VIEW, [owner, week, MON_1125 + week], {"week": week, **values})


def seed_typed_goal(cluster: FakeCluster, owner: str, doc_id: str, kind: int, start: int, **values: Any) -> None:
    """A Goal read by ``Goal.fetchGoalByType`` (N1QL_GOALS_BY_TYPE): ``createdAt`` is its start."""
    cluster.put(doc_id, {"type": "Goal", "owner": owner, "kind": kind, "startDate": start, "createdAt": start, **values})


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


def seed_weight(cluster: FakeCluster, owner: str, doc_id: str, created: int, weight: Any) -> None:
    """A manual Weight read by N1QL_WEIGHTS; ``createdAtTzOffset`` CST, so its ``ymd`` is the CST date."""
    cluster.put(
        doc_id,
        {"type": "Weight", "owner": owner, "createdAt": created, "createdAtTzOffset": -21600, "weight": weight},
    )


def seed_coach_and_user(db: Any) -> tuple[ObjectId, ObjectId]:
    coach = ObjectId()
    db["admins"].insert_one({"_id": coach, "name": {"first": "Grace", "last": "Hopper"}})
    user = ObjectId()
    db["users"].insert_one(
        {
            "_id": user,
            "email": "m100@example.org",
            "username": "m100",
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


def seed_smarter(
    db: Any, bucket: FakeBucket, cluster: FakeCluster, pid: str = SMARTER_PID, *, shift: int = 0, **participant: Any
) -> None:
    """The smarter fixture: M100 over Mon 2019-12-02 to Sun 2019-12-15, golden/README.md.

    ``shift`` moves the Fitbit records, activities, weights and weekly goals
    (the rows behind the weekly cells) by that many seconds (a whole number
    of days for the dates).
    """
    coach, user = seed_coach_and_user(db)
    seed_study_participant(
        db, pid, participantNumber="M100", startWeight=210, assignedCoachId=coach, userId=user, **participant
    )
    seed_google(db, pid)
    seed_settings(cluster, pid)
    # Weeks 2 and 3: the latest (week 3) is DPP (appGroup 2) with meal replacements.
    seed_condition(bucket, pid, 2, appGroup=0, mealReplacements=0)
    seed_condition(bucket, pid, 3, appGroup=2, mealReplacements=1)
    days = shift // DAY
    for doc_id, day, fields in (*FITBIT, FITBIT_PAST_END):
        seed_fitbit_record(bucket, cluster, pid, f"{doc_id}-{pid}", ymd(day + days), **fields)
    doc_id, day, fields = FITBIT_OTHER_OWNER
    seed_fitbit_record(bucket, cluster, SMARTER_OTHER_PID, f"{doc_id}-{SMARTER_OTHER_PID}", ymd(day), **fields)
    for doc_id, when, met, fields in (*ACTIVITIES, ACTIVITY_PAST_END):
        seed_activity(bucket, cluster, pid, f"{doc_id}-{pid}", when + shift, met, **fields)
    for doc_id, created, weight in (*WEIGHTS, WEIGHT_PAST_END):
        seed_weight(cluster, pid, f"{doc_id}-{pid}", created + shift, weight)
    for doc_id, start, fields in (*WEEKLY_GOALS, GOAL_PAST_END):
        seed_typed_goal(cluster, pid, f"{doc_id}-{pid}", 0, start + shift, **fields)
    doc_id, start, fields = GOAL_OTHER_OWNER
    seed_typed_goal(cluster, SMARTER_OTHER_PID, f"{doc_id}-{SMARTER_OTHER_PID}", 0, start, **fields)
    # Foods (daily pages): Tue 12-03 12:30, Thu 12-05 08:15, Wed 12-11 19:00.
    seed_food(bucket, pid, "Oatmeal", MON_1202 + DAY + 12 * HOUR + 30 * MINUTE, calories=300.7, fat=10, protein=12.5, satFat=2)
    seed_food(bucket, pid, "Salad", MON_1202 + 3 * DAY + 8 * HOUR + 15 * MINUTE, calories=250, fat=10.6, protein=8)
    seed_food(bucket, pid, "Pasta", MON_1202 + 9 * DAY + 19 * HOUR, calories=1000, fat=40, protein=30, satFat=5)


# --------------------------------------------------------------------------- #
# Registry (D-26)
# --------------------------------------------------------------------------- #

PAGE_IDS = ["weekly", "dailySummary", "dailyActivity", "dailyNutrition", "info", "participants"]


def test_controller_for_gives_smarter_its_controller() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.smarter import SmarterPageController

    controller = registry.controller_for(SMARTER_ID)

    assert registry.PORTED["smarter"] is SmarterPageController
    assert type(controller) is SmarterPageController
    assert controller.study_id == SMARTER_ID
    assert controller.namespace == "smarter"
    assert controller.rel_href == "/rels/smarter/rel"
    # smarterPageData.js 38-51: pageIDs in frame's order (stellar's without dailySmoking).
    assert list(controller.page_data_cls({}).page_ids) == PAGE_IDS
    assert list(controller.pages()["_links"]) == ["self", "curies", *(f"smarter:{p}" for p in PAGE_IDS)]
    # pageController.js pages() 107-122 over smarterPageData's pageIDs, from frame's code.
    assert controller.pages() == golden("pages_links_smarter.json")


# --------------------------------------------------------------------------- #
# weekly (the tracer)
# --------------------------------------------------------------------------- #


def test_smarter_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_smarter(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={SMARTER_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("smarter_weekly.json")


def _week_cells(start: int, end: int, goal_start: int, goal_end: int) -> dict[str, Any]:
    """A weekly row's cells from the seed constants, without the port.

    smarterPageData.js 140-142 (weightDelta), 252-257 (percentGoalComplete);
    pageData.js 183-189 (fitbitSteps), 206-223 (MVPA), 241-247
    (goalMinutes), 354-359 (latestWeight).
    """
    first, last = datetime.fromtimestamp(start, ZONE).date(), datetime.fromtimestamp(end, ZONE).date()
    records = [f for _, days, f in FITBIT if first <= DAY_1202 + timedelta(days=days) <= last]
    activities = [(met, f) for _, when, met, f in ACTIVITIES if start <= when <= end]
    weights = [w for _, created, w in WEIGHTS if start <= created <= end]
    goals = [f for _, when, f in WEEKLY_GOALS if goal_start <= when <= goal_end]
    mvpa = sum(r["fairlyActiveMinutes"] + r["veryActiveMinutes"] for r in records) + sum(
        f["mvpa"] for met, f in activities if met >= 3
    )
    goal = int(goals[-1]["activity"])
    return {
        "delta": f"{weights[-1] - 210:.4f}",
        "mvpa": mvpa,
        "goal": goal,
        "percent": f"{math.floor(mvpa / goal * 100 + 0.5)} %",
        "steps": sum(r["steps"] for r in records),
    }


def test_smarter_weekly_golden_covers_the_seeded_window() -> None:
    # The review note on the pages PR: the populated golden must be shown to
    # come from rows inside the seeded window.
    #
    # 1. Every row behind the golden's cells lies inside the page's window,
    #    and the rows that must not count lie outside it (exactly one past the
    #    end, or another owner's).
    for _, when, _, _ in ACTIVITIES:
        assert WINDOW_START <= when <= WINDOW_END
    for _, created, _ in WEIGHTS:
        assert WINDOW_START <= created <= WINDOW_END
    for _, days, _ in FITBIT:
        assert 0 <= days <= 13
    for _, when, _ in WEEKLY_GOALS:
        assert GOAL_BOUNDS[0][0] <= when <= GOAL_BOUNDS[1][1]
    assert ACTIVITY_PAST_END[1] == WINDOW_END + 1
    assert WEIGHT_PAST_END[1] == WINDOW_END + 1
    assert FITBIT_PAST_END[1] == 14
    assert GOAL_PAST_END[1] == GOAL_BOUNDS[1][1] + 1
    assert 0 <= FITBIT_OTHER_OWNER[1] <= 13
    assert GOAL_BOUNDS[0][0] <= GOAL_OTHER_OWNER[1] <= GOAL_BOUNDS[0][1]
    # 2. Each iso-week row holds seeded rows, and the golden's cells are
    #    their values: non-zero numbers only those rows can produce.
    rows = golden("smarter_weekly.json")[1]["content"][1:]
    assert len(rows) == len(WEEK_BOUNDS)
    for row, (start, end), (goal_start, goal_end) in zip(rows, WEEK_BOUNDS, GOAL_BOUNDS, strict=True):
        cells = _week_cells(start, end, goal_start, goal_end)
        assert cells["mvpa"] > 0 and cells["goal"] > 0 and cells["steps"] > 0, cells
        assert cells["delta"] != "0.0000" and cells["percent"] != "0 %", cells
        _week, _range, delta, mvpa, goal, percent, steps = row["content"]
        assert (delta, mvpa, goal, percent, steps) == (
            cells["delta"],
            cells["mvpa"],
            cells["goal"],
            cells["percent"],
            cells["steps"],
        )
    # 3. Every seeded row counts somewhere: the two weeks together hold all of
    #    them, and each goal lies in exactly one row's UTC days.
    assert sum(_week_cells(*w, *g)["steps"] for w, g in zip(WEEK_BOUNDS, GOAL_BOUNDS, strict=True)) == sum(
        f["steps"] for _, _, f in FITBIT
    )
    for _, when, _ in WEEKLY_GOALS:
        assert sum(1 for start, end in GOAL_BOUNDS if start <= when <= end) == 1


def test_smarter_weekly_with_the_seed_moved_out_of_the_window_differs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # The same seed two weeks later: no Fitbit record, activity, weight or
    # weekly goal is in the window, so every total is 0, the goal is -1 and
    # the body is not the golden.
    bucket, cluster = couch
    seed_smarter(frame_db, bucket, cluster, shift=14 * DAY)

    resp = get_page(client, frame_seed, "weekly", f"owner={SMARTER_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body != golden("smarter_weekly.json")
    rows = body[1]["content"][1:]
    assert len(rows) == 2
    for row in rows:
        _week, _range, delta, mvpa, goal, percent, steps = row["content"]
        assert (delta, mvpa, goal, percent, steps) == ("NaN", 0, -1, "-", 0)


def test_smarter_weekly_goals_are_read_over_the_utc_days(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    # fetchWeeklyGoals (smarterPageData.js 507-513): kind 0 from the UTC start
    # of the first day to the UTC end of the last, inclusive (goal.js 56-77),
    # ORDER BY createdAt ASC.
    from openwellness_api.compat.coachapp.pages.studies.smarter import SmarterPageData

    _, cluster = couch
    start, end = GOAL_BOUNDS[0]
    seed_typed_goal(cluster, SMARTER_PID, "at-last-second", 0, end)  # Mon 12-09 23:59:59Z
    seed_typed_goal(cluster, SMARTER_PID, "next-day", 0, end + 1)  # Tue 12-10 00:00:00Z
    seed_typed_goal(cluster, SMARTER_PID, "at-first-second", 0, start)  # Mon 12-02 00:00:00Z
    seed_typed_goal(cluster, SMARTER_PID, "day-before", 0, start - 1)
    seed_typed_goal(cluster, SMARTER_PID, "daily-kind", 1, start + HOUR)
    data = SmarterPageData({"cbAdmin": deps, "owner": SMARTER_PID, "startDate": "2019-12-02", "endDate": "2019-12-08"})

    got = data.fetch_weekly_goals()

    assert got is data.goals
    assert [g["id"] for g in got] == ["at-first-second", "at-last-second"]


# --------------------------------------------------------------------------- #
# More seeds (Task 2)
# --------------------------------------------------------------------------- #

SMARTER_EMPTY_PID = "5dd0c0ffee00000000001a03"
SMARTER_RUNIN_PID = "5dd0c0ffee00000000001a04"
SMARTER_TZ_PID = "5dd0c0ffee00000000001a05"
SMARTER_NO_PARTICIPANT_PID = "5dd0c0ffee00000000001a06"
# The participants page (now's iso week, Mon 2026-11-30 to Sun 2026-12-06;
# the fixed clock is Fri 2026-12-04 06:00 CST).
SMARTER_ROSTER_PID = "5dd0c0ffee00000000001a07"  # M200: settings from Mon 2026-11-09, week 4
SMARTER_ROSTER_NEW_PID = "5dd0c0ffee00000000001a08"  # M201: settings from this Monday, week 1
SMARTER_OTHER_STUDY_PID = "5dd0c0ffee00000000001a09"  # X900, uOfK (T-11-73)
OTHER_STUDY_ID = STUDY_KEYS_ENV["uOfKId"]
ROSTER_START = int(datetime(2026, 11, 9, tzinfo=ZONE).timestamp())
ROSTER_NEW_START = int(datetime(2026, 11, 30, tzinfo=ZONE).timestamp())
ROSTER_WEEK_START = int(datetime(2026, 11, 30, tzinfo=ZONE).timestamp())  # Mon 00:00
ROSTER_WEEK_END = int(datetime(2026, 12, 7, tzinfo=ZONE).timestamp()) - 1  # Sun 23:59:59
# M200's Fitbit records (id, fitbitDate, steps, fairly, very) on the week's
# first and last day; the outside ones one day before and one day after.
ROSTER_FITBIT: tuple[tuple[str, str, int, int, int], ...] = (
    ("rf1", "2026-11-30", 3000, 10, 5),
    ("rf2", "2026-12-06", 2000, 5, 5),
)
ROSTER_FITBIT_OUTSIDE: tuple[tuple[str, str, int, int, int], ...] = (
    ("rf3", "2026-11-29", 9000, 40, 40),
    ("rf4", "2026-12-07", 9000, 40, 40),
)
# M200's activities (id, date, met, mvpa): Wed 07:00 and the week's last
# second; the outside ones one second before and after the week.
ROSTER_ACTIVITIES: tuple[tuple[str, int, Any, int], ...] = (
    ("ra1", ROSTER_WEEK_START + 2 * DAY + 7 * HOUR, 4, 20),
    ("ra2", ROSTER_WEEK_END, 3, 10),
)
ROSTER_ACTIVITIES_OUTSIDE: tuple[tuple[str, int, Any, int], ...] = (
    ("ra3", ROSTER_WEEK_START - 1, 5, 99),
    ("ra4", ROSTER_WEEK_END + 1, 5, 99),
)


def seed_smarter_empty(db: Any, cluster: FakeCluster) -> None:
    """M101: settings only (no coach, condition, goal, food, record, activity or weight)."""
    seed_study_participant(db, SMARTER_EMPTY_PID, participantNumber="M101")
    seed_settings(cluster, SMARTER_EMPTY_PID)


def seed_smarter_runin(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """M102: settings and a Run In condition (``appGroup`` 0, no meal replacements) in week 2."""
    seed_study_participant(db, SMARTER_RUNIN_PID, participantNumber="M102")
    seed_settings(cluster, SMARTER_RUNIN_PID)
    seed_condition(bucket, SMARTER_RUNIN_PID, 2, appGroup=0, mealReplacements=0)


def seed_roster(db: Any, bucket: FakeBucket, cluster: FakeCluster, *, shift_days: int = 0) -> None:
    """The participants page: M200 and M201 in smarter, golden/README.md.

    ``shift_days`` moves M200's Fitbit records and activities by that many days.
    """
    coach = ObjectId()
    db["admins"].insert_one({"_id": coach, "name": {"first": "Ada", "last": "Lovelace"}})
    seed_study_participant(db, SMARTER_ROSTER_PID, participantNumber="M200", assignedCoachId=coach)
    seed_settings(cluster, SMARTER_ROSTER_PID, ROSTER_START)
    for doc_id, day, steps, fairly, very in (*ROSTER_FITBIT, *ROSTER_FITBIT_OUTSIDE):
        moved = (date.fromisoformat(day) + timedelta(days=shift_days)).isoformat()
        seed_fitbit_record(
            bucket, cluster, SMARTER_ROSTER_PID, doc_id, moved, steps=steps, fairlyActiveMinutes=fairly, veryActiveMinutes=very
        )
    for doc_id, when, met, mvpa in (*ROSTER_ACTIVITIES, *ROSTER_ACTIVITIES_OUTSIDE):
        seed_activity(bucket, cluster, SMARTER_ROSTER_PID, doc_id, when + shift_days * DAY, met, mvpa=mvpa)
    seed_study_participant(db, SMARTER_ROSTER_NEW_PID, participantNumber="M201")
    seed_settings(cluster, SMARTER_ROSTER_NEW_PID, ROSTER_NEW_START)


def seed_other_study(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """X900: a uOfK participant with settings and a Fitbit record in the week (T-11-73)."""
    seed_study_participant(db, SMARTER_OTHER_STUDY_PID, OTHER_STUDY_ID, participantNumber="X900")
    seed_settings(cluster, SMARTER_OTHER_STUDY_PID, ROSTER_START)
    seed_fitbit_record(
        bucket, cluster, SMARTER_OTHER_STUDY_PID, "x-fr", "2026-12-01", steps=1234, fairlyActiveMinutes=1, veryActiveMinutes=1
    )


# --------------------------------------------------------------------------- #
# weekly variants
# --------------------------------------------------------------------------- #


def test_smarter_weekly_with_no_data_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_smarter_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={SMARTER_EMPTY_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("smarter_weekly_empty.json")


def test_smarter_weekly_for_a_run_in_condition_shows_start_intervention(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # smarterPageView.js 186-191: a truthy latest condition with appGroup 0
    # adds the Start Intervention button (hasStartButt defaults to true on weekly).
    bucket, cluster = couch
    seed_smarter_runin(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={SMARTER_RUNIN_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == golden("smarter_weekly_runin.json")
    assert body[0]["content"][0]["title"] == "Start Intervention"
    assert body[0]["content"][2]["content"][2:4] == ["Run In", "False"]


# --------------------------------------------------------------------------- #
# Getters (frame's code, generate_goldens.js section 12)
# --------------------------------------------------------------------------- #

# generate_goldens.js section 12's smarterCases, as Python values.
_GETTER_CASES: dict[str, dict[str, Any]] = {
    "empty": {"conditions": [], "foods": [], "weights": [], "goals": [], "fitbit_records": [], "activities": []},
    "full": {
        "conditions": [{"week": 2, "appGroup": 0}, {"week": 3, "appGroup": 2, "mealReplacements": 1}],
        "foods": [
            {"calories": 300.7, "fat": 10, "protein": 20.5, "satFat": 3},
            {"calories": 200, "fat": 5.5, "protein": 0, "satFat": 0},
        ],
        "weights": [{"weight": 182.4}, {"weight": 180.1}],
        "participant": {"startWeight": 175},
        "goals": [{"activity": "60"}, {"activity": "150"}],
        "fitbit_records": [{"fairlyActiveMinutes": 10, "veryActiveMinutes": 5, "steps": 4000}],
        "activities": [{"met": 4, "mvpa": 20, "steps": 100}, {"met": 2, "mvpa": 30}],
        "fitbit": {
            "provider": "googleHealth",
            "googleHealthReason": "Google Health sync stale",
            "missingScopes": "",
            "devices": [],
        },
    },
    "groups": {
        "conditions": [{"appGroup": 1}, {"appGroup": 3}, {"appGroup": 4}],
        "foods": [{"calories": "5", "fat": 1, "protein": 2, "satFat": 1}],
        "weights": [],
        "participant": {"startWeight": 0},
        "goals": [{"activity": "0"}],
        "fitbit_records": [],
        "activities": [{"met": 3, "mvpa": 12}],
        "fitbit": {"devices": [], "missingScopes": []},
    },
    "unknownGroup": {
        "conditions": [{"appGroup": "2"}],
        "foods": [{}],
        "weights": [{"weight": "x"}],
        "participant": None,
        "goals": [{}],
        "fitbit_records": [{"fairlyActiveMinutes": 1, "veryActiveMinutes": 1}],
        "activities": [],
        "fitbit": {"provider": "googleHealth", "missingScopes": "", "devices": [], "lastSyncAt": None},
    },
    "missingGroup": {
        "conditions": [{"week": 2, "mealReplacements": 1}],
        "foods": [],
        "weights": [],
        "goals": [],
        "fitbit_records": [],
        "activities": [],
    },
    "nullCondition": {"conditions": [None], "foods": [], "weights": [], "goals": [], "fitbit_records": [], "activities": []},
}


def _attempt(call: Any) -> Any:
    try:
        return call()
    except TypeError:
        return {"error": "TypeError"}


def test_smarter_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.smarter import SmarterPageData

    cases = golden("smarter_getters.json")
    assert set(_GETTER_CASES) == set(cases)
    for name, values in _GETTER_CASES.items():
        data = SmarterPageData({})
        for field, value in values.items():
            setattr(data, field, value)
        got = {
            "totalcalories": data.totalcalories,
            "totalfat": data.totalfat,
            "totalProtein": data.total_protein,
            "totalsatfat": data.totalsatfat,
            "weight": data.weight,
            "weightDelta": data.weight_delta,
            "appGroup": data.app_group(),
            "calculateWeekNumber": data.calculate_week_number(),
            "percentGoalComplete": data.percent_goal_complete,
            "fitbitStatus": _attempt(lambda data=data: data.fitbit_status),
            "goalFor": data.fetch_goal_for("calories"),
            "daysLogged": data.days_logged,
        }
        assert js_json(got) == cases[name], name


def test_smarter_app_group_on_a_non_object_throws_as_frames_in_does() -> None:
    from openwellness_api.compat.coachapp.pages.studies.smarter import SmarterPageData

    data = SmarterPageData({})
    data.conditions = ["week 2"]
    # smarterPageData.js 151: ("appGroup" in c) on a truthy string throws.
    with pytest.raises(TypeError):
        data.app_group()


# --------------------------------------------------------------------------- #
# The daily pages
# --------------------------------------------------------------------------- #

DAILY_PAGE_IDS = ["dailySummary", "dailyActivity", "dailyNutrition"]


@pytest.mark.parametrize("page_id", DAILY_PAGE_IDS)
def test_smarter_daily_pages_answer_frames_body(
    page_id: str, client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_smarter(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={SMARTER_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"smarter_{page_id}.json")


@pytest.mark.parametrize("page_id", DAILY_PAGE_IDS)
def test_smarter_daily_pages_with_no_data_answer_frames_empty_body(
    page_id: str, client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_smarter_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={SMARTER_EMPTY_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"smarter_{page_id}_empty.json")


def test_smarter_daily_nutrition_in_the_participant_zone(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # smarterPageView.js 405-413 and 483-489: a participant tz moves the
    # printed meal and weight times; the reads keep the process zone's window.
    bucket, cluster = couch
    seed_smarter(frame_db, bucket, cluster, SMARTER_TZ_PID, tz="Asia/Tokyo")

    resp = get_page(client, frame_seed, "dailyNutrition", f"owner={SMARTER_TZ_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("smarter_dailyNutrition_tz.json")


def test_smarter_daily_pages_have_smarters_three_tabs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # smarterPageView.js 551-571: Summary, Activity, Nutrition (stellar's
    # Smoking tab is gone).
    bucket, cluster = couch
    seed_smarter(frame_db, bucket, cluster)

    body = get_page(client, frame_seed, "dailyActivity", f"owner={SMARTER_PID}&{WEEK_1}").json()

    assert [item["title"] for item in body[1:4]] == ["Summary", "Activity", "Nutrition"]
    assert body[4]["type"] == "Table"


# --------------------------------------------------------------------------- #
# info
# --------------------------------------------------------------------------- #


def test_smarter_info_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_smarter(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "info", f"owner={SMARTER_PID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("smarter_info.json")


def test_smarter_info_meal_replacements_is_always_true(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # smarterPageView.js 109-117: mr is "No Condition", "True" or "False",
    # each a non-empty string, so `mr ? "True" : "False"` is always "True".
    from openwellness_api.compat.coachapp.pages.studies.smarter import SmarterPageData, SmarterPageView

    for conditions in ([], [{"appGroup": 0, "mealReplacements": 0}], [{"appGroup": 2, "mealReplacements": 1}]):
        data = SmarterPageData({})
        data.conditions = conditions
        table = SmarterPageView(data).generate_condition_info()
        assert js_json(table)["content"][1]["content"][1] == "True"


# --------------------------------------------------------------------------- #
# participants
# --------------------------------------------------------------------------- #


def test_smarter_participants_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_roster(frame_db, bucket, cluster)
    seed_other_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={SMARTER_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("smarter_participants.json")


def test_smarter_participants_lists_only_the_requested_study(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # T-11-73: another study's participant (X900, uOfK) is never listed.
    bucket, cluster = couch
    seed_roster(frame_db, bucket, cluster)
    seed_other_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={SMARTER_ID}")

    assert resp.status_code == 200, resp.text
    numbers = [row["content"][0] for row in resp.json()[0]["content"][1:]]
    assert numbers == ["M200", "M201"]
    assert SMARTER_OTHER_STUDY_PID not in resp.text
    assert "X900" not in resp.text


def test_smarter_participants_for_a_study_with_none_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_other_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={SMARTER_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("smarter_participants_empty.json")


def _roster_cells() -> dict[str, Any]:
    """M200's cells from the seed constants, without the port.

    smarterPageData.js 181-188 (calculateWeekNumber), 263-289 (each row is
    Moment().startOf('isoWeek') to endOf('isoWeek')); pageData.js 183-189
    (fitbitSteps) and 206-223 (MVPA, MET >= 3).
    """
    now = fixed_clock().astimezone(ZONE)
    monday = datetime.combine(now.date() - timedelta(days=now.isoweekday() - 1), datetime.min.time(), ZONE)
    first, last = monday.date(), (monday + timedelta(days=6)).date()
    start = datetime.fromtimestamp(ROSTER_START, ZONE)
    records = [r for r in ROSTER_FITBIT if first <= date.fromisoformat(r[1]) <= last]
    activities = [a for a in ROSTER_ACTIVITIES if ROSTER_WEEK_START <= a[1] <= ROSTER_WEEK_END]
    return {
        "monday": monday,
        "week": math.floor((monday - start) / timedelta(weeks=1)) + 1,
        "mvpa": sum(fairly + very for _, _, _, fairly, very in records) + sum(m for _, _, met, m in activities if met >= 3),
        "steps": sum(steps for _, _, steps, _, _ in records),
    }


def test_smarter_participants_golden_covers_the_seeded_window() -> None:
    # 1. The rows behind M200's cells lie inside the page's window (now's iso
    #    week); the rows that must not count lie exactly one day or one second
    #    outside either edge.
    cells = _roster_cells()
    assert cells["monday"] == datetime(2026, 11, 30, tzinfo=ZONE)
    assert int(cells["monday"].timestamp()) == ROSTER_WEEK_START
    assert ROSTER_WEEK_END == ROSTER_WEEK_START + 7 * DAY - 1
    for _, day, *_ in ROSTER_FITBIT:
        assert "2026-11-30" <= day <= "2026-12-06"
    assert [day for _, day, *_ in ROSTER_FITBIT_OUTSIDE] == ["2026-11-29", "2026-12-07"]
    for _, when, _, _ in ROSTER_ACTIVITIES:
        assert ROSTER_WEEK_START <= when <= ROSTER_WEEK_END
    assert [when for _, when, _, _ in ROSTER_ACTIVITIES_OUTSIDE] == [ROSTER_WEEK_START - 1, ROSTER_WEEK_END + 1]
    # 2. The golden's cells are what those rows give, each non-zero.
    assert (cells["week"], cells["mvpa"], cells["steps"]) == (4, 55, 5000)
    row = golden("smarter_participants.json")[0]["content"][1]["content"]
    assert row[:5] == ["M200", "Lovelace, Ada", cells["week"], cells["mvpa"], cells["steps"]]


def test_smarter_participants_with_the_seed_moved_out_of_the_window_differs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # M200's records and activities two weeks later: none is in now's iso
    # week, so its MVPA and steps are 0 and the body is not the golden.
    bucket, cluster = couch
    seed_roster(frame_db, bucket, cluster, shift_days=14)

    resp = get_page(client, frame_seed, "participants", f"studyId={SMARTER_ID}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body != golden("smarter_participants.json")
    row = body[0]["content"][1]["content"]
    assert row[:5] == ["M200", "Lovelace, Ada", 4, 0, 0]


# --------------------------------------------------------------------------- #
# Reads and D-12
# --------------------------------------------------------------------------- #


def test_smarter_holds_no_n1ql_constant_and_the_pages_statements_are_distinct() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    pages = "openwellness_api.compat.coachapp.pages"
    collected = [(module, name, text) for module, name, text in n1ql_explain.collect() if module.startswith(pages)]

    # The goal reads are slot1_b's N1QL_GOALS_BY_TYPE (11-14); everything else
    # is a base reader (11-19, 11-20).
    assert [name for mod, name, _ in collected if mod == f"{pages}.studies.smarter"] == []
    assert "N1QL_GOALS_BY_TYPE" in {name for module, name, _ in collected if module == f"{pages}.studies.slot1_b"}
    texts = [text for _, _, text in collected]
    assert len(set(texts)) == len(texts)


@pytest.mark.parametrize("page_id", ["dailySmoking", "dailyStress"])
def test_smarter_answers_an_unknown_page_id_with_the_empty_content(
    page_id: str, client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # dailySmoking is stellar's page id; smarter's pageIDs drop it (38-51).
    bucket, cluster = couch
    seed_smarter(frame_db, bucket, cluster)
    view_calls, query_calls = len(bucket.calls), len(cluster.calls)

    resp = get_page(client, frame_seed, page_id, f"owner={SMARTER_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.json() == []
    assert (len(bucket.calls), len(cluster.calls)) == (view_calls, query_calls)


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        ("weekly", f"owner={SMARTER_PID}&{TWO_WEEKS}"),
        ("dailySummary", f"owner={SMARTER_PID}&{WEEK_1}"),
        ("dailyActivity", f"owner={SMARTER_PID}&{WEEK_1}"),
        ("dailyNutrition", f"owner={SMARTER_PID}&{WEEK_1}"),
    ],
)
def test_smarter_a_failing_goal_read_is_d12s_400_with_one_line(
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
    seed_smarter(frame_db, bucket, cluster)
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
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={SMARTER_ID}"
    ]
    assert SECRET not in resp.text
    for record in capture.records:
        assert SECRET not in record.getMessage()


@pytest.mark.parametrize(("page_id", "query"), [("info", f"owner={SMARTER_PID}"), ("participants", f"studyId={SMARTER_ID}")])
def test_smarter_a_failing_settings_read_is_d12s_400_with_one_line(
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
    seed_smarter(frame_db, bucket, cluster)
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
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={SMARTER_ID}"
    ]
    assert SECRET not in resp.text


@pytest.mark.parametrize(
    ("page_id", "query", "step", "error"),
    [
        # Object.prototype names validate, then this[f]() throws TypeError.
        ("constructor", f"owner={SMARTER_PID}&{WEEK_1}", "page_data", "TypeError"),
        # _validateInputFor (539-561): no owner; participants: page 0 is falsy.
        ("weekly", f"studyId={SMARTER_ID}&{WEEK_1}", "page_data", "PageInputError"),
        ("participants", f"studyId={SMARTER_ID}&page=0", "page_data", "PageInputError"),
        # fetchCoach reads participant.assignedCoachId of a missing participant.
        # (studyId given: the route finds no participant to take it from).
        ("dailySummary", f"studyId={SMARTER_ID}&owner={SMARTER_NO_PARTICIPANT_PID}&{WEEK_1}", "page_data", "TypeError"),
        # pageView.js 128-170 reads user.location: M101 has no user.
        ("info", f"owner={SMARTER_EMPTY_PID}", "page_view", "TypeError"),
    ],
)
def test_smarter_page_errors_are_d12s_400(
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
    seed_smarter(frame_db, bucket, cluster)
    seed_smarter_empty(frame_db, cluster)
    seed_settings(cluster, SMARTER_NO_PARTICIPANT_PID)

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step={step} error={error} record={SMARTER_ID}"
    ]


READ_ONLY_PAGES: list[tuple[str, str]] = [
    ("weekly", f"owner={SMARTER_PID}&{TWO_WEEKS}"),
    ("dailySummary", f"owner={SMARTER_PID}&{WEEK_1}"),
    ("dailyActivity", f"owner={SMARTER_PID}&{WEEK_1}"),
    ("dailyNutrition", f"owner={SMARTER_PID}&{WEEK_1}"),
    ("info", f"owner={SMARTER_PID}"),
    ("participants", f"studyId={SMARTER_ID}"),
]


def test_smarter_page_reads_only_read(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # R3 is a read batch: every statement a smarter page issues is a SELECT,
    # and the Mongo collections are unchanged (the auth session aside).
    bucket, cluster = couch
    seed_smarter(frame_db, bucket, cluster)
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


def test_smarter_has_a_golden_for_each_page_id() -> None:
    from openwellness_api.compat.coachapp.pages.studies.smarter import SmarterPageData

    page_ids = list(SmarterPageData({}).page_ids)
    named = {path.stem.removeprefix("smarter_") for path in GOLDEN.glob("smarter_*.json")}
    variants = {name for name in named if name.endswith(("_empty", "_runin", "_tz"))} | {"getters"}
    assert sorted(named - variants) == sorted(page_ids)
    assert len(named - variants) == len(page_ids) == 6
