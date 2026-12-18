"""D-26 overflow: the uOfK study page controller (11-22).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/uOfK/``
(``ukPageController.js``, ``ukPageData.js``, ``ukPageView.js``) over the base
classes ``pageController.js``, ``pageData.js`` and ``pageView.js``.

Every page id answers frame's body, proven by one golden per page id
(``golden/uOfK_<pageId>.json``) plus variants where the JS branches on the
participant's group or on empty data (``_empty``, ``_ss``, ``_assessor``).
The page goldens are derived from the fixture below; ``golden/README.md``
derives each one with line citations. ``pages_links_uOfK.json`` and
``uOfK_getters.json`` come from frame's own code, run by
``golden/generate_goldens.js`` section 9.

The tracer golden (``uOfK_weekly.json``) is tied to its seeded window: the
seeded rows it shows lie inside the page's window, the out-of-window and
other-owner rows do not, and the same seed moved out of the window renders
a different body (see ``test_uofk_weekly_golden_covers_the_seeded_window``
and ``test_uofk_weekly_with_the_seed_moved_out_of_the_window_differs``).

The process zone is America/Chicago (CST, UTC-6, in December 2019); frame and
``ow_api`` read ``TZ`` from the same ``.env``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo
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
UOFK_ID = STUDY_KEYS_ENV["uOfKId"]
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)
SECRET = "secret uofk failure text"

# The participants' Mongo ids; each one's couchId is the same hex (frame's
# coachapp sends couchId as ``owner``).
UOFK_PID = "5dd0c0ffee0000000000b001"
UOFK_OTHER_PID = "5dd0c0ffee0000000000b002"
UOFK_EMPTY_PID = "5dd0c0ffee0000000000b003"

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the intervention start
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
DAY = 86400
HOUR = 3600
MINUTE = 60
DAY_1202 = date(2019, 12, 2)

# The weekly page's window: Mon 2019-12-02 00:00 to Sun 2019-12-15
# 23:59:59 (``endDate`` is ``Moment('2019-12-15').endOf('day')``; ``unix()``
# drops the milliseconds). Its two iso-week rows split at Mon 12-09 00:00.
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
USER_STRESS_VIEW = ("userStress", "byOwnerStressDateAndCreatedAt")
USER_SLEEP_VIEW = ("userSleep", "byOwnerSleepDateAndCreatedAt")
FITBIT_SLEEP_VIEW = ("fitbitSleepSession", "byOwnerAndDateSleepAndCreatedAt")

# UserFoods: (name, eatenAt, fields). Apple is at week 1's last second (the
# inclusive end key).
FOODS: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("Oatmeal", MON_1202 + DAY + 12 * HOUR + 30 * MINUTE, {"calories": 300.7, "fat": 10, "satFat": 2, "fvCredit": 4}),
    ("Salad", MON_1202 + 3 * DAY + 8 * HOUR + 15 * MINUTE, {"calories": 250, "fat": 10.6, "fvCredit": 5}),
    ("Apple", MON_1202 + 7 * DAY - 1, {"calories": 95, "fat": 0.3, "fvCredit": 6}),
    ("Pasta", MON_1202 + 9 * DAY + 19 * HOUR, {"calories": 1000, "fat": 40, "satFat": 5, "fvCredit": 1}),
    ("Banana", MON_1202 + 11 * DAY + 10 * HOUR, {"calories": 105, "fat": 0.4, "fvCredit": 2}),
)
# Outside the window: eaten at the window's end + 1 (Mon 12-16 00:00).
FOOD_PAST_END = ("Cake", MON_1202 + 14 * DAY, {"calories": 500, "fat": 25, "fvCredit": 9})
# Another owner's food inside the window.
FOOD_OTHER_OWNER = ("Soup", MON_1202 + 2 * DAY + 12 * HOUR, {"calories": 200, "fat": 8, "fvCredit": 8})

# FitbitRecords: (id, days after Mon 12-02, fields).
FITBIT: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("fr1", 1, {"sedentaryMinutes": 600, "lightlyActiveMinutes": 100, "fairlyActiveMinutes": 20, "veryActiveMinutes": 10, "steps": 5000}),
    ("fr2", 3, {"sedentaryMinutes": 500, "lightlyActiveMinutes": 50, "fairlyActiveMinutes": 30, "veryActiveMinutes": 20, "steps": 7000}),
    ("fr3", 8, {"sedentaryMinutes": 700, "lightlyActiveMinutes": 60, "fairlyActiveMinutes": 25, "veryActiveMinutes": 15, "steps": 6000}),
)
# Outside the window: Mon 12-16, the day after its last.
FITBIT_PAST_END = ("fr4", 14, {"sedentaryMinutes": 900, "lightlyActiveMinutes": 10, "fairlyActiveMinutes": 50, "veryActiveMinutes": 50, "steps": 9999})

# PhysicalActivities: (id, date, met, fields). MET 3 or more counts as MVPA.
ACTIVITIES: tuple[tuple[str, int, Any, dict[str, Any]], ...] = (
    ("act1", MON_1202 + 2 * DAY + 7 * HOUR, 4, {"mvpa": 30, "paName": "Walking"}),
    ("act2", MON_1202 + 5 * DAY + 10 * HOUR, 2, {"mvpa": 15, "paName": "Yoga"}),
    ("act3", MON_1202 + 8 * DAY + 18 * HOUR, 3.5, {"mvpa": 45, "paName": "Running"}),
)
# Outside the window: the window's end + 1.
ACTIVITY_PAST_END = ("act4", MON_1202 + 14 * DAY, 5, {"mvpa": 99, "paName": "Rowing"})

# UserSleeps (view values): (id, sleepDate, inBedTime, outOfBedTime, fields).
USER_SLEEP: tuple[tuple[str, str, int, int, dict[str, Any]], ...] = (
    # Mon 12-02 22:30 to Tue 06:15: 465 minutes.
    ("us1", "2019-12-03", MON_1202 + 22 * HOUR + 30 * MINUTE, MON_1202 + DAY + 6 * HOUR + 15 * MINUTE, {"minutesAwoken": 12, "minutesToSleep": 20}),
    # Tue 12-10 23:00 to Wed 05:30:30: 390.5 minutes.
    ("us2", "2019-12-11", MON_1202 + 8 * DAY + 23 * HOUR, MON_1202 + 9 * DAY + 5 * HOUR + 30 * MINUTE + 30, {"minutesAwoken": 5, "minutesToSleep": 10}),
)
USER_SLEEP_PAST_END = ("us3", "2019-12-16", MON_1202 + 13 * DAY + 23 * HOUR, MON_1202 + 14 * DAY + 7 * HOUR, {"minutesAwoken": 1, "minutesToSleep": 1})

# FitbitSleep sessions (documents): (id, dateOfSleep, fields).
FITBIT_SLEEP: tuple[tuple[str, str, dict[str, Any]], ...] = (
    (
        "fs1",
        "2019-12-05",
        {"startTime": "2019-12-04T23:10:00.000", "timeInBed": 480, "minutesAsleep": 430, "minutesAwake": 35, "minutesToFallAsleep": 15},
    ),
)

# UserStress (view values): (id, stressDate, createdAt, rating).
USER_STRESS: tuple[tuple[str, str, int, Any], ...] = (
    ("st1", "2019-12-03", MON_1202 + DAY + 20 * HOUR, 3),
    ("st2", "2019-12-06", MON_1202 + 4 * DAY + 21 * HOUR + 15 * MINUTE, 6),
    ("st3", "2019-12-12", MON_1202 + 10 * DAY + 19 * HOUR, 4),
)

# Sessions (N1QL_SESSIONS): (id, start in seconds, fields). se3 has no
# sessionType, so it is no relaxation exercise.
SESSIONS: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("se1", MON_1202 + DAY + 21 * HOUR, {"sessionType": 0, "durationInMS": 605000}),
    ("se2", MON_1202 + 3 * DAY + 7 * HOUR + 30 * MINUTE, {"sessionType": 2, "durationInMS": 900000}),
    ("se3", MON_1202 + 4 * DAY + 12 * HOUR, {"durationInMS": 300000}),
    ("se4", MON_1202 + 9 * DAY + 20 * HOUR, {"sessionType": 1, "durationInMS": 1201500}),
)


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


def seed_study_participant(db: Any, pid: str, **fields: Any) -> None:
    """A uOfK participant whose couchId is its own id hex."""
    db["participants"].insert_one({"_id": ObjectId(pid), "couchId": pid, "studyId": ObjectId(UOFK_ID), **fields})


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


def seed_user_sleep(bucket: FakeBucket, owner: str, sleep_date: str, in_bed: int, out_of_bed: int, **values: Any) -> None:
    bucket.add(
        USER_SLEEP_VIEW,
        [owner, sleep_date, out_of_bed],
        {"sleepDate": sleep_date, "inBedTime": in_bed, "outOfBedTime": out_of_bed, "createdAt": out_of_bed, **values},
    )


def seed_fitbit_sleep(bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, day: str, **values: Any) -> None:
    bucket.add(FITBIT_SLEEP_VIEW, [owner, day, 1], {}, id=doc_id)
    cluster.put(doc_id, {"type": "FitbitSleep", "owner": owner, "dateOfSleep": day, **values})


def seed_user_stress(bucket: FakeBucket, owner: str, stress_date: str, created: int, rating: Any) -> None:
    bucket.add(USER_STRESS_VIEW, [owner, stress_date, created], {"stressDate": stress_date, "rating": rating, "createdAt": created})


def seed_session(cluster: FakeCluster, owner: str, doc_id: str, start: int, **values: Any) -> None:
    """A Session read by ``Session.fetchSessions`` (N1QL_SESSIONS, ``timeStartInMS`` in ms)."""
    cluster.put(
        doc_id,
        {"type": "Session", "owner": owner, "createdAt": start, "timeStartInMS": start * 1000, **values},
    )


def seed_coach_and_user(db: Any) -> tuple[ObjectId, ObjectId]:
    coach = ObjectId()
    db["admins"].insert_one({"_id": coach, "name": {"first": "Grace", "last": "Hopper"}})
    user = ObjectId()
    db["users"].insert_one(
        {
            "_id": user,
            "email": "u100@example.org",
            "username": "u100",
            "location": "Lexington",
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


def seed_uofk(
    db: Any,
    bucket: FakeBucket,
    cluster: FakeCluster,
    pid: str = UOFK_PID,
    *,
    groups: tuple[Any, Any, Any] = (1, 2, 2),
    shift: int = 0,
) -> None:
    """The uOfK fixture: U100 over Mon 2019-12-02 to Sun 2019-12-15, golden/README.md.

    ``groups`` are the ``appGroup`` of the week 2, 3 and 4 conditions (1 is
    SS, 2 CV, 3 Eligible). ``shift`` moves the foods, Fitbit records and
    activities (the rows behind the weekly CV cells) by that many seconds (a
    whole number of days for the Fitbit dates).
    """
    coach, user = seed_coach_and_user(db)
    seed_study_participant(
        db, pid, participantNumber="U100", tz="America/New_York", assignedCoachId=coach, userId=user
    )
    seed_google(db, pid)
    seed_settings(cluster, pid)
    for week, (group, delta) in zip((2, 3, 4), zip(groups, (-1.5, -2.25, 0.5), strict=True), strict=True):
        seed_condition(bucket, pid, week, appGroup=group, weightDelta=delta)
    # Mon 12-02 09:00 and Tue 12-10 09:00.
    seed_goal(
        bucket, cluster, pid, f"goal-1-{pid}", MON_1202 + 9 * HOUR,
        activity="150", fruitVegCredit=5, sleepMinutes=420, relaxationExercises=3,
        inactiveMinutes=600, stressRating=4, rewardEarned=10,
    )
    seed_goal(
        bucket, cluster, pid, f"goal-2-{pid}", MON_1202 + 8 * DAY + 9 * HOUR,
        activity="180", fruitVegCredit=6, sleepMinutes=450, relaxationExercises=4,
        inactiveMinutes=550, stressRating=3, rewardEarned=None,
    )
    for name, eaten_at, fields in (*FOODS, FOOD_PAST_END):
        seed_food(bucket, pid, name, eaten_at + shift, **fields)
    name, eaten_at, fields = FOOD_OTHER_OWNER
    seed_food(bucket, UOFK_OTHER_PID, name, eaten_at, **fields)
    for doc_id, days, fields in (*FITBIT, FITBIT_PAST_END):
        seed_fitbit_record(bucket, cluster, pid, f"{doc_id}-{pid}", ymd(days + shift // DAY), **fields)
    for doc_id, when, met, fields in (*ACTIVITIES, ACTIVITY_PAST_END):
        seed_activity(bucket, cluster, pid, f"{doc_id}-{pid}", when + shift, met, **fields)
    for _doc_id, sleep_date, in_bed, out_of_bed, fields in (*USER_SLEEP, USER_SLEEP_PAST_END):
        seed_user_sleep(bucket, pid, sleep_date, in_bed, out_of_bed, **fields)
    for doc_id, day, fields in FITBIT_SLEEP:
        seed_fitbit_sleep(bucket, cluster, pid, f"{doc_id}-{pid}", day, **fields)
    for _doc_id, stress_date, created, rating in USER_STRESS:
        seed_user_stress(bucket, pid, stress_date, created, rating)
    for doc_id, start, fields in SESSIONS:
        seed_session(cluster, pid, f"{doc_id}-{pid}", start, **fields)


def seed_uofk_empty(db: Any, cluster: FakeCluster) -> None:
    """U101: settings only (no condition, goal, food, record, activity, sleep, stress or session)."""
    seed_study_participant(db, UOFK_EMPTY_PID, participantNumber="U101")
    seed_settings(cluster, UOFK_EMPTY_PID)


# --------------------------------------------------------------------------- #
# Registry (D-26)
# --------------------------------------------------------------------------- #


def test_controller_for_gives_uofk_its_controller_and_frames_links() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.uofk import UOfKPageController

    controller = registry.controller_for(UOFK_ID)

    assert type(controller) is UOfKPageController
    assert controller.study_id == UOFK_ID
    assert controller.namespace == "uk"
    assert controller.rel_href == "/rels/uOfK/rel"
    # ukPageData.js 18-33: pageIDs in frame's order.
    assert list(controller.page_data_cls({}).page_ids) == [
        "weekly",
        "dailySummary",
        "dailyNutrition",
        "dailyActivity",
        "dailySleep",
        "dailyStress",
        "info",
    ]
    # pageController.js pages() 107-122 over ukPageData's pageIDs, from frame's code.
    assert controller.pages() == golden("pages_links_uOfK.json")


# --------------------------------------------------------------------------- #
# weekly (the tracer)
# --------------------------------------------------------------------------- #


def test_uofk_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_uofk(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={UOFK_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("uOfK_weekly.json")


def _week_cells(start: int, end: int) -> dict[str, int]:
    """The weekly CV row's cells from the seed constants (ukPageData.js 160-263, pageData.js 206-223)."""
    zone = ZoneInfo("America/Chicago")
    first, last = datetime.fromtimestamp(start, zone).date(), datetime.fromtimestamp(end, zone).date()
    records = [fields for _, days, fields in FITBIT if first <= DAY_1202 + timedelta(days=days) <= last]
    activities = [(met, fields) for _, when, met, fields in ACTIVITIES if start <= when <= end]
    fruit = [fields["fvCredit"] for _, eaten_at, fields in FOODS if start <= eaten_at <= end]
    return {
        "days_logged": len(records) + len(activities),
        "low_fruit": min(fruit),
        "high_fruit": max(fruit),
        "mvpa": sum(r["fairlyActiveMinutes"] + r["veryActiveMinutes"] for r in records)
        + sum(fields["mvpa"] for met, fields in activities if met >= 3),
        "inactive_high": max(
            r["sedentaryMinutes"] // (r["veryActiveMinutes"] + r["lightlyActiveMinutes"] + r["fairlyActiveMinutes"])
            for r in records
        ),
    }


