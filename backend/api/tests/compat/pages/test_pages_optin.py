"""D-26 overflow: the optin study page controller (11-24).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/optin/``
(``opPageController.js``, ``opPageData.js``, ``opPageView.js``) over the base
classes, keyed by ``STUDY_SPECIFIC.mPower2Id`` (``pageController.js`` 27-80,
``config.js`` 112-129). Frame's optin files are evo's with named changes
(``diff -w``: 190 changed lines in the PageData, 126 in the PageView), so the
port subclasses ``studies/slot1_a.py``'s evo classes and overrides only the
changes.

Every page id answers frame's body, proven by one golden per page id
(``golden/optin_<pageId>.json``) plus variants where the JS branches on empty
data (``_empty``) or a Run In condition (``_runin``). ``golden/README.md``
derives each one with line citations.

The tracer golden (``optin_weekly.json``, derived by hand) is tied to its
seeded window: the seeded rows it shows lie inside the page's window, the
out-of-window and other-owner rows do not, and the same seed moved out of
the window renders a different body (see
``test_optin_weekly_golden_covers_the_seeded_window`` and
``test_optin_weekly_with_the_seed_moved_out_of_the_window_differs``).

The process zone is America/Chicago (CST, UTC-6, in December 2019).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import date, datetime, timedelta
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
ZONE = ZoneInfo("America/Chicago")
OPTIN_ID = STUDY_KEYS_ENV["mPower2Id"]
# The legacy mPower study: forStudy has no branch for /studyID/mPower.
LEGACY_MPOWER_ID = STUDY_KEYS_ENV["mPowerId"]

# The participants' Mongo ids; each one's couchId is the same hex.
OPTIN_PID = "5dd0c0ffee00000000001b01"  # O100, the fixture
OPTIN_OTHER_PID = "5dd0c0ffee00000000001b02"  # another owner's rows inside the window
OPTIN_EMPTY_PID = "5dd0c0ffee00000000001b03"  # O101: settings only
OPTIN_RUNIN_PID = "5dd0c0ffee00000000001b04"  # O102: a Run In condition
OPTIN_NO_PARTICIPANT_PID = "5dd0c0ffee00000000001b05"  # settings, no participant

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the intervention start (settings.startDate)
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
DAY = 86400
HOUR = 3600
MINUTE = 60
DAY_1202 = date(2019, 12, 2)

# _fetchWeekly (opPageData.js 301-321): rows from startDate's iso week while
# curDate < the end of endDate's iso week: Mon 2019-12-02 00:00 to Sun
# 2019-12-15 23:59:59, split at Mon 12-09.
TWO_WEEKS = "startDate=2019-12-02&endDate=2019-12-15"
WEEK_1 = "startDate=2019-12-02&endDate=2019-12-08"
WINDOW_START = MON_1202
WINDOW_END = MON_1202 + 14 * DAY - 1
WEEK_BOUNDS = ((MON_1202, MON_1202 + 7 * DAY - 1), (MON_1202 + 7 * DAY, MON_1202 + 14 * DAY - 1))

CONDITION_VIEW = ("condition", "byOwnerAndWeekAndCreatedAt")
USER_FOOD_VIEW = ("userFood", "byOwnerAndDateEatenAndCreatedAt")
FITBIT_RECORD_VIEW = ("fitbitRecord", "byOwnerAndFitbitDateAndCreatedAt")
ACTIVITY_VIEW = ("physicalActivity", "allByOwnerAndDateOfActivityAndCreatedAt")
GOAL_VIEW = ("goal", "byOwnerAndStartDateAndCreatedAt")

# Weekly conditions: (week, appGroup, coaching, mealReplacements,
# notificationGroup, weightDelta). UserSettings.calculateWeekNumber
# (user-settings.js 64-78) rounds, so a week row's Sunday end is the next
# week: row Mon 12-02 to Sun 12-08 reads weeks 2 and 3, row Mon 12-09 to Sun
# 12-15 weeks 3 and 4, and the parent (12-02 to 12-15) weeks 2 to 4.
CONDITIONS: tuple[tuple[int, int, int, int, int, float], ...] = (
    (2, 1, 1, 0, 2, -1.5),
    (3, 3, 0, 1, 1, -2.25),
    (4, 1, 1, 1, 0, 0.5),
)
# Week 5: past every window's last week (the parent and row 3 end in week 4).
CONDITION_PAST_END = (5, 0, 9, 9, 9, 9.0)

# Foods: (name, eatenAt, calories, fat).
FOODS: tuple[tuple[str, int, Any, Any], ...] = (
    ("Oatmeal", MON_1202 + DAY + 12 * HOUR + 30 * MINUTE, 500.4, 20),
    ("Salad", MON_1202 + 3 * DAY + 8 * HOUR + 15 * MINUTE, 250, 10.6),
    ("Pasta", MON_1202 + 9 * DAY + 19 * HOUR, 1000, 40),
)
# Outside the window: the window's end + 1 (Mon 12-16 00:00).
FOOD_PAST_END = ("Cake", WINDOW_END + 1, 999, 99)
# Another owner's food inside week 2.
FOOD_OTHER_OWNER = ("Soup", MON_1202 + 2 * DAY + 12 * HOUR, 777, 77)

# FitbitRecords: (id, days after Mon 12-02, steps, fairly, very).
FITBIT: tuple[tuple[str, int, int, int, int], ...] = (
    ("fr1", 1, 4000, 10, 5),
    ("fr2", 3, 6500, 20, 0),
    ("fr3", 8, 5000, 15, 10),
)
# Outside the window: Mon 12-16, the day after its last.
FITBIT_PAST_END = ("fr4", 14, 9999, 50, 50)
# Another owner's record inside the window.
FITBIT_OTHER_OWNER = ("fr5", 2, 7777, 40, 40)

# PhysicalActivities: (id, date, met, mvpa, fields). MET 3 or more counts as
# MVPA (pageData.js 212-216), so Yoga (MET 2) is read and not counted.
ACTIVITIES: tuple[tuple[str, int, Any, int, dict[str, Any]], ...] = (
    ("act1", MON_1202 + 2 * DAY + 7 * HOUR, 4, 30, {"steps": 3000, "paName": "Walking"}),
    ("act2", MON_1202 + 5 * DAY + 10 * HOUR, 2, 15, {"paName": "Yoga"}),
    ("act3", MON_1202 + 8 * DAY + 18 * HOUR, 3.5, 45, {"paName": "Running"}),
)
# Outside the window: the window's end + 1.
ACTIVITY_PAST_END = ("act4", WINDOW_END + 1, 5, 99, {"steps": 9999, "paName": "Rowing"})

# Weights: (id, createdAt, weight, type). The readers set weightType: 'Manual'
# for a Weight, 'Aria' for a FitbitWeight (its weight in kg, read as kg *
# 2.2046; its fitbitDate the CST day of createdAt).
WEIGHTS: tuple[tuple[str, int, Any, str], ...] = (
    ("w1", MON_1202 + DAY + 7 * HOUR, 198.4, "Weight"),
    ("w2", MON_1202 + 4 * DAY + 7 * HOUR + 30 * MINUTE, 89.5, "FitbitWeight"),
    ("w3", MON_1202 + 10 * DAY + 7 * HOUR, 196, "Weight"),
)
WEIGHT_PAST_END = ("w4", WINDOW_END + 1, 150, "Weight")

# Goals (Goal.fetchObjectForParticipant, the base fetchGoals over the unix
# window): (id, startDate, fields).
GOALS: tuple[tuple[str, int, dict[str, Any]], ...] = (
    ("g1", MON_1202 + 9 * HOUR, {"calories": 1500, "fat": 50, "weight": 190, "activity": "150"}),
    ("g2", MON_1202 + 9 * DAY + 9 * HOUR, {"calories": 1400, "fat": 45, "weight": 188, "activity": "160"}),
)


@pytest.fixture(autouse=True)
def chicago(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "America/Chicago")


@pytest.fixture
def couch() -> tuple[FakeBucket, FakeCluster]:
    return FakeBucket(), FakeCluster()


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
    """An optin participant whose couchId is its own id hex."""
    db["participants"].insert_one({"_id": ObjectId(pid), "couchId": pid, "studyId": ObjectId(OPTIN_ID), **fields})


def seed_settings(cluster: FakeCluster, owner: str) -> None:
    cluster.put(f"settings-{owner}", {"type": "UserSettings", "owner": owner, "createdAt": MON_1125, "startDate": MON_1125})


def seed_condition(bucket: FakeBucket, owner: str, condition: tuple[int, int, int, int, int, float]) -> None:
    week, group, coaching, meals, messages, delta = condition
    bucket.add(
        CONDITION_VIEW,
        [owner, week, MON_1125 + week],
        {
            "week": week,
            "appGroup": group,
            "coaching": coaching,
            "mealReplacements": meals,
            "notificationGroup": messages,
            "weightDelta": delta,
        },
    )


def seed_food(bucket: FakeBucket, owner: str, food: tuple[str, int, Any, Any]) -> None:
    name, eaten_at, calories, fat = food
    bucket.add(USER_FOOD_VIEW, [owner, eaten_at, eaten_at + 1], {"eatenAt": eaten_at, "name": name, "calories": calories, "fat": fat})


def seed_fitbit_record(bucket: FakeBucket, cluster: FakeCluster, owner: str, record: tuple[str, int, int, int, int], days: int = 0) -> None:
    doc_id, day, steps, fairly, very = record
    doc_id = f"{doc_id}-{owner}"
    fitbit_date = ymd(day + days)
    bucket.add(FITBIT_RECORD_VIEW, [owner, fitbit_date, 1], {"fitbitDate": fitbit_date}, id=doc_id)
    cluster.put(
        doc_id,
        {
            "type": "FitbitRecord",
            "owner": owner,
            "fitbitDate": fitbit_date,
            "steps": steps,
            "fairlyActiveMinutes": fairly,
            "veryActiveMinutes": very,
        },
    )


def seed_activity(
    bucket: FakeBucket, cluster: FakeCluster, owner: str, activity: tuple[str, int, Any, int, dict[str, Any]], shift: int = 0
) -> None:
    doc_id, when, met, mvpa, fields = activity
    doc_id = f"{doc_id}-{owner}"
    when += shift
    bucket.add(ACTIVITY_VIEW, [owner, when, when + 1], {"date": when, "mvpa": mvpa, **fields}, id=doc_id)
    cluster.put(doc_id, {"type": "PhysicalActivity", "owner": owner, "date": when, "met": met, "mvpa": mvpa, **fields})


def seed_weight(cluster: FakeCluster, owner: str, weight: tuple[str, int, Any, str]) -> None:
    """A manual Weight or an Aria FitbitWeight.

    A Weight (N1QL_WEIGHTS) has ``createdAtTzOffset`` CST, so its ``ymd`` is
    the CST date; a FitbitWeight (N1QL_FITBIT_WEIGHTS) sits on the CST day of
    ``createdAt``.
    """
    doc_id, created, value, kind = weight
    doc: dict[str, Any] = {"type": kind, "owner": owner, "createdAt": created, "weight": value}
    if kind == "Weight":
        doc["createdAtTzOffset"] = -21600
    else:
        when = datetime.fromtimestamp(created, ZONE)
        doc.update({"fitbitDate": when.date().isoformat(), "date": when.date().isoformat(), "time": when.strftime("%H:%M:%S")})
    cluster.put(f"{doc_id}-{owner}", doc)


def seed_goal(bucket: FakeBucket, cluster: FakeCluster, owner: str, goal: tuple[str, int, dict[str, Any]]) -> None:
    doc_id, start, fields = goal
    doc_id = f"{doc_id}-{owner}"
    bucket.add(GOAL_VIEW, [owner, start, start + 1], {"id": doc_id})
    cluster.put(doc_id, {"type": "Goal", "owner": owner, "startDate": start, **fields})


def seed_optin(db: Any, bucket: FakeBucket, cluster: FakeCluster, *, shift: int = 0) -> None:
    """The optin fixture: O100 over Mon 2019-12-02 to Sun 2019-12-15, golden/README.md.

    ``shift`` moves the foods, Fitbit records and activities (the rows behind
    the weekly totals) by that many seconds (a whole number of days).
    """
    pid = OPTIN_PID
    seed_study_participant(db, pid, participantNumber="O100", startWeight=200)
    seed_settings(cluster, pid)
    for condition in (*CONDITIONS, CONDITION_PAST_END):
        seed_condition(bucket, pid, condition)
    for name, eaten_at, calories, fat in (*FOODS, FOOD_PAST_END):
        seed_food(bucket, pid, (name, eaten_at + shift, calories, fat))
    seed_food(bucket, OPTIN_OTHER_PID, FOOD_OTHER_OWNER)
    for record in (*FITBIT, FITBIT_PAST_END):
        seed_fitbit_record(bucket, cluster, pid, record, shift // DAY)
    seed_fitbit_record(bucket, cluster, OPTIN_OTHER_PID, FITBIT_OTHER_OWNER)
    for activity in (*ACTIVITIES, ACTIVITY_PAST_END):
        seed_activity(bucket, cluster, pid, activity, shift)
    for weight in (*WEIGHTS, WEIGHT_PAST_END):
        seed_weight(cluster, pid, weight)
    for goal in GOALS:
        seed_goal(bucket, cluster, pid, goal)


def seed_optin_empty(db: Any, cluster: FakeCluster) -> None:
    """O101: settings only (no condition, goal, food, record, activity or weight)."""
    seed_study_participant(db, OPTIN_EMPTY_PID, participantNumber="O101")
    seed_settings(cluster, OPTIN_EMPTY_PID)


def seed_optin_runin(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """O102: settings and a week 2 Run In condition (``appGroup`` 0)."""
    seed_study_participant(db, OPTIN_RUNIN_PID, participantNumber="O102", startWeight=180)
    seed_settings(cluster, OPTIN_RUNIN_PID)
    seed_condition(bucket, OPTIN_RUNIN_PID, (2, 0, 0, 0, 1, -0.5))


# --------------------------------------------------------------------------- #
# Registry (D-26)
# --------------------------------------------------------------------------- #

PAGE_IDS = ["weekly", "dailySummary", "dailyNutrition", "dailyActivity"]


def test_controller_for_gives_the_mpower2_study_the_optin_controller() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.optin import OptinPageController

    controller = registry.controller_for(OPTIN_ID)

    assert ("optin", "mPower2Id") in registry.STUDY_KEYS
    assert registry.PORTED["optin"] is OptinPageController
    assert type(controller) is OptinPageController
    assert controller.study_id == OPTIN_ID
    assert controller.namespace == "op"
    assert controller.rel_href == "/rels/optin/rel"
    # opPageData.js 19-23: pageIDs in frame's order.
    assert list(controller.page_data_cls({}).page_ids) == PAGE_IDS
    # pageController.js pages() 107-122 over OPPageData's pageIDs, from frame's code.
    assert controller.pages() == golden("pages_links_optin.json")


def test_a_study_on_the_legacy_mpower_key_gets_the_base_controller() -> None:
    # T-11-74: forStudy (pageController.js 27-80) compares /studyID/optin,
    # which config.js maps to mPower2Id; /studyID/mPower (mPowerId) has no
    # branch, so that study gets the base controller.
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.controller import PageController

    assert LEGACY_MPOWER_ID != OPTIN_ID
    controller = registry.controller_for(LEGACY_MPOWER_ID)

    assert type(controller) is PageController
    assert controller.namespace == "default"


# --------------------------------------------------------------------------- #
# weekly (the tracer)
# --------------------------------------------------------------------------- #


def test_optin_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_optin(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={OPTIN_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("optin_weekly.json")


def _week_cells(start: int, end: int) -> dict[str, Any]:
    """A weekly row's totals from the seed constants, without the port.

    opPageData.js 30-36 (calories) and 93-99 (fat), ``parseInt`` of the sums;
    pageData.js 206-223 (Fitbit fairly + very plus the MET >= 3 activities).
    """
    first, last = datetime.fromtimestamp(start, ZONE).date(), datetime.fromtimestamp(end, ZONE).date()
    foods = [(cal, fat) for _, when, cal, fat in FOODS if start <= when <= end]
    records = [(fairly, very) for _, days, _, fairly, very in FITBIT if first <= DAY_1202 + timedelta(days=days) <= last]
    activities = [mvpa for _, when, met, mvpa, _ in ACTIVITIES if start <= when <= end and met >= 3]
    return {
        "calories": int(sum(cal for cal, _ in foods)),
        "fat": int(sum(fat for _, fat in foods)),
        "mvpa": sum(f + v for f, v in records) + sum(activities),
    }


def test_optin_weekly_golden_covers_the_seeded_window() -> None:
    # 1. Every row behind the golden's totals lies inside the page's window,
    #    and the rows that must not count lie outside it (exactly one past the
    #    end, or another owner's); the week 5 condition is past every window's
    #    last week.
    for _, when, _, _ in FOODS:
        assert WINDOW_START <= when <= WINDOW_END
    for _, days, *_ in FITBIT:
        assert 0 <= days <= 13
    for _, when, *_ in ACTIVITIES:
        assert WINDOW_START <= when <= WINDOW_END
    assert FOOD_PAST_END[1] == WINDOW_END + 1
    assert FITBIT_PAST_END[1] == 14
    assert ACTIVITY_PAST_END[1] == WINDOW_END + 1
    assert WINDOW_START <= FOOD_OTHER_OWNER[1] <= WINDOW_END
    assert 0 <= FITBIT_OTHER_OWNER[1] <= 13
    assert CONDITION_PAST_END[0] == max(week for week, *_ in CONDITIONS) + 1
    # 2. Each iso-week row holds seeded rows, and the golden's cells are their
    #    values: non-zero numbers only those rows can produce. The condition
    #    cells are each row's: weeks 2-3 and 3-4 (the first's week and weight
    #    delta, the last's coaching, meal replacements and messages).
    rows = golden("optin_weekly.json")[1]["content"][1:]
    assert len(rows) == len(WEEK_BOUNDS)
    by_week = {c[0]: c for c in CONDITIONS}
    for row, (start, end), (first, last) in zip(rows, WEEK_BOUNDS, ((2, 3), (3, 4)), strict=True):
        cells = _week_cells(start, end)
        assert cells["calories"] > 0 and cells["fat"] > 0 and cells["mvpa"] > 0, cells
        week, _range, calories, fat, delta, mvpa, coaching, meals, messages = row["content"]
        assert (calories, fat, mvpa) == (cells["calories"], cells["fat"], cells["mvpa"])
        assert (week, delta) == (first, by_week[first][5])
        assert (coaching, meals, messages) == by_week[last][2:5]
    # 3. Every seeded row counts somewhere: the two weeks together hold all of them.
    assert sum(_week_cells(*w)["mvpa"] for w in WEEK_BOUNDS) == sum(f + v for *_, f, v in FITBIT) + sum(
        m for _, _, met, m, _ in ACTIVITIES if met >= 3
    )
    assert sum(_week_cells(*w)["calories"] for w in WEEK_BOUNDS) == int(500.4 + 250) + 1000


def test_optin_weekly_with_the_seed_moved_out_of_the_window_differs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # The same foods, records and activities two weeks later: none is in the
    # window, so calories, fat and PA minutes are 0 and the body is not the golden.
    bucket, cluster = couch
    seed_optin(frame_db, bucket, cluster, shift=14 * DAY)

    resp = get_page(client, frame_seed, "weekly", f"owner={OPTIN_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body != golden("optin_weekly.json")
    rows = body[1]["content"][1:]
    assert len(rows) == 2
    for row in rows:
        _week, _range, calories, fat, _delta, mvpa, *_ = row["content"]
        assert (calories, fat, mvpa) == (0, 0, 0)


def test_optin_weekly_with_no_data_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_optin_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={OPTIN_EMPTY_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("optin_weekly_empty.json")


# --------------------------------------------------------------------------- #
# Getters (frame's code, generate_goldens.js section 13)
# --------------------------------------------------------------------------- #

# generate_goldens.js section 13's opCases, as Python values.
_GETTER_CASES: dict[str, dict[str, Any]] = {
    "empty": {"conditions": [], "foods": [], "weights": []},
    "runIn": {
        "conditions": [
            {"week": 2, "appGroup": 0, "coaching": 0, "mealReplacements": 0, "notificationGroup": 1, "weightDelta": -1.5}
        ],
        "foods": [{"calories": 500.4, "fat": 20}, {"calories": 250, "fat": 10.6}],
        "weights": [{"weight": 180.2, "weightType": "Manual"}, {"weight": 179.6, "weightType": "Aria"}],
    },
    "app": {
        "conditions": [
            {"week": 2, "appGroup": 3, "weightDelta": 2},
            {"week": 3, "appGroup": 1, "coaching": 1, "mealReplacements": 1, "notificationGroup": 2},
        ],
        "foods": [{"calories": "12", "fat": 1}],
        "weights": [{"weight": 181}],
    },
    "noApp": {"conditions": [{"appGroup": 3}, {"week": 4, "appGroup": 2}], "foods": [{"name": "no numbers"}], "weights": [{}]},
    "noGroup": {"conditions": [{"week": 6, "appGroup": "1"}], "foods": [], "weights": [{"weight": 0, "weightType": ""}]},
    "nullCondition": {"conditions": [None], "foods": [], "weights": []},
}
UNDEFINED = "<undefined>"


def _show(value: Any) -> Any:
    from openwellness_api.compat.shared.joi import MISSING

    return UNDEFINED if value is MISSING else value


def _attempt(call: Any) -> Any:
    try:
        return call()
    except TypeError:
        return {"error": "TypeError"}


def test_optin_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.optin import OptinPageData

    cases = golden("optin_getters.json")
    assert set(_GETTER_CASES) | {"unsetConditions"} == set(cases)
    for name, values in _GETTER_CASES.items():
        data = OptinPageData({})
        for field, value in values.items():
            setattr(data, field, value)
        got = {
            "calories": data.calories,
            "fat": data.fat,
            "week": _attempt(lambda data=data: data.week),
            "condition": data.condition,
            "group": _show(data.group),
            "weight": _show(data.weight),
            "weightType": _show(data.weight_type),
            "coaching": _show(data.coaching),
            "mealReplacements": _show(data.meal_replacements),
            "notificationGroup": _show(data.notification_group),
            "weightDelta": _show(data.weight_delta),
        }
        assert js_json(got) == cases[name], name
    # this.conditions.slice(-1).pop() before any condition is fetched throws
    # (evo's latestCondition answers null).
    unset = OptinPageData({})
    got = {
        name: _attempt(lambda name=name: getattr(unset, name))
        for name in ("condition", "group", "coaching", "meal_replacements", "notification_group")
    }
    assert js_json(dict(zip(cases["unsetConditions"], got.values(), strict=True))) == cases["unsetConditions"]


# --------------------------------------------------------------------------- #
# The daily pages
# --------------------------------------------------------------------------- #

DAILY_PAGE_IDS = ["dailySummary", "dailyNutrition", "dailyActivity"]


@pytest.mark.parametrize("page_id", DAILY_PAGE_IDS)
def test_optin_daily_pages_answer_frames_body(
    page_id: str, client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_optin(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={OPTIN_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"optin_{page_id}.json")


@pytest.mark.parametrize("page_id", DAILY_PAGE_IDS)
def test_optin_daily_pages_with_no_data_answer_frames_empty_body(
    page_id: str, client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_optin_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={OPTIN_EMPTY_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"optin_{page_id}_empty.json")


def test_optin_daily_summary_for_a_run_in_condition_has_no_goals_table(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # opPageView.js 56-81: group 0 (Run In) drops the goals table.
    bucket, cluster = couch
    seed_optin_runin(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "dailySummary", f"owner={OPTIN_RUNIN_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body == golden("optin_dailySummary_runin.json")
    assert [item["title"] for item in body if item["type"] == "Table"][1:] == [
        "Week 2 - Day by Day Nutrition Summary",
        "Week 2 - Day by Day Activity Summary",
    ]


def test_optin_daily_pages_have_optins_three_tabs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # opPageView.js 440-455: Summary, Nutrition, Activity.
    bucket, cluster = couch
    seed_optin(frame_db, bucket, cluster)

    body = get_page(client, frame_seed, "dailyActivity", f"owner={OPTIN_PID}&{WEEK_1}").json()

    assert [item["title"] for item in body[1:4]] == ["Summary", "Nutrition", "Activity"]
    assert body[3]["_links"][0]["rel"] == "self"


# --------------------------------------------------------------------------- #
# Reads and D-12
# --------------------------------------------------------------------------- #


def test_optin_holds_no_n1ql_constant_and_the_pages_statements_are_distinct() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    pages = "openwellness_api.compat.coachapp.pages"
    collected = [(module, name, text) for module, name, text in n1ql_explain.collect() if module.startswith(pages)]

    # optin's reads are all base readers (11-19, 11-20).
    assert [name for mod, name, _ in collected if mod == f"{pages}.studies.optin"] == []
    texts = [text for _, _, text in collected]
    assert len(set(texts)) == len(texts)


@pytest.mark.parametrize("page_id", ["info", "participants", "dailySmoking"])
def test_optin_answers_an_unknown_page_id_with_the_empty_content(
    page_id: str, client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # opPageData.js 208-216 and opPageView.js 26-32: no fetch, no content.
    bucket, cluster = couch
    seed_optin(frame_db, bucket, cluster)
    view_calls, query_calls = len(bucket.calls), len(cluster.calls)

    resp = get_page(client, frame_seed, page_id, f"owner={OPTIN_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.json() == []
    assert (len(bucket.calls), len(cluster.calls)) == (view_calls, query_calls)


@pytest.mark.parametrize("page_id", PAGE_IDS)
def test_optin_a_failing_goal_read_is_d12s_400_with_one_line(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    # Every optin page reads goals (the weekly page in each row).
    bucket, cluster = couch
    seed_optin(frame_db, bucket, cluster)
    bucket.fail = GOAL_VIEW

    resp = get_page(client, frame_seed, page_id, f"owner={OPTIN_PID}&{WEEK_1}")

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={OPTIN_ID}"
    ]
    assert "view engine down" not in resp.text
    for record in capture.records:
        assert "view engine down" not in record.getMessage()


@pytest.mark.parametrize(
    ("page_id", "query", "step", "error"),
    [
        # Object.prototype names validate, then this[f]() throws TypeError.
        ("constructor", f"owner={OPTIN_PID}&{WEEK_1}", "page_data", "TypeError"),
        # _validateInputFor (195-206): no owner.
        ("weekly", f"studyId={OPTIN_ID}&{WEEK_1}", "page_data", "PageInputError"),
        # opPageView.js 346-348 reads participant.participantNumber of a missing
        # participant (studyId given: the route finds no participant to take it from).
        ("weekly", f"studyId={OPTIN_ID}&owner={OPTIN_NO_PARTICIPANT_PID}&{TWO_WEEKS}", "page_view", "TypeError"),
        ("dailyNutrition", f"studyId={OPTIN_ID}&owner={OPTIN_NO_PARTICIPANT_PID}&{WEEK_1}", "page_view", "TypeError"),
    ],
)
def test_optin_page_errors_are_d12s_400(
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
    seed_optin(frame_db, bucket, cluster)
    seed_settings(cluster, OPTIN_NO_PARTICIPANT_PID)

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step={step} error={error} record={OPTIN_ID}"
    ]


def test_optin_page_reads_only_read(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # R3 is a read batch: every statement an optin page issues is a SELECT,
    # and the Mongo collections are unchanged (the auth session aside).
    bucket, cluster = couch
    seed_optin(frame_db, bucket, cluster)
    headers = {"Authorization": frame_seed.root_session()}
    before = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}

    for page_id in PAGE_IDS:
        query = TWO_WEEKS if page_id == "weekly" else WEEK_1
        resp = client.get(f"/api/pages/{page_id}?owner={OPTIN_PID}&{query}", headers=headers)
        assert resp.status_code == 200, page_id

    assert cluster.calls
    assert all(statement.lstrip().upper().startswith("SELECT") for statement, _ in cluster.calls)
    after = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}
    assert {k: v for k, v in after.items() if k != "sessions"} == {k: v for k, v in before.items() if k != "sessions"}


def test_optin_has_a_golden_for_each_page_id() -> None:
    from openwellness_api.compat.coachapp.pages.studies.optin import OptinPageData

    page_ids = list(OptinPageData({}).page_ids)
    named = {path.stem.removeprefix("optin_") for path in GOLDEN.glob("optin_*.json")}
    variants = {name for name in named if name.endswith(("_empty", "_runin"))} | {"getters"}
    assert sorted(named - variants) == sorted(page_ids)
    assert len(named - variants) == len(page_ids) == 4
