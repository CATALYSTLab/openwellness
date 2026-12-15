"""D-26 slot 3: the optToMove and fitForSurgery study page controllers (11-16).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/optToMove/``
(``optToMovePageController.js``, ``optToMovePageData.js``,
``optToMovePageView.js``) and ``api/server/models/pages/fitForSurgery/``
(``fitForSurgeryPageContoller.js``, ``fitForSurgeryPageData.js``,
``fitForSurgeryPageView.js``), over the base classes ``pageController.js``,
``pageData.js`` and ``pageView.js``.

Every page id of each controller answers frame's body, proven by one golden
per page id (``golden/<key>_<pageId>.json``) plus an empty-data golden where
the JS has an empty branch. The page goldens are derived from the fixtures
below (every row passes through Moment, which the golden generator stubs);
``golden/README.md`` derives each one with line citations.
``pages_links_<key>.json`` and ``<key>_getters.json`` come from frame's own
classes, run by ``golden/generate_goldens.js`` section 7.

D-26 fallback: every ``STUDY_KEYS`` name not in ``registry.PORTED`` gets the
base ``PageController`` (the keys are derived, not listed).

The process zone is America/Chicago (CST, UTC-6, in December 2019); frame and
``ow_api`` read ``TZ`` from the same ``.env``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from openwellness_api.compat.shared.errors import compat_logger
from tests.compat.conftest import FrameSeed, fixed_clock
from tests.compat.pages.conftest import STUDY_KEYS_ENV
from tests.compat.pages.fake_couch import FakeBucket, FakeCluster
from tests.compat.pages.test_pages_slot2 import (
    js_json,
    seed_conversation,
    seed_fitbit_record,
    seed_fttm_condition,
    seed_goal,
    seed_google,
    seed_heart_record,
    seed_post,
    seed_session,
    seed_settings,
    seed_study_participant,
)

GOLDEN = Path(__file__).parent / "golden"
O2M_ID = STUDY_KEYS_ENV["o2mId"]
F4S_ID = STUDY_KEYS_ENV["f4sId"]
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)

# The participants' Mongo ids; each one's couchId is the same hex (frame's
# coachapp sends couchId as ``owner``).
O2M_PID = "5dd0c0ffee0000000000c001"
O2M_BUDDY_PID = "5dd0c0ffee0000000000c002"
O2M_EMPTY_PID = "5dd0c0ffee0000000000c003"
O2M_QUIET_PID = "5dd0c0ffee0000000000c004"
O2M_NO_ECOACH_PID = "5dd0c0ffee0000000000c005"
SECRET = "secret slot failure text"
COACH_ID = "5dd0c0ffee00000000c0ac01"

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the intervention start
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
DAY = 86400
HOUR = 3600

WEEK_1 = "startDate=2019-12-02&endDate=2019-12-08"
TWO_WEEKS = "startDate=2019-12-02&endDate=2019-12-15"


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


def seed_coach_and_user(db: Any, pid: str, location: str) -> tuple[ObjectId, ObjectId]:
    """Coach Ada Lovelace (shared) and a user for ``pid`` at ``location``."""
    coach = ObjectId(COACH_ID)
    if db["admins"].find_one({"_id": coach}) is None:
        db["admins"].insert_one({"_id": coach, "name": {"first": "Ada", "last": "Lovelace"}})
    user = ObjectId()
    db["users"].insert_one(
        {
            "_id": user,
            "email": f"{pid}@example.org",
            "username": f"u{pid}",
            "location": location,
            "timeCreated": datetime(2019, 11, 20, 15, 0, tzinfo=UTC),
        }
    )
    return coach, user


# --------------------------------------------------------------------------- #
# Registry (D-26)
# --------------------------------------------------------------------------- #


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


def test_slot_1_2_and_3_keys_are_ported_and_nothing_else_is_assumed() -> None:
    from openwellness_api.compat.coachapp.pages import registry

    assert set(registry.PORTED) == {
        "evo",
        "stellar",
        "fitToThriveMind",
        "myActivity",
        "optToMove",
    }
    assert set(registry.PORTED) <= {name for name, _ in registry.STUDY_KEYS}
    unported = [name for name, _ in registry.STUDY_KEYS if name not in registry.PORTED]
    assert len(unported) == 8


def test_controller_for_gives_opt_to_move_its_controller() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.slot3_a import OptToMovePageController

    controller = registry.controller_for(O2M_ID)

    assert type(controller) is OptToMovePageController
    assert controller.study_id == O2M_ID
    assert controller.namespace == "optToMove"
    links = controller.pages()["_links"]
    assert links["curies"] == [{"name": "optToMove", "href": "/rels/optToMove/rel", "templated": True}]
    # optToMovePageData.js 49-58: pageIDs in insertion order.
    assert [key for key in links if key.startswith("optToMove:")] == [
        f"optToMove:{page_id}"
        for page_id in (
            "weekly",
            "dailySummary",
            "dailyActivity",
            "dailyBuddy",
            "info",
            "participants",
            "dailyMind",
            "dailyPamind",
            "ecoach",
            "notifications",
        )
    ]


# --------------------------------------------------------------------------- #
# optToMove
# --------------------------------------------------------------------------- #


def seed_o2m(db: Any, bucket: FakeBucket, cluster: FakeCluster, pid: str = O2M_PID, **participant: Any) -> None:
    """The optToMove fixture: two weeks (Mon 2019-12-02 to Sun 2019-12-15), golden/README.md."""
    coach, user = seed_coach_and_user(db, pid, "Skokie")
    seed_study_participant(
        db, pid, O2M_ID, participantNumber="O100", assignedCoachId=coach, userId=user, **participant
    )
    seed_google(db, pid)
    seed_settings(cluster, pid)
    # Condition.fetchForParticipant orders createdAt DESC and latestCondition
    # takes the last row: the EARLIEST condition (Tue 11-26) is the one read.
    seed_fttm_condition(
        cluster, pid, f"cond-old-{pid}", MON_1125 + DAY, buddy="pg-o-buddy", eCoach="pg-o-ecoach",
        mind=False, paMind=True, wave=1,
    )
    seed_fttm_condition(
        cluster, pid, f"cond-new-{pid}", MON_1202, buddy=0, eCoach=0, mind=True, paMind=False, wave=4
    )
    # Base fetchGoals (Goal.fetchObjectForParticipant): Mon 12-02 09:00 and Tue 12-10 09:00.
    seed_goal(bucket, cluster, pid, f"goal-1-{pid}", MON_1202 + 9 * HOUR, activity="100")
    seed_goal(bucket, cluster, pid, f"goal-2-{pid}", MON_1202 + 8 * DAY + 9 * HOUR, activity="90")
    seed_heart_record(cluster, pid, f"hr-1-{pid}", "2019-12-02", 10, 4, 1, 25)
    seed_heart_record(cluster, pid, f"hr-2-{pid}", "2019-12-06", 12, 6, 0, 20)
    seed_heart_record(cluster, pid, f"hr-3-{pid}", "2019-12-12", 8, 2, 2, 30)
    seed_fitbit_record(bucket, cluster, pid, f"fr-1-{pid}", "2019-12-02", steps=3000)
    seed_fitbit_record(bucket, cluster, pid, f"fr-2-{pid}", "2019-12-06", steps=7200)
    seed_fitbit_record(bucket, cluster, pid, f"fr-3-{pid}", "2019-12-14", steps=2500)
    # Posts in the eCoach channel: Tue 12-03 11:20 (conv-o2), Wed 12-04 09:30
    # and Fri 12-06 14:05 (conv-o1); a later post in another channel is not read.
    channel = "participantGroup:pg-o-ecoach"
    seed_post(cluster, pid, f"post-1-{pid}", channel, "conv-o1", MON_1202 + 2 * DAY + 9 * HOUR + 1800)
    seed_post(cluster, pid, f"post-2-{pid}", channel, "conv-o1", MON_1202 + 4 * DAY + 14 * HOUR + 300)
    seed_post(cluster, pid, f"post-3-{pid}", channel, "conv-o2", MON_1202 + DAY + 11 * HOUR + 1200)
    seed_post(cluster, pid, f"post-4-{pid}", "participantGroup:other", "conv-9", MON_1202 + 5 * DAY)
    # Conversations in the eCoach channel, in kind then createdAt order:
    # conv-o1 (kind 0, Mon 12-02), conv-o2 (kind 0, Tue 12-03), conv-o3 (kind
    # 1, Sun 12-01, no post); one in another channel is not read.
    seed_conversation(cluster, "conv-o2", channel, 0, MON_1202 + DAY, week=2, title="Plans")
    seed_conversation(cluster, "conv-o3", channel, 1, MON_1202 - DAY, week=1, title="Hello")
    seed_conversation(cluster, "conv-o1", channel, 0, MON_1202, week=2, title="Check-in")
    seed_conversation(cluster, "conv-o9", "participantGroup:other", 0, MON_1202, week=2, title="Elsewhere")
    # Sessions by type: Mind video (0) Tue 12-03 06:00, Mind audio (1) Thu
    # 12-05 21:30, PA Mind video (2) Sat 12-07 08:00 (no notes), PA Mind
    # audio (3) Mon 12-02 12:00 and Wed 12-04 17:45 with no intensity and no
    # duration; a PA Mind video the week after is outside the window.
    seed_session(cluster, pid, f"s0-{pid}", 0, MON_1202 + DAY + 6 * HOUR, name="Morning breath", intensity=2, durationInMS=300000, notes="unused")
    seed_session(cluster, pid, f"s1-{pid}", 1, MON_1202 + 3 * DAY + 21 * HOUR + 1800, name="Evening scan", intensity=1, durationInMS=930000, notes="Relaxed")
    seed_session(cluster, pid, f"s2-{pid}", 2, MON_1202 + 5 * DAY + 8 * HOUR, name="Walk", intensity=3, durationInMS=1500000)
    seed_session(cluster, pid, f"s3a-{pid}", 3, MON_1202 + 12 * HOUR, name="Stretch", intensity=1, durationInMS=120000, notes="Loose")
    seed_session(cluster, pid, f"s3b-{pid}", 3, MON_1202 + 2 * DAY + 17 * HOUR + 2700, name="Cool down", notes="Tired")
    seed_session(cluster, pid, f"s2c-{pid}", 2, MON_1202 + 9 * DAY, name="Later", intensity=1, durationInMS=60000)
    # The buddy group: the buddy O200 first, then O100 (the buddy is the last
    # id that is not the owner).
    cluster.put("pg-o-buddy", {"type": "ParticipantGroup", "participantIds": [O2M_BUDDY_PID, pid]})


def seed_o2m_buddy(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """O200, O100's buddy: no settings, no coach; one Fitbit day and one heart record (Thu 12-05)."""
    seed_study_participant(db, O2M_BUDDY_PID, O2M_ID, participantNumber="O200")
    seed_fitbit_record(
        bucket, cluster, O2M_BUDDY_PID, f"fr-b-{O2M_BUDDY_PID}", "2019-12-05",
        steps=5600, lightlyActiveMinutes=40, fairlyActiveMinutes=12, veryActiveMinutes=3,
    )
    seed_heart_record(cluster, O2M_BUDDY_PID, f"hr-b-{O2M_BUDDY_PID}", "2019-12-05", 18, 5, 1, 24)


