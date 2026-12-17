"""D-26 overflow: the fitForTreatment study page controller (11-22).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/fitForTreatment/``
(``fitForTreatmentPageController.js``, ``fitForTreatmentPageData.js``,
``fitForTreatmentPageView.js``) over the base classes.

Every page id answers frame's body, proven by one golden per page id
(``golden/fitForTreatment_<pageId>.json``) plus ``_empty`` variants. The page
goldens are derived from the fixtures below; ``golden/README.md`` derives
each one with line citations. ``pages_links_fitForTreatment.json`` and
``fitForTreatment_getters.json`` come from frame's own code, run by
``golden/generate_goldens.js`` section 10.

Two goldens are tied to their seeded windows (the review note on the pages
PR): ``participants`` (the first page id, the last 21 days before the fixed
clock) and ``weekly`` (two iso weeks). For each, the rows behind the cells
lie inside the window, the cells equal the seed's totals (all non-zero), and
the same seed moved out of the window renders a different body.

The process zone is America/Chicago (CST, UTC-6); the fixed clock is
2026-12-04 12:00 UTC (Fri 06:00 CST).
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
from fastapi.testclient import TestClient

from openwellness_api.compat.shared.errors import compat_logger
from tests.compat.conftest import FrameSeed, fixed_clock
from tests.compat.pages.conftest import STUDY_KEYS_ENV
from tests.compat.pages.fake_couch import FakeBucket, FakeCluster
from tests.compat.pages.test_pages_slot1 import seed_activity
from tests.compat.pages.test_pages_slot2 import (
    js_json,
    seed_fitbit_record,
    seed_fttm_condition,
    seed_goal,
    seed_google,
    seed_settings,
    seed_study_participant,
)
from tests.compat.pages.test_pages_slot3 import seed_coach_and_user, seed_survey

GOLDEN = Path(__file__).parent / "golden"
FFT_ID = STUDY_KEYS_ENV["f4TreatmentId"]
UOFK_ID = STUDY_KEYS_ENV["uOfKId"]
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)
SECRET = "secret fit for treatment failure text"
ZONE = ZoneInfo("America/Chicago")

# The participants' Mongo ids; each one's couchId is the same hex.
FFT_PID = "5dd0c0ffee0000000000e001"  # T100, the 2019 pages
FFT_EMPTY_PID = "5dd0c0ffee0000000000e002"  # T101, settings only
FFT_NO_PARTICIPANT_PID = "5dd0c0ffee0000000000e003"  # settings, no participant
ROSTER_PID = "5dd0c0ffee0000000000e004"  # T200, the participants page
ROSTER_NEW_PID = "5dd0c0ffee0000000000e005"  # T201, started this week
ROSTER_NO_SETTINGS_PID = "5dd0c0ffee0000000000e006"  # T202, no settings
OTHER_STUDY_PID = "5dd0c0ffee0000000000e009"  # X900, a uOfK participant

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the intervention start
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
DAY = 86400
HOUR = 3600

WEEK_1 = "startDate=2019-12-02&endDate=2019-12-08"
TWO_WEEKS = "startDate=2019-12-02&endDate=2019-12-15"
# The weekly rows: Mon 12-02 00:00 to Sun 12-08 23:59:59 and Mon 12-09 to Sun 12-15.
WEEK_BOUNDS = ((MON_1202, MON_1202 + 7 * DAY - 1), (MON_1202 + 7 * DAY, MON_1202 + 14 * DAY - 1))

# --- the 2019 pages (weekly, dailySummary, info): T100 ----------------------

# Conditions (raw rows, createdAt descending): c2 is newer, so the LAST row,
# c1, is latestCondition.
CONDITIONS = (
    ("c1", MON_1125 + HOUR, {"appGroup": 1, "coaching": True, "hasEmr": False, "hasPartner": 1}),
    ("c2", MON_1202 + HOUR, {"appGroup": 0, "coaching": False, "hasEmr": True, "hasPartner": False}),
)
# Goals (base fetchGoals: keyed by local start date), each at 09:00.
GOALS = (("g1", 0, 5000), ("g2", 1, 5500), ("g3", 3, 6000), ("g4", 8, 4000))
GOAL_PAST_END = ("g5", 14, 1)
# FitbitRecords: (id, days after Mon 12-02, steps, fairly, very).
FITBIT = (("fr1", 0, 5200, 10, 5), ("fr2", 1, 3000, 0, 0), ("fr3", 3, 6100, 20, 10), ("fr4", 8, 4500, 5, 5))
FITBIT_PAST_END = ("fr5", 14, 9999, 50, 50)
# PhysicalActivities: (id, date, met, mvpa, steps). MET 3 or more is MVPA.
ACTIVITIES = (
    ("act1", MON_1202 + 2 * DAY + 7 * HOUR, 4, 30, 2500),
    ("act2", MON_1202 + DAY + 18 * HOUR, 2, 15, 2500),
    ("act3", MON_1202 + 9 * DAY + 18 * HOUR, 2, 10, 800),
)
ACTIVITY_PAST_END = ("act4", MON_1202 + 14 * DAY, 5, 50, 7777)
# SurveyResults: (id, days after Mon 12-02, symptomRating, goalWasMet, goalType, calculatedSteps).
SURVEYS = (("sr1", 0, 2, True, 2, 4800), ("sr2", 3, 4, False, 1, 5500), ("sr3", 8, 5, False, 4, 4100))
SURVEY_PAST_END = ("sr4", 14, 1, True, 1, 1)

# --- the participants page: the last 21 days before the fixed clock --------

NOW = 1796385600  # Fri 2026-12-04 06:00 CST, the fixed clock
PAST = NOW - 21 * DAY  # Fri 2026-11-13 06:00 CST: Moment(today).subtract(21, 'days')
ROSTER_START = 1794204000  # Mon 2026-11-09 00:00 CST
ROSTER_NEW_START = 1796018400  # Mon 2026-11-30 00:00 CST, this iso week
# FitbitRecords by date (the read is fitbitDate 2026-11-13 to 2026-12-04).
ROSTER_FITBIT = (("rf1", "2026-11-13", 5000), ("rf2", "2026-11-20", 4000), ("rf3", "2026-12-04", 6000))
ROSTER_FITBIT_OUTSIDE = (("rf0", "2026-11-12", 9000), ("rf4", "2026-12-05", 7777))
# PhysicalActivities (the read is unix(past) to unix(today)): (id, date, met, steps).
ROSTER_ACTIVITIES = (("ra2", PAST, 2, 1200), ("ra3", NOW - HOUR, 4, 1500))
ROSTER_ACTIVITIES_OUTSIDE = (("ra1", PAST - 1, 4, 3333), ("ra4", NOW + 1, 4, 4444))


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


# --------------------------------------------------------------------------- #
# Seeds
# --------------------------------------------------------------------------- #


def ymd(days: int) -> str:
    """The ``YYYY-MM-DD`` ``days`` after Mon 2019-12-02."""
    return (date(2019, 12, 2) + timedelta(days=days)).isoformat()


def seed_fft(db: Any, bucket: FakeBucket, cluster: FakeCluster, *, shift_days: int = 0) -> None:
    """The 2019 fixture: T100 over Mon 2019-12-02 to Sun 2019-12-15, golden/README.md.

    ``shift_days`` moves the goals, Fitbit records, activities and surveys
    (the rows behind the weekly cells) by that many days.
    """
    shift = shift_days * DAY
    coach, user = seed_coach_and_user(db, FFT_PID, "Lexington")
    seed_study_participant(
        db, FFT_PID, FFT_ID, participantNumber="T100", assignedCoachId=coach, userId=user, isDropped=False
    )
    seed_google(db, FFT_PID)
    seed_settings(cluster, FFT_PID)
    for doc_id, created, values in CONDITIONS:
        seed_fttm_condition(cluster, FFT_PID, f"{doc_id}-{FFT_PID}", created, **values)
    for doc_id, days, steps in (*GOALS, GOAL_PAST_END):
        seed_goal(bucket, cluster, FFT_PID, f"{doc_id}-{FFT_PID}", MON_1202 + days * DAY + 9 * HOUR + shift, steps=steps)
    for doc_id, days, steps, fairly, very in (*FITBIT, FITBIT_PAST_END):
        seed_fitbit_record(
            bucket, cluster, FFT_PID, f"{doc_id}-{FFT_PID}", ymd(days + shift_days),
            steps=steps, fairlyActiveMinutes=fairly, veryActiveMinutes=very,
        )
    for doc_id, when, met, mvpa, steps in (*ACTIVITIES, ACTIVITY_PAST_END):
        seed_activity(bucket, cluster, FFT_PID, f"{doc_id}-{FFT_PID}", when + shift, met, mvpa=mvpa, steps=steps)
    for doc_id, days, rating, met, goal_type, calculated in (*SURVEYS, SURVEY_PAST_END):
        seed_survey(
            cluster, FFT_PID, f"{doc_id}-{FFT_PID}", ymd(days + shift_days), MON_1202 + days * DAY + 20 * HOUR + shift,
            symptomRating=rating, goalWasMet=met, goalType=goal_type, calculatedSteps=calculated,
        )


def seed_fft_empty(db: Any, cluster: FakeCluster) -> None:
    """T101: settings only (no coach, user, condition, goal, record, activity or survey)."""
    seed_study_participant(db, FFT_EMPTY_PID, FFT_ID, participantNumber="T101")
    seed_settings(cluster, FFT_EMPTY_PID)


def seed_other_study(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """X900, a uOfK participant with a record today: never on fitForTreatment's list."""
    seed_study_participant(db, OTHER_STUDY_PID, UOFK_ID, participantNumber="X900")
    seed_settings(cluster, OTHER_STUDY_PID, ROSTER_START)
    seed_fitbit_record(bucket, cluster, OTHER_STUDY_PID, f"rf-{OTHER_STUDY_PID}", "2026-12-04", steps=8888)


