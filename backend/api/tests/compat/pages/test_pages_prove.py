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


# --------------------------------------------------------------------------- #
# Registry (D-26)
# --------------------------------------------------------------------------- #

# The D-26 overflow keys later plans port (11-22..11-24); cpap is accept-base.
LATER_OVERFLOW = {"uOfK", "fitForTreatment", "wells", "smarter", "optin"}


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
    # The six slot keys and prove; the later overflow plans may add only
    # their own keys, and cpap stays on the base (D-26).
    from openwellness_api.compat.coachapp.pages import registry

    assert set(registry.PORTED) - LATER_OVERFLOW == {
        "evo",
        "stellar",
        "fitToThriveMind",
        "myActivity",
        "optToMove",
        "fitForSurgery",
        "prove",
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