def test_uofk_weekly_golden_covers_the_seeded_window() -> None:
    # The review note on the pages PR: the populated golden must be shown to
    # come from rows inside the seeded window.
    #
    # 1. Every row behind the golden's cells lies inside the page's window,
    #    and the rows that must not count lie outside it (past the end, or
    #    another owner's).
    for _, eaten_at, _ in FOODS:
        assert WINDOW_START <= eaten_at <= WINDOW_END
    for _, when, _, _ in ACTIVITIES:
        assert WINDOW_START <= when <= WINDOW_END
    for _, days, _ in FITBIT:
        assert 0 <= days <= 13
    assert FOOD_PAST_END[1] == WINDOW_END + 1
    assert ACTIVITY_PAST_END[1] == WINDOW_END + 1
    assert FITBIT_PAST_END[1] == 14
    assert WINDOW_START <= FOOD_OTHER_OWNER[1] <= WINDOW_END
    # 2. Each iso-week row holds seeded rows, and the golden's cells are
    #    their totals: non-zero values that only those rows can produce.
    rows = golden("uOfK_weekly.json")[1]["content"][1:]
    assert len(rows) == len(WEEK_BOUNDS)
    for row, (start, end) in zip(rows, WEEK_BOUNDS, strict=True):
        cells = _week_cells(start, end)
        assert all(value > 0 for value in cells.values()), cells
        _week, _range, days_logged, low, high, mvpa, _goal, inactive_high, _inactive_low = row["content"]
        assert (days_logged, low, high, mvpa, inactive_high) == (
            cells["days_logged"],
            cells["low_fruit"],
            cells["high_fruit"],
            cells["mvpa"],
            cells["inactive_high"],
        )
    # 3. Every seeded row counts somewhere: the two weeks together hold all
    #    of them (Apple at the first week's last second included).
    assert sum(_week_cells(*bounds)["days_logged"] for bounds in WEEK_BOUNDS) == len(FITBIT) + len(ACTIVITIES)
    assert sorted(
        fields["fvCredit"] for _, eaten_at, fields in FOODS for start, end in WEEK_BOUNDS if start <= eaten_at <= end
    ) == sorted(fields["fvCredit"] for _, _, fields in FOODS)