def seed_roster(db: Any, bucket: FakeBucket, cluster: FakeCluster, *, shift_days: int = 0) -> None:
    """The participants page: T200 (21 days of data) and T201 (started this week, none), golden/README.md.

    ``shift_days`` moves T200's Fitbit records and activities by that many days.
    """
    shift = shift_days * DAY
    coach, user = seed_coach_and_user(db, ROSTER_PID, "Lexington")
    seed_study_participant(
        db, ROSTER_PID, FFT_ID, participantNumber="T200", assignedCoachId=coach, userId=user, isDropped=False
    )
    seed_google(db, ROSTER_PID)
    seed_settings(cluster, ROSTER_PID, ROSTER_START)
    seed_fttm_condition(cluster, ROSTER_PID, f"c1-{ROSTER_PID}", ROSTER_START + HOUR, appGroup=1)
    for doc_id, day, steps in (*ROSTER_FITBIT, *ROSTER_FITBIT_OUTSIDE):
        moved = (date.fromisoformat(day) + timedelta(days=shift_days)).isoformat()
        seed_fitbit_record(bucket, cluster, ROSTER_PID, f"{doc_id}-{ROSTER_PID}", moved, steps=steps)
    for doc_id, when, met, steps in (*ROSTER_ACTIVITIES, *ROSTER_ACTIVITIES_OUTSIDE):
        seed_activity(bucket, cluster, ROSTER_PID, f"{doc_id}-{ROSTER_PID}", when + shift, met, mvpa=10, steps=steps)
    seed_study_participant(db, ROSTER_NEW_PID, FFT_ID, participantNumber="T201", isDropped=True)
    seed_settings(cluster, ROSTER_NEW_PID, ROSTER_NEW_START)