def seed_o2m_empty(db: Any, cluster: FakeCluster, pid: str = O2M_EMPTY_PID, number: str = "O101") -> None:
    """An optToMove participant with settings and nothing else (no coach, no Google record)."""
    seed_study_participant(db, pid, O2M_ID, participantNumber=number)
    seed_settings(cluster, pid)


def seed_o2m_current_week(bucket: FakeBucket, cluster: FakeCluster, pid: str = O2M_PID) -> None:
    """O100's data around the fixed clock (Fri 2026-12-04): this iso week and the one before."""
    seed_heart_record(cluster, pid, f"hr-now-{pid}", "2026-12-02", 5, 3, 1, 14)
    seed_heart_record(cluster, pid, f"hr-prev-{pid}", "2026-11-26", 2, 1, 0, 6)
    seed_fitbit_record(bucket, cluster, pid, f"fr-now-{pid}", "2026-12-03", steps=4100)
    seed_fitbit_record(bucket, cluster, pid, f"fr-prev-{pid}", "2026-11-27", steps=900)


def _seed_o2m_study(frame_db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    seed_o2m(frame_db, bucket, cluster)
    seed_o2m_current_week(bucket, cluster)
    seed_o2m_buddy(frame_db, bucket, cluster)
    seed_o2m_empty(frame_db, cluster)


def test_opt_to_move_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_o2m(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={O2M_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("optToMove_weekly.json")


def test_controller_for_gives_opt_to_move_frames_links() -> None:
    from openwellness_api.compat.coachapp.pages import registry

    # pageController.js pages() 107-122 over optToMovePageData's pageIDs, from frame's code.
    assert registry.controller_for(O2M_ID).pages() == golden("pages_links_optToMove.json")


def test_opt_to_move_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.slot3_a import OptToMovePageData

    def heart(fat_burn: Any, cardio: Any, peak: Any, zone: Any) -> dict[str, Any]:
        return {
            "spring": {
                "fatBurn": {"zoneMinutes": fat_burn},
                "cardio": {"zoneMinutes": cardio},
                "peak": {"zoneMinutes": peak},
                "zoneMinutes": zone,
            }
        }

    # generate_goldens.js section 7, o2mCases (snake-case field names).
    cases: dict[str, dict[str, Any]] = {
        "empty": {
            "conditions": [], "fitbit_heart_records": [], "weights": [], "goals": {},
            "last_weeks_fitbit_records": [], "last_weeks_fitbit_heart_records": [],
        },
        "full": {
            "conditions": [
                {"spring": {"buddy": 0, "eCoach": 0, "mind": True, "paMind": False, "wave": 4}, "weightDelta": -0.5},
                {"spring": {"buddy": "pg-b", "eCoach": "pg-e", "mind": False, "paMind": True, "wave": 1}},
            ],
            "fitbit_heart_records": [heart(10, 4, 1, 25), heart(12, 6, 0, 20)],
            "buddy": {"fitbitHeartRecords": [heart(18, 5, 1, 24)]},
            "weights": [{"weight": 150}, {"weight": 148.5}],
            "goals": {"2019-12-02": {"activity": "100"}},
            "last_weeks_fitbit_records": [{"steps": 400}, {"steps": 500}],
            "last_weeks_fitbit_heart_records": [{"spring": {"zoneMinutes": 6}}, {"spring": {"zoneMinutes": 2}}],
            "latest_post": [],
        },
        "noPaMind": {
            "conditions": [{"spring": {"buddy": "pg-b", "eCoach": 0, "mind": True, "paMind": 0}}],
            "fitbit_heart_records": [heart("5", 1, 1, "2")],
            "weights": [],
            "goals": {},
            "last_weeks_fitbit_records": None,
            "last_weeks_fitbit_heart_records": None,
        },
        "noSpring": {
            "conditions": [{"id": "cond-1"}], "fitbit_heart_records": None, "weights": [{}],
            "goals": {"a": {"activity": "0"}}, "last_weeks_fitbit_records": [{"steps": "9"}],
            "last_weeks_fitbit_heart_records": [{"spring": {}}],
        },
    }
    expected = golden("optToMove_getters.json")
    assert set(cases) == set(expected)

    def attempt(f: Any) -> Any:
        try:
            return f()
        except TypeError:
            return {"error": "TypeError"}

    for name, fetched in cases.items():
        d = OptToMovePageData({})
        for field, value in fetched.items():
            setattr(d, field, value)
        got = {
            "latestCondition": attempt(lambda: d.latest_condition),
            "conditionBuddy": attempt(lambda: d.condition("Buddy")),
            "conditionECoach": attempt(lambda: d.condition("eCoach")),
            "conditionMind": attempt(lambda: d.condition("Mind")),
            "conditionPAMind": attempt(lambda: d.condition("PAMind")),
            "shortCondition": attempt(lambda: d.short_condition),
            "wave": attempt(lambda: d.wave),
            "buddygroup": attempt(lambda: d.buddygroup),
            "ecoachgroup": attempt(lambda: d.ecoachgroup),
            "hrModerate": attempt(lambda: d.fetchfitbit_hr_mins("moderate")),
            "hrVigorous": attempt(lambda: d.fetchfitbit_hr_mins("vigorous")),
            "hrMvpa": attempt(lambda: d.fetchfitbit_hr_mins("mvpa")),
            "buddyHrMvpa": attempt(lambda: d.fetchfitbit_hr_mins("mvpa", "buddy")),
            "weight": attempt(lambda: d.weight),
            "weightDelta": attempt(lambda: d.weight_delta),
            "lastWeeksfitbitSteps": attempt(lambda: d.last_weeks_fitbit_steps),
            "lastWeeksfitbitHRmins": attempt(lambda: d.last_weeks_fitbit_hr_mins),
            "percentGoalComplete": attempt(lambda: d.percent_goal_complete),
            "lastMessageTs": attempt(lambda: d.last_message_ts),
            "weekNumber": attempt(lambda: d.calculate_week_number()),
        }
        assert js_json(got) == expected[name], name


@pytest.mark.parametrize(
    "page_id",
    ["dailySummary", "dailyActivity", "dailyBuddy", "info", "dailyMind", "dailyPamind", "ecoach"],
)
def test_opt_to_move_pages_answer_frames_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    bucket, cluster = couch
    seed_o2m(frame_db, bucket, cluster)
    seed_o2m_buddy(frame_db, bucket, cluster)

    query = f"owner={O2M_PID}&{WEEK_1}&loggedInCoachId={COACH_ID}"
    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"optToMove_{page_id}.json")


@pytest.mark.parametrize("page_id", ["dailyActivity", "dailyBuddy"])
def test_opt_to_move_pages_with_no_data_answer_frames_empty_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    _, cluster = couch
    seed_o2m_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={O2M_EMPTY_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"optToMove_{page_id}_empty.json")


@pytest.mark.parametrize(
    ("pid", "number", "e_coach", "name"),
    [(O2M_QUIET_PID, "O103", "pg-o-quiet", "empty"), (O2M_NO_ECOACH_PID, "O104", 0, "none")],
)
def test_opt_to_move_ecoach_without_conversations(
    pid: str,
    number: str,
    e_coach: Any,
    name: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    # optToMovePageView.js 436-469: an eCoach group with no conversation,
    # and an eCoach of 0 (fetched, but not in the condition).
    _, cluster = couch
    seed_o2m_empty(frame_db, cluster, pid=pid, number=number)
    seed_fttm_condition(cluster, pid, f"cond-{pid}", MON_1125, eCoach=e_coach, wave=3)

    resp = get_page(client, frame_seed, "ecoach", f"owner={pid}&{WEEK_1}&loggedInCoachId={COACH_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"optToMove_ecoach_{name}.json")


def test_opt_to_move_participants_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _seed_o2m_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={O2M_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("optToMove_participants.json")


def test_opt_to_move_participant_rows_never_read_the_last_post(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # optToMovePageData.js 334-351: the row's fetchLatestPost is commented out.
    from openwellness_api.compat.coachapp.pages.studies import slot2_a

    bucket, cluster = couch
    _seed_o2m_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={O2M_ID}")

    assert resp.status_code == 200, resp.text
    assert "type='Post'" in slot2_a.N1QL_LAST_POST
    assert not any("type='Post'" in statement for statement, _params in cluster.calls)


def test_opt_to_move_participants_with_none_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _seed_o2m_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={O2M_ID}&participantNumber=Z9")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("optToMove_participants_empty.json")


def test_opt_to_move_notifications_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _seed_o2m_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "notifications", f"studyId={O2M_ID}&loggedInCoachId={COACH_ID}&wave=1")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("optToMove_notifications.json")


def test_opt_to_move_notifications_with_none_kept_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # No wave in the query: waveFilter is undefined, never null, so only a
    # row whose latest condition has no wave (and an eCoach group) is kept.
    bucket, cluster = couch
    _seed_o2m_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "notifications", f"studyId={O2M_ID}&loggedInCoachId={COACH_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("optToMove_notifications_empty.json")


@pytest.mark.parametrize("key", ["optToMove"])
def test_one_golden_per_page_id(key: str) -> None:
    from openwellness_api.compat.coachapp.pages import registry

    page_ids = list(registry.PORTED[key].page_data_cls({}).page_ids)
    page_goldens = {
        path.name for path in GOLDEN.glob(f"{key}_*.json") if path.stem[len(key) + 1 :] in page_ids
    }

    assert page_goldens == {f"{key}_{page_id}.json" for page_id in page_ids}


def test_slot_3_a_holds_no_n1ql_constant() -> None:
    # optToMove reads through fitToThriveMind's statements (slot2_a) and the
    # base readers; it defines none of its own.
    from openwellness_api.compat.shared import n1ql_explain

    module = "openwellness_api.compat.coachapp.pages.studies.slot3_a"
    assert {name for mod, name, _ in n1ql_explain.collect() if mod == module} == set()


def test_opt_to_move_answers_an_unknown_page_id_with_the_empty_content(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_o2m(frame_db, bucket, cluster)
    calls_before = len(cluster.calls)

    resp = get_page(client, frame_seed, "dailyNutrition", f"owner={O2M_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.json() == []
    assert len(cluster.calls) == calls_before


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        # Object.prototype names validate, then this[f]() throws TypeError.
        ("constructor", f"owner={O2M_PID}&{WEEK_1}"),
        # _validateInputFor 833-880.
        ("ecoach", f"owner={O2M_PID}&{WEEK_1}"),
        ("notifications", f"studyId={O2M_ID}"),
        ("participants", f"studyId={O2M_ID}&page=0"),
        ("weekly", f"studyId={O2M_ID}&{WEEK_1}"),
    ],
)
def test_opt_to_move_page_errors_are_d12s_400(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    bucket, cluster = couch
    seed_o2m(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    [line] = capture.lines()
    assert line.startswith("compat_error route=/api/pages/{pageId} step=page_data error=")
    assert line.endswith(f"record={O2M_ID}")


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        ("weekly", f"owner={O2M_PID}&{WEEK_1}"),
        ("dailySummary", f"owner={O2M_PID}&{WEEK_1}"),
        ("dailyActivity", f"owner={O2M_PID}&{WEEK_1}"),
        ("dailyBuddy", f"owner={O2M_PID}&{WEEK_1}"),
        ("info", f"owner={O2M_PID}&{WEEK_1}"),
        ("dailyMind", f"owner={O2M_PID}&{WEEK_1}"),
        ("dailyPamind", f"owner={O2M_PID}&{WEEK_1}"),
        ("ecoach", f"owner={O2M_PID}&{WEEK_1}&loggedInCoachId={COACH_ID}"),
        ("participants", f"studyId={O2M_ID}"),
        ("notifications", f"studyId={O2M_ID}&loggedInCoachId={COACH_ID}&wave=1"),
    ],
)
def test_opt_to_move_a_failing_condition_read_is_d12s_400_with_one_line(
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
    seed_o2m(frame_db, bucket, cluster)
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
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={O2M_ID}"
    ]
    assert SECRET not in resp.text
    for record in capture.records:
        assert SECRET not in record.getMessage()