def test_uofk_weekly_with_the_seed_moved_out_of_the_window_differs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # The same seed two weeks later: no food, Fitbit record or activity is in
    # the window, so the CV cells are 0 and the body is not the golden.
    bucket, cluster = couch
    seed_uofk(frame_db, bucket, cluster, shift=14 * DAY)

    resp = get_page(client, frame_seed, "weekly", f"owner={UOFK_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body != golden("uOfK_weekly.json")
    for row in body[1]["content"][1:]:
        _week, _range, days_logged, low, high, mvpa, _goal, inactive_high, inactive_low = row["content"]
        assert (days_logged, low, high, mvpa, inactive_high, inactive_low) == (0, 0, 0, 0, 0, 0)


# --------------------------------------------------------------------------- #
# Getters (frame's code, generate_goldens.js section 9)
# --------------------------------------------------------------------------- #

# ukPageData fetched field -> the port's attribute.
_FIELDS = {
    "foods": "foods",
    "weights": "weights",
    "conditions": "conditions",
    "fitbitRecords": "fitbit_records",
    "activities": "activities",
    "userSleep": "user_sleep",
    "fitbitSleepSessions": "fitbit_sleep_sessions",
    "sessions": "sessions",
    "userStress": "user_stress",
    "goals": "goals",
}

# ukPageData getter -> the port's attribute, for uOfK_getters.json.
_GETTERS = {
    "totalcalories": "totalcalories",
    "totalfat": "totalfat",
    "totalsatfat": "totalsatfat",
    "weight": "weight",
    "weightDelta": "weight_delta",
    "condition": "condition",
    "group": "group",
    "daysLogged": "days_logged",
    "lowfruit": "lowfruit",
    "highfruit": "highfruit",
    "avgfruit": "avgfruit",
    "avgFoodLogged": "avg_food_logged",
    "totalInactiveMinutes": "total_inactive_minutes",
    "inactiveHigh": "inactive_high",
    "inactiveLow": "inactive_low",
    "lowsleep": "lowsleep",
    "highsleep": "highsleep",
    "avgsleep": "avgsleep",
    "totalsleep": "totalsleep",
    "totalManage": "total_manage",
    "inactivePercentGoals": "inactive_percent_goals",
    "inacvtiveAverage": "inacvtive_average",
    "totalfvCredit": "totalfv_credit",
    "avgStress": "avg_stress",
    "minStress": "min_stress",
    "maxStress": "max_stress",
}
_GOAL_METRICS = ["fv", "sleep", "relaxation", "inactive", "stress", "incentive", "calories"]
_MINS = [430, 465, 390.5, 0, -30, 59.99, "12"]
_DURATIONS = [605, 900, 1201.5, 59.5, -61, 0]

# generate_goldens.js section 9 (ukCases), the same fetched objects.
_FULL_SLEEP = [
    {"type": "UserSleep", "sleepDate": "2019-12-03", "inBedTime": 1575347400, "outOfBedTime": 1575375300},
]
_GETTER_CASES: dict[str, dict[str, Any]] = {
    "empty": {
        "foods": [], "weights": [], "conditions": [], "fitbitRecords": [], "activities": [],
        "userSleep": [], "fitbitSleepSessions": [], "sessions": [], "userStress": [], "goals": {},
    },
    "full": {
        "foods": [
            {"calories": 300.7, "fat": 10, "satFat": 2, "fvCredit": 4},
            {"calories": 250, "fat": 10.6, "fvCredit": 5},
            {"calories": 95, "fat": 0.3, "fvCredit": 6},
        ],
        "weights": [{"weight": 200}, {"weight": 198.5}],
        "conditions": [{"week": 2, "appGroup": 1, "weightDelta": -1.5}, {"week": 3, "appGroup": 2, "weightDelta": -2.25}],
        "fitbitRecords": [
            {"fitbitDate": "2019-12-03", "sedentaryMinutes": 600, "lightlyActiveMinutes": 100, "fairlyActiveMinutes": 20, "veryActiveMinutes": 10},
            {"fitbitDate": "2019-12-05", "sedentaryMinutes": 500, "lightlyActiveMinutes": 50, "fairlyActiveMinutes": 30, "veryActiveMinutes": 20},
        ],
        "activities": [{"date": 1575464400, "mvpa": 30, "met": 4}, {"date": 1575734400, "mvpa": 15, "met": 2}],
        "userSleep": _FULL_SLEEP,
        "fitbitSleepSessions": [{"type": "FitbitSleep", "dateOfSleep": "2019-12-05", "minutesAsleep": 430}],
        "sessions": [{"sessionType": 0}, {"sessionType": 2}, {"durationInMS": 1}],
        "userStress": [{"rating": 3}, {"rating": 6}],
        "goals": {
            "2019-12-02": {
                "fruitVegCredit": 5, "sleepMinutes": 420, "relaxationExercises": 3,
                "inactiveMinutes": 600, "stressRating": 4, "rewardEarned": 10,
            }
        },
    },
    "odd": {
        "foods": [{"calories": "12", "fat": "x", "satFat": "1", "fvCredit": "2"}, {"calories": 3, "fvCredit": None}],
        "weights": [{}],
        "conditions": [{"appGroup": 4, "weightDelta": "1"}, {"appGroup": 3}],
        "fitbitRecords": [
            {"fitbitDate": "2019-12-03", "sedentaryMinutes": 600, "lightlyActiveMinutes": 0, "fairlyActiveMinutes": 0, "veryActiveMinutes": 0},
        ],
        "activities": [],
        "userSleep": [
            {"type": "UserSleep", "sleepDate": "2019-12-04", "inBedTime": 1575440000, "outOfBedTime": 1575463430},
            {"type": "Other", "sleepDate": "2019-12-02"},
        ],
        "fitbitSleepSessions": [{"type": "FitbitSleep", "dateOfSleep": "2019-12-05", "minutesAsleep": "430"}],
        "sessions": [{"sessionType": None}],
        "userStress": [{"rating": "3"}, {"rating": None}, {}],
        "goals": [{"rewardEarned": None}],
    },
    "unknown": {
        "foods": [{"fvCredit": 7}],
        "weights": [],
        "conditions": [{"appGroup": "1"}, {"appGroup": 0}],
        "fitbitRecords": [
            {"sedentaryMinutes": 10, "lightlyActiveMinutes": 1, "fairlyActiveMinutes": 1, "veryActiveMinutes": 1},
            {"sedentaryMinutes": 20, "lightlyActiveMinutes": 1, "fairlyActiveMinutes": 1, "veryActiveMinutes": 1},
        ],
        "activities": [],
        "userSleep": [],
        "fitbitSleepSessions": [{"type": "Other", "dateOfSleep": "2019-12-05"}],
        "sessions": [],
        "userStress": [{"rating": 2}],
        "goals": {"a": {}},
    },
}


def _attempt(call: Any) -> Any:
    try:
        return call()
    except TypeError:
        return {"error": "TypeError"}


def test_uofk_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.uofk import UOfKPageData

    cases = golden("uOfK_getters.json")
    assert set(_GETTER_CASES) == set(cases)
    for name, fetched in _GETTER_CASES.items():
        data = UOfKPageData({})
        for field, value in fetched.items():
            setattr(data, _FIELDS[field], value)
        got: dict[str, Any] = {key: _attempt(lambda attr=attr: getattr(data, attr)) for key, attr in _GETTERS.items()}
        got["goalFor"] = [_attempt(lambda m=metric: data.fetch_goal_for(m)) for metric in _GOAL_METRICS]
        got["minsToString"] = [data.mins_to_string(value) for value in _MINS]
        got["convertToDuration"] = [data.convert_to_duration(value) for value in _DURATIONS]
        assert js_json(got) == cases[name], name


# --------------------------------------------------------------------------- #
# The other page ids
# --------------------------------------------------------------------------- #

DAILY_PAGES = ["dailySummary", "dailyNutrition", "dailyActivity", "dailySleep", "dailyStress"]
ALL_PAGES = ["weekly", *DAILY_PAGES, "info"]
# The goldens' variant suffixes: no data, the SS group, an mbcAssessor admin.
VARIANTS = ("_empty", "_ss", "_assessor")


def _query(page_id: str) -> str:
    return TWO_WEEKS if page_id == "weekly" else WEEK_1


def test_one_golden_per_page_id() -> None:
    from openwellness_api.compat.coachapp.pages import registry

    page_ids = list(registry.PORTED["uOfK"].page_data_cls({}).page_ids)
    names = {path.stem for path in GOLDEN.glob("uOfK_*.json")}
    page_goldens = {name for name in names if name[len("uOfK_") :] in page_ids}
    without_variants = [name for name in names if not name.endswith(VARIANTS) and name != "uOfK_getters"]

    assert page_goldens == {f"uOfK_{page_id}" for page_id in page_ids}
    assert len(without_variants) == len(page_ids)


@pytest.mark.parametrize("page_id", [*DAILY_PAGES, "info"])
def test_uofk_pages_answer_frames_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    bucket, cluster = couch
    seed_uofk(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={UOFK_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"uOfK_{page_id}.json")


@pytest.mark.parametrize("page_id", ["weekly", "dailySummary"])
def test_uofk_ss_group_answers_frames_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    # ukPageView.js 139-226 and 250-266: the SS (appGroup 1) columns.
    bucket, cluster = couch
    seed_uofk(frame_db, bucket, cluster, groups=(2, 1, 1))

    resp = get_page(client, frame_seed, page_id, f"owner={UOFK_PID}&{_query(page_id)}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"uOfK_{page_id}_ss.json")


def test_uofk_daily_summary_for_an_mbc_assessor_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # ukPageView.js 268-292: neither CV nor SS (Eligible here) and the admin
    # is in mbcAssessor, so saturated fat is shown.
    bucket, cluster = couch
    seed_uofk(frame_db, bucket, cluster, groups=(0, 3, 3))
    assessor = frame_seed.seed_admin(True, groups={"root": "Root", "mbcAssessor": "MBC Assessor"})

    resp = client.get(
        f"/api/pages/dailySummary?owner={UOFK_PID}&{WEEK_1}",
        headers={"Authorization": frame_seed.seed_session(assessor)},
    )

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("uOfK_dailySummary_assessor.json")


@pytest.mark.parametrize("page_id", ["weekly", *DAILY_PAGES])
def test_uofk_pages_with_no_data_answer_frames_empty_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    _, cluster = couch
    seed_uofk_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={UOFK_EMPTY_PID}&{_query(page_id)}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"uOfK_{page_id}_empty.json")


def test_uofk_daily_summary_day_ends_at_its_last_second(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # Adjacency: each day row is Moment(day).startOf('day') to .endOf('day')
    # (ukPageData.js 488-490). A food at Tue 12-03 23:59:59 is Tuesday's; one
    # at Wed 12-04 00:00:00 is Wednesday's.
    bucket, cluster = couch
    seed_uofk(frame_db, bucket, cluster)
    seed_food(bucket, UOFK_PID, "Late", MON_1202 + 2 * DAY - 1, calories=1, fat=1, fvCredit=10)
    seed_food(bucket, UOFK_PID, "Early", MON_1202 + 2 * DAY, calories=1, fat=1, fvCredit=20)

    resp = get_page(client, frame_seed, "dailySummary", f"owner={UOFK_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    fv = {row["content"][0]: row["content"][1] for row in body[-1]["content"][1:]}
    expected = {row["content"][0]: row["content"][1] for row in golden("uOfK_dailySummary.json")[-1]["content"][1:]}
    assert expected["12/3/2019"] == 4  # Oatmeal only
    assert expected["12/4/2019"] == 0
    assert fv == {**expected, "12/3/2019": 4 + 10, "12/4/2019": 20}


def test_uofk_answers_an_unknown_page_id_with_the_empty_content(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_uofk(frame_db, bucket, cluster)
    view_calls, query_calls = len(bucket.calls), len(cluster.calls)

    resp = get_page(client, frame_seed, "participants", f"owner={UOFK_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.json() == []
    assert (len(bucket.calls), len(cluster.calls)) == (view_calls, query_calls)


def test_uofk_holds_no_n1ql_constant_and_the_pages_statements_are_distinct() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    pages = "openwellness_api.compat.coachapp.pages"
    collected = [(module, name, text) for module, name, text in n1ql_explain.collect() if module.startswith(pages)]

    # Every uOfK read is a base reader; it adds no statement.
    assert [name for module, name, _ in collected if module == f"{pages}.studies.uofk"] == []
    texts = [text for _, _, text in collected]
    assert texts
    assert len(set(texts)) == len(texts)


@pytest.mark.parametrize("page_id", ALL_PAGES)
def test_uofk_a_failing_user_stress_read_is_d12s_400_with_one_line(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    bucket, cluster = couch
    seed_uofk(frame_db, bucket, cluster)
    original = bucket.view_query

    def failing(design: str, view: str, options: Any) -> Any:
        if (design, view) == USER_STRESS_VIEW:
            raise RuntimeError(SECRET)
        return original(design, view, options)

    bucket.view_query = failing  # type: ignore[method-assign]

    resp = get_page(client, frame_seed, page_id, f"owner={UOFK_PID}&{_query(page_id)}")

    if page_id not in ("weekly", "dailySummary", "dailyStress"):
        # Only the week rows, the summary's day rows and dailyStress read UserStress.
        assert resp.status_code == 200
        assert capture.lines() == []
        return
    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={UOFK_ID}"
    ]
    assert SECRET not in resp.text
    for record in capture.records:
        assert SECRET not in record.getMessage()


@pytest.mark.parametrize(
    ("page_id", "query", "step", "error"),
    [
        # Object.prototype names validate, then this[f]() throws TypeError.
        ("constructor", f"owner={UOFK_PID}&{WEEK_1}", "page_data", "TypeError"),
        # _validateInputFor (670-681): no owner.
        ("weekly", f"studyId={UOFK_ID}&{WEEK_1}", "page_data", "PageInputError"),
        # An owner with no participant: the participant table reads its number.
        ("weekly", f"studyId={UOFK_ID}&owner={UOFK_OTHER_PID}&{TWO_WEEKS}", "page_view", "TypeError"),
        ("dailySummary", f"studyId={UOFK_ID}&owner={UOFK_OTHER_PID}&{WEEK_1}", "page_view", "TypeError"),
        # info for a participant with no user: generateParticipantInfo reads it.
        ("info", f"studyId={UOFK_ID}&owner={UOFK_EMPTY_PID}&{WEEK_1}", "page_view", "TypeError"),
    ],
)
def test_uofk_page_errors_are_d12s_400(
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
    seed_uofk(frame_db, bucket, cluster)
    seed_uofk_empty(frame_db, cluster)
    seed_settings(cluster, UOFK_OTHER_PID)

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step={step} error={error} record={UOFK_ID}"
    ]


def test_uofk_page_reads_only_read(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # R3 is a read batch: every statement a uOfK page issues is a SELECT,
    # and the Mongo collections are unchanged.
    bucket, cluster = couch
    seed_uofk(frame_db, bucket, cluster)
    headers = {"Authorization": frame_seed.root_session()}
    before = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}

    for page_id in ALL_PAGES:
        resp = client.get(f"/api/pages/{page_id}?owner={UOFK_PID}&{_query(page_id)}", headers=headers)
        assert resp.status_code == 200, page_id

    assert cluster.calls
    assert all(statement.lstrip().upper().startswith("SELECT") for statement, _ in cluster.calls)
    after = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}
    # The route's auth touches the frame session's lastActive; every other
    # collection is unchanged.
    assert {k: v for k, v in after.items() if k != "sessions"} == {k: v for k, v in before.items() if k != "sessions"}


def test_add_minutes_follows_moments_add() -> None:
    # ukPageView.js 518: Moment(startTime).add(timeInBed, 'minutes'), moment 2.30.
    from openwellness_api.compat.coachapp.pages.moment import format_moment, from_value
    from openwellness_api.compat.coachapp.pages.studies import add_minutes as _add_minutes
    from openwellness_api.compat.shared.joi import MISSING

    start = from_value("2019-12-04T23:10:00.000")
    assert start is not None

    def shown(minutes: Any) -> str:
        return format_moment(_add_minutes(start, minutes), "YYYY-MM-DD hh:mm:ss a")

    assert shown(480) == "2019-12-05 07:10:00 am"
    assert shown("30") == "2019-12-04 11:40:00 pm"
    assert shown(1.5) == "2019-12-04 11:11:30 pm"
    # undefined, null and NaN add nothing; an infinite value is an invalid date.
    for nothing in (MISSING, None, "x", float("nan")):
        assert _add_minutes(start, nothing) == start
    assert _add_minutes(start, float("inf")) is None
    assert _add_minutes(None, 5) is None