# --------------------------------------------------------------------------- #
# Registry (D-26)
# --------------------------------------------------------------------------- #


def test_controller_for_gives_fit_for_treatment_its_controller_and_frames_links() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.fit_for_treatment import FitForTreatmentPageController

    controller = registry.controller_for(FFT_ID)

    assert registry.PORTED["fitForTreatment"] is FitForTreatmentPageController
    assert type(controller) is FitForTreatmentPageController
    assert controller.study_id == FFT_ID
    assert controller.namespace == "fitForTreatment"
    assert controller.rel_href == "/rels/fitForTreatment/rel"
    # fitForTreatmentPageData.js 35-38: pageIDs in frame's order.
    assert list(controller.page_data_cls({}).page_ids) == ["participants", "weekly", "dailySummary", "info"]
    # pageController.js pages() 107-122, from frame's code.
    assert controller.pages() == golden("pages_links_fitForTreatment.json")


def test_one_golden_per_page_id() -> None:
    from openwellness_api.compat.coachapp.pages import registry

    page_ids = list(registry.PORTED["fitForTreatment"].page_data_cls({}).page_ids)
    names = {path.stem for path in GOLDEN.glob("fitForTreatment_*.json")}
    page_goldens = {name for name in names if name[len("fitForTreatment_") :] in page_ids}
    without_empty = [name for name in names if not name.endswith("_empty") and name != "fitForTreatment_getters"]

    assert page_goldens == {f"fitForTreatment_{page_id}" for page_id in page_ids}
    assert len(without_empty) == len(page_ids)


