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
