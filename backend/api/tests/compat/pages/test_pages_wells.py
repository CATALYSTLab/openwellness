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