# --------------------------------------------------------------------------- #
# participants (the first page id)
# --------------------------------------------------------------------------- #


def test_fit_for_treatment_participants_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_roster(frame_db, bucket, cluster)
    seed_other_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={FFT_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("fitForTreatment_participants.json")


def test_fit_for_treatment_participants_lists_only_the_requested_study(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # T-11-69: another study's participant (X900, uOfK) is never listed.
    bucket, cluster = couch
    seed_roster(frame_db, bucket, cluster)
    seed_other_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={FFT_ID}")

    assert resp.status_code == 200, resp.text
    numbers = [row["content"][0] for row in resp.json()[0]["content"][1:]]
    assert numbers == ["T200", "T201"]
    assert OTHER_STUDY_PID not in resp.text
    assert "X900" not in resp.text


def test_fit_for_treatment_participants_for_a_study_with_none_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_other_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={FFT_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("fitForTreatment_participants_empty.json")


def _roster_cells() -> dict[str, Any]:
    """T200's 21-day cells from the seed constants (fitForTreatmentPageData.js 62-107, 585-597)."""
    today = datetime.fromtimestamp(NOW, ZONE).date().isoformat()
    first = datetime.fromtimestamp(PAST, ZONE).date().isoformat()
    records = [(day, steps) for _, day, steps in ROSTER_FITBIT if first <= day <= today]
    activities = [(when, steps) for _, when, _, steps in ROSTER_ACTIVITIES if PAST <= when <= NOW]
    todays = sum(steps for day, steps in records if day == today) + sum(
        steps for when, steps in activities if datetime.fromtimestamp(when, ZONE).date().isoformat() == today
    )
    every = [steps for _, steps in records] + [steps for _, steps in activities]
    proportion = sum(1 for steps in every if steps >= 5000)
    return {
        "todays": todays,
        "average": f"{sum(every) / 21:.2f}",
        "proportion": proportion,
        "share": f"{proportion} of 21 : {proportion / 21:.2f}%",
    }


def test_fit_for_treatment_participants_golden_covers_the_seeded_window() -> None:
    # 1. Every row behind T200's cells lies inside the 21-day window; the
    #    rows that must not count lie just outside it.
    today = datetime.fromtimestamp(NOW, ZONE).date().isoformat()
    first = datetime.fromtimestamp(PAST, ZONE).date().isoformat()
    assert (first, today) == ("2026-11-13", "2026-12-04")
    assert int(fixed_clock().timestamp()) == NOW
    for _, day, _ in ROSTER_FITBIT:
        assert first <= day <= today
    assert [day for _, day, _ in ROSTER_FITBIT_OUTSIDE] == ["2026-11-12", "2026-12-05"]
    for _, when, _, _ in ROSTER_ACTIVITIES:
        assert PAST <= when <= NOW
    assert [when for _, when, _, _ in ROSTER_ACTIVITIES_OUTSIDE] == [PAST - 1, NOW + 1]
    # 2. The golden's cells are those rows' totals, all non-zero.
    cells = _roster_cells()
    assert cells["todays"] > 0 and cells["proportion"] > 0 and float(cells["average"]) > 0
    row = golden("fitForTreatment_participants.json")[0]["content"][1]["content"]
    _number, _coach, _week, _inactive, todays, average, share, _status = row
    assert (todays, average, share) == (cells["todays"], cells["average"], cells["share"])


def test_fit_for_treatment_participants_with_the_seed_moved_out_of_the_window_differs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # T200's records and activities 30 days earlier: none is in the window.
    bucket, cluster = couch
    seed_roster(frame_db, bucket, cluster, shift_days=-30)

    resp = get_page(client, frame_seed, "participants", f"studyId={FFT_ID}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body != golden("fitForTreatment_participants.json")
    row = body[0]["content"][1]["content"]
    assert row[0] == "T200"
    assert row[4:7] == ["-", 0, "0 of 21 : 0.00%"]


# --------------------------------------------------------------------------- #
# weekly
# --------------------------------------------------------------------------- #


def test_fit_for_treatment_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_fft(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={FFT_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("fitForTreatment_weekly.json")


def _week_cells(start: int, end: int) -> dict[str, Any]:
    """A weekly row's cells from the seed constants (fitForTreatmentPageData.js 145-269)."""
    first = datetime.fromtimestamp(start, ZONE).date()
    days = [(first + timedelta(days=n)).isoformat() for n in range(7)]
    goals = {ymd(day): steps for _, day, steps in GOALS if ymd(day) in days}
    records = [(ymd(day), steps, fairly + very) for _, day, steps, fairly, very in FITBIT if ymd(day) in days]
    activities = [
        (datetime.fromtimestamp(when, ZONE).date().isoformat(), met, mvpa, steps)
        for _, when, met, mvpa, steps in ACTIVITIES
        if start <= when <= end
    ]
    combined: dict[str, int] = {day: steps for day, steps, _ in records}
    for day, _, _, steps in activities:
        combined[day] = combined.get(day, 0) + steps
    met_days = sum(1 for day, goal in goals.items() if combined.get(day, 0) and combined[day] >= goal)
    step_days = len(combined)
    total = sum(steps for _, steps, _ in records) + sum(steps for *_, steps in activities)
    ratings = [rating for _, day, rating, *_ in SURVEYS if ymd(day) in days]
    return {
        "days_goal_met": met_days,
        "mvpa": sum(minutes for *_, minutes in records) + sum(mvpa for _, met, mvpa, _ in activities if met >= 3),
        "average_daily_steps": f"{round(total / min(step_days, 7))} over {min(step_days, 7)} days",
        "average_symptom_rating": f"{sum(ratings) / len(ratings):.2f}",
    }


def test_fit_for_treatment_weekly_golden_covers_the_seeded_window() -> None:
    # 1. The rows behind the cells lie inside the window; the out-of-window
    #    rows lie at its end + 1.
    for _, days, *_ in (*GOALS, *FITBIT, *SURVEYS):
        assert 0 <= days <= 13
    for _, when, *_ in ACTIVITIES:
        assert WEEK_BOUNDS[0][0] <= when <= WEEK_BOUNDS[1][1]
    assert (GOAL_PAST_END[1], FITBIT_PAST_END[1], SURVEY_PAST_END[1]) == (14, 14, 14)
    assert ACTIVITY_PAST_END[1] == WEEK_BOUNDS[1][1] + 1
    # 2. Each week row's cells are the totals of the seeded rows in that
    #    week, all non-zero.
    rows = golden("fitForTreatment_weekly.json")[1]["content"][1:]
    assert len(rows) == len(WEEK_BOUNDS)
    for row, (start, end) in zip(rows, WEEK_BOUNDS, strict=True):
        cells = _week_cells(start, end)
        assert cells["days_goal_met"] > 0 and cells["mvpa"] > 0
        assert not cells["average_daily_steps"].startswith("0 ")
        assert cells["average_symptom_rating"] != "0.00"
        _week, _range, days_goal_met, mvpa, average_daily_steps, average_symptom_rating = row["content"]
        assert (days_goal_met, mvpa, average_daily_steps, average_symptom_rating) == (
            cells["days_goal_met"],
            cells["mvpa"],
            cells["average_daily_steps"],
            cells["average_symptom_rating"],
        )


def test_fit_for_treatment_weekly_with_the_seed_moved_out_of_the_window_differs(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_fft(frame_db, bucket, cluster, shift_days=14)

    resp = get_page(client, frame_seed, "weekly", f"owner={FFT_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body != golden("fitForTreatment_weekly.json")
    for row in body[1]["content"][1:]:
        _week, _range, days_goal_met, mvpa, average_daily_steps, average_symptom_rating = row["content"]
        assert (days_goal_met, mvpa, average_daily_steps, average_symptom_rating) == (0, 0, "0 over 0 days", "0.0")


# --------------------------------------------------------------------------- #
# dailySummary and info
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("page_id", ["dailySummary", "info"])
def test_fit_for_treatment_pages_answer_frames_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    bucket, cluster = couch
    seed_fft(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={FFT_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"fitForTreatment_{page_id}.json")


@pytest.mark.parametrize(("page_id", "query"), [("weekly", TWO_WEEKS), ("dailySummary", WEEK_1)])
def test_fit_for_treatment_pages_with_no_data_answer_frames_empty_body(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    _, cluster = couch
    seed_fft_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={FFT_EMPTY_PID}&{query}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"fitForTreatment_{page_id}_empty.json")


def test_fit_for_treatment_daily_rows_count_manual_steps_on_their_own_day(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # Moment.unix(act.date) (195, 226): act2 (Tue 12-03 18:00, 2500 steps)
    # joins fr2's 3000 on 12-03 and meets that day's 5500 goal, which
    # fitForSurgery's Moment(act.date) (milliseconds) never does.
    bucket, cluster = couch
    seed_fft(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "dailySummary", f"owner={FFT_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    rows = {row["content"][0]: row["content"] for row in resp.json()[1]["content"][1:]}
    _date, _selected, _type, goal_met, goal, total, fitbit, manual, _based, _rating = rows["2019-12-03"]
    assert (goal_met, goal, total, fitbit, manual) == ("Y", 5500, 5500, 3000, 2500)


# --------------------------------------------------------------------------- #
# Getters (frame's code, generate_goldens.js section 10)
# --------------------------------------------------------------------------- #

_DAY = "2019-12-02"
_DAYS = [_DAY, "2019-12-04", "2019-12-05", "2019-12-09"]
_GETTER_CASES: dict[str, dict[str, Any]] = {
    "empty": {"conditions": [], "fitbit_records": [], "activities": [], "goals": {}, "survey_results": {}},
    "full": {
        "conditions": [
            {"spring": {"appGroup": 0, "coaching": False, "hasEmr": True, "hasPartner": False}, "id": "c2"},
            {"spring": {"appGroup": 1, "coaching": True, "hasEmr": 0, "hasPartner": "yes"}, "id": "c1"},
        ],
        "participant": {"isDropped": True},
        "user": {"location": "Lexington"},
        "fitbit_records": [
            {"fitbitDate": "2019-12-02", "steps": 5200, "fairlyActiveMinutes": 10, "veryActiveMinutes": 5},
            {"fitbitDate": "2019-12-03", "steps": 4999, "fairlyActiveMinutes": 0, "veryActiveMinutes": 0},
            {"fitbitDate": "2019-12-02", "steps": 300, "fairlyActiveMinutes": 1, "veryActiveMinutes": 0},
        ],
        "activities": [],
        "goals": {_DAY: {"steps": 5000, "activity": "30"}},
        "survey_results": {
            _DAY: {"symptomRating": 2, "goalWasMet": True, "goalType": 2, "calculatedSteps": 4800},
            "2019-12-05": {"symptomRating": 5, "goalWasMet": False, "goalType": 1, "calculatedSteps": 5500},
        },
    },
    "odd": {
        "conditions": [{"wave": 7, "spring": None}],
        "participant": None,
        "user": None,
        "fitbit_records": [{"fitbitDate": "2019-12-02", "steps": "7"}, {"fitbitDate": "2019-12-03", "steps": None}],
        "activities": [],
        "goals": {_DAY: {"steps": 0}},
        "survey_results": {_DAY: {"symptomRating": 1, "goalWasMet": "", "goalType": 4, "calculatedSteps": 0}},
    },
    "springless": {
        "conditions": [{"id": "c3"}],
        "participant": {},
        "user": {},
        "fitbit_records": [{"fitbitDate": "2019-12-04", "steps": 5000}],
        "activities": [],
        "goals": {},
        "survey_results": {},
    },
    "falsy": {
        "conditions": [{"spring": {"appGroup": 0, "coaching": 0, "hasEmr": "", "hasPartner": None}}],
        "fitbit_records": [],
        "activities": [],
        "goals": {},
        "survey_results": {},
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


def test_fit_for_treatment_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.fit_for_treatment import FitForTreatmentPageData

    cases = golden("fitForTreatment_getters.json")
    assert set(_GETTER_CASES) == set(cases)
    for name, fetched in _GETTER_CASES.items():
        d = FitForTreatmentPageData({})
        for field, value in fetched.items():
            setattr(d, field, value)
        got = {
            "isInactive": _attempt(lambda: d.is_inactive),
            "location": _show(_attempt(lambda: d.location)),
            "wave": _attempt(lambda: d.wave),
            "percentGoalComplete": _attempt(lambda: d.percent_goal_complete),
            "latestCondition": _show(_attempt(lambda: d.latest_condition)),
            "condition": [
                _attempt(lambda t=t: d.condition(t)) for t in ("appGroup", "hasEmr", "coaching", "hasPartner", "other")
            ],
            "twentyoneDayAvgSteps": _attempt(lambda: d.twentyone_day_avg_steps),
            "twentyoneDayProportion": _attempt(lambda: d.twentyone_day_proportion),
            "fitbitStepsOnDay": _attempt(lambda: d.fitbit_steps_on_day),
            "isSelfSelected": [_attempt(lambda x=x: d.is_self_selected(x)) for x in _DAYS],
            "stepsBasedOn": [_attempt(lambda x=x: d.steps_based_on(x)) for x in _DAYS],
            "stepsGoalOn": [_attempt(lambda x=x: d.steps_goal_on(x)) for x in _DAYS],
            "symptomRatingOn": [_attempt(lambda x=x: d.symptom_rating_on(x)) for x in _DAYS],
            "goalTypeOn": [_show(_attempt(lambda x=x: d.goal_type_on(x))) for x in _DAYS],
            "numSurveys": _attempt(lambda: d.num_surveys),
            "averageSymptomRating": _attempt(lambda: d.average_symptom_rating),
            "averageDailySteps": _attempt(lambda: d.average_daily_steps),
            "combinedSteps": _attempt(lambda: d.combined_steps),
            "calculatedweek": _attempt(lambda: d.calculatedweek(MON_1125)),
        }
        assert js_json(got) == cases[name], name


def test_fit_for_treatment_calculatedweek_counts_utc_iso_weeks() -> None:
    # fitForTreatmentPageData.js 419-430: whole UTC iso weeks from the
    # settings' start to the row's start, plus 1; NaN with an invalid date.
    from openwellness_api.compat.coachapp.pages.studies.fit_for_treatment import FitForTreatmentPageData

    def week(row_start: str, settings_start: Any) -> Any:
        d = FitForTreatmentPageData({"startDate": row_start, "endDate": row_start})
        d.settings = {"startDate": settings_start}
        return d.calculatedweek(settings_start)

    assert week("2019-12-02", MON_1125) == 2
    assert week("2019-12-09", MON_1125) == 3
    assert week("2019-11-25", MON_1125) == 1
    # Sun 12-01 18:00 CST is Mon 12-02 00:00 UTC: already the next UTC week.
    assert week("2019-12-01T18:00:00", MON_1125) == 2
    # A start after the row's: negative weeks.
    assert week("2019-11-18", MON_1125) == 0
    assert js_json(week("2019-12-02", "x")) is None


# --------------------------------------------------------------------------- #
# Reads and D-12
# --------------------------------------------------------------------------- #


def test_fit_for_treatment_holds_no_n1ql_constant_and_the_pages_statements_are_distinct() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    pages = "openwellness_api.compat.coachapp.pages"
    collected = [(module, name, text) for module, name, text in n1ql_explain.collect() if module.startswith(pages)]

    # The condition read is slot2_a's N1QL_CONDITIONS_FOR_PARTICIPANT (11-15).
    assert [name for module, name, _ in collected if module == f"{pages}.studies.fit_for_treatment"] == []
    assert "N1QL_CONDITIONS_FOR_PARTICIPANT" in {name for module, name, _ in collected if module == f"{pages}.studies.slot2_a"}
    texts = [text for _, _, text in collected]
    assert len(set(texts)) == len(texts)


def test_fit_for_treatment_answers_an_unknown_page_id_with_the_empty_content(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_fft(frame_db, bucket, cluster)
    view_calls, query_calls = len(bucket.calls), len(cluster.calls)

    resp = get_page(client, frame_seed, "dailyNutrition", f"owner={FFT_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.json() == []
    assert (len(bucket.calls), len(cluster.calls)) == (view_calls, query_calls)


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        ("participants", f"studyId={FFT_ID}"),
        ("weekly", f"owner={FFT_PID}&{TWO_WEEKS}"),
        ("dailySummary", f"owner={FFT_PID}&{WEEK_1}"),
        ("info", f"owner={FFT_PID}&{WEEK_1}"),
    ],
)
def test_fit_for_treatment_a_failing_condition_read_is_d12s_400_with_one_line(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    from openwellness_api.compat.coachapp.pages.studies import slot2_a

    bucket, cluster = couch
    seed_fft(frame_db, bucket, cluster)
    seed_roster(frame_db, bucket, cluster)
    original = cluster.query

    def failing(statement: str, options: Any = None) -> Any:
        if 'type="Condition"' in statement:
            raise RuntimeError(SECRET)
        return original(statement, options)

    cluster.query = failing  # type: ignore[method-assign]
    assert 'type="Condition"' in slot2_a.N1QL_CONDITIONS_FOR_PARTICIPANT

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={FFT_ID}"
    ]
    assert SECRET not in resp.text
    for record in capture.records:
        assert SECRET not in record.getMessage()


@pytest.mark.parametrize(
    ("page_id", "query", "step", "error"),
    [
        # Object.prototype names validate, then this[f]() throws TypeError.
        ("constructor", f"owner={FFT_PID}&{WEEK_1}", "page_data", "TypeError"),
        # _validateInputFor (507-531): no owner; page 0 is falsy.
        ("weekly", f"studyId={FFT_ID}&{WEEK_1}", "page_data", "PageInputError"),
        ("participants", f"studyId={FFT_ID}&page=0", "page_data", "PageInputError"),
        # fetchCoach reads participant.assignedCoachId of a missing participant.
        ("weekly", f"studyId={FFT_ID}&owner={FFT_NO_PARTICIPANT_PID}&{TWO_WEEKS}", "page_data", "TypeError"),
        # info for a participant with no user: generateParticipantInfo reads it.
        ("info", f"studyId={FFT_ID}&owner={FFT_EMPTY_PID}&{WEEK_1}", "page_view", "TypeError"),
    ],
)
def test_fit_for_treatment_page_errors_are_d12s_400(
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
    seed_fft(frame_db, bucket, cluster)
    seed_fft_empty(frame_db, cluster)
    seed_settings(cluster, FFT_NO_PARTICIPANT_PID)

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step={step} error={error} record={FFT_ID}"
    ]


def test_fit_for_treatment_participant_without_settings_is_d12s_400(
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    # generateParticipants (88): pData.settings.startDate of undefined settings.
    _, cluster = couch
    seed_study_participant(frame_db, ROSTER_NO_SETTINGS_PID, FFT_ID, participantNumber="T202")

    resp = get_page(client, frame_seed, "participants", f"studyId={FFT_ID}")

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_view error=TypeError record={FFT_ID}"
    ]


def test_fit_for_treatment_page_reads_only_read(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # R3 is a read batch: every statement a fitForTreatment page issues is a
    # SELECT, and the Mongo collections are unchanged.
    bucket, cluster = couch
    seed_fft(frame_db, bucket, cluster)
    seed_roster(frame_db, bucket, cluster)
    headers = {"Authorization": frame_seed.root_session()}
    before = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}

    for page_id, query in (
        ("participants", f"studyId={FFT_ID}"),
        ("weekly", f"owner={FFT_PID}&{TWO_WEEKS}"),
        ("dailySummary", f"owner={FFT_PID}&{WEEK_1}"),
        ("info", f"owner={FFT_PID}&{WEEK_1}"),
    ):
        resp = client.get(f"/api/pages/{page_id}?{query}", headers=headers)
        assert resp.status_code == 200, page_id

    assert cluster.calls
    assert all(statement.lstrip().upper().startswith("SELECT") for statement, _ in cluster.calls)
    after = {name: list(frame_db[name].find()) for name in frame_db.list_collection_names()}
    assert {k: v for k, v in after.items() if k != "sessions"} == {k: v for k, v in before.items() if k != "sessions"}
