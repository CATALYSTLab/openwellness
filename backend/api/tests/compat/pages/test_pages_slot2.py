"""D-26 slot 2: the fitToThriveMind and myActivity study page controllers (11-15).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/fitToThriveMind/``
(``fitToThriveMindPageController.js``, ``fitToThriveMindPageData.js``,
``fitToThriveMindPageView.js``) and ``api/server/models/pages/myActivity/``
(``maPageController.js``, ``maPageData.js``, ``maPageView.js``), over the base
classes ``pageController.js``, ``pageData.js`` and ``pageView.js``.

Every page id of each controller answers frame's body, proven by one golden
per page id (``golden/<key>_<pageId>.json``) plus an empty-data golden where
the JS has an empty branch. The page goldens are derived from the fixtures
below (every row passes through Moment, which the golden generator stubs);
``golden/README.md`` derives each one with line citations.
``pages_links_<key>.json`` and ``<key>_getters.json`` come from frame's own
classes, run by ``golden/generate_goldens.js`` section 6.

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
from openwellness_api.compat.shared.joi import MISSING
from tests.compat.conftest import FrameSeed, fixed_clock
from tests.compat.pages.conftest import STUDY_KEYS_ENV
from tests.compat.pages.fake_couch import FakeBucket, FakeCluster

GOLDEN = Path(__file__).parent / "golden"
FTTM_ID = STUDY_KEYS_ENV["fttmId"]
MA_ID = STUDY_KEYS_ENV["myActivityId"]
SECRET = "secret slot failure text"
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)

# The participants' Mongo ids; each one's couchId is the same hex (frame's
# coachapp sends couchId as ``owner``). The buddy is in T100's buddy group.
FTTM_PID = "5dd0c0ffee0000000000a001"
FTTM_BUDDY_PID = "5dd0c0ffee0000000000a002"
FTTM_EMPTY_PID = "5dd0c0ffee0000000000a003"
FTTM_QUIET_PID = "5dd0c0ffee0000000000a004"
FTTM_NO_ECOACH_PID = "5dd0c0ffee0000000000a005"
COACH_ID = "5dd0c0ffee00000000c0ac01"

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the intervention start
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
DAY = 86400
HOUR = 3600

GOAL_VIEW = ("goal", "byOwnerAndStartDateAndCreatedAt")
FITBIT_RECORD_VIEW = ("fitbitRecord", "byOwnerAndFitbitDateAndCreatedAt")
CONDITION_VIEW = ("condition", "byOwnerAndWeekAndCreatedAt")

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


def js_json(value: Any) -> Any:
    """What ``JSON.stringify`` writes for a page value (undefined dropped, NaN null)."""
    from openwellness_api.compat.coachapp.pages.components import js_plain
    from openwellness_api.compat.shared.js_json import JsJSONResponse

    return json.loads(JsJSONResponse(js_plain(value)).body)


def get_page(client: TestClient, frame_seed: FrameSeed, page_id: str, query: str) -> Any:
    return client.get(f"/api/pages/{page_id}?{query}", headers={"Authorization": frame_seed.root_session()})


# --------------------------------------------------------------------------- #
# Seeds
# --------------------------------------------------------------------------- #


def seed_study_participant(db: Any, pid: str, study_id: str, **fields: Any) -> None:
    """A frame participant whose couchId is its own id hex."""
    db["participants"].insert_one(
        {"_id": ObjectId(pid), "couchId": pid, "studyId": ObjectId(study_id), **fields}
    )


def seed_settings(cluster: FakeCluster, owner: str, start: int = MON_1125) -> None:
    cluster.put(
        f"settings-{owner}",
        {"type": "UserSettings", "owner": owner, "createdAt": start, "startDate": start},
    )


def seed_goal(bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, start: int, **values: Any) -> None:
    bucket.add(GOAL_VIEW, [owner, start, start + 1], {"id": doc_id})
    cluster.put(doc_id, {"type": "Goal", "owner": owner, "startDate": start, **values})


def seed_fitbit_record(bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, date: str, **values: Any) -> None:
    bucket.add(FITBIT_RECORD_VIEW, [owner, date, 1], {"fitbitDate": date}, id=doc_id)
    cluster.put(doc_id, {"type": "FitbitRecord", "owner": owner, "fitbitDate": date, **values})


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


def seed_fttm_condition(cluster: FakeCluster, owner: str, doc_id: str, created: int, **values: Any) -> None:
    """A Condition document read by ``Condition.fetchForParticipant`` (N1QL_CONDITIONS_FOR_PARTICIPANT)."""
    cluster.put(doc_id, {"type": "Condition", "owner": owner, "createdAt": created, **values})


def seed_heart_record(
    cluster: FakeCluster, owner: str, doc_id: str, date: str, fat_burn: Any, cardio: Any, peak: Any, zone: Any
) -> None:
    """A FitbitHeartRecord (N1QL_FITBIT_HEART_RECORDS) with its zone minutes."""
    cluster.put(
        doc_id,
        {
            "type": "FitbitHeartRecord",
            "owner": owner,
            "fitbitDate": date,
            "createdAt": MON_1202,
            "fatBurn": {"zoneMinutes": fat_burn},
            "cardio": {"zoneMinutes": cardio},
            "peak": {"zoneMinutes": peak},
            "zoneMinutes": zone,
        },
    )


def seed_post(
    cluster: FakeCluster, owner: str, doc_id: str, channel: str, conversation: str, created: int, **values: Any
) -> None:
    """A Post (N1QL_LAST_POST, N1QL_LAST_POST_IN_CONVO); ``updatedAt`` a minute after ``createdAt``."""
    cluster.put(
        doc_id,
        {
            "type": "Post",
            "owner": owner,
            "channels": [channel],
            "conversationId": conversation,
            "createdAt": created,
            "updatedAt": created + 60,
            **values,
        },
    )


def seed_conversation(cluster: FakeCluster, doc_id: str, channel: str, kind: int, created: int, **values: Any) -> None:
    """A Conversation (N1QL_CONVERSATIONS), owned by the coach."""
    cluster.put(
        doc_id,
        {"type": "Conversation", "owner": "coach-couch", "channels": [channel], "kind": kind, "createdAt": created, **values},
    )


def seed_session(cluster: FakeCluster, owner: str, doc_id: str, session_type: int, start: int, **values: Any) -> None:
    """A Session read by ``Session.fetchBySessionType`` (``createdAt`` its start, in seconds)."""
    cluster.put(
        doc_id,
        {
            "type": "Session",
            "owner": owner,
            "sessionType": session_type,
            "createdAt": start,
            "timeStartInMS": start * 1000,
            **values,
        },
    )


def seed_fttm(db: Any, bucket: FakeBucket, cluster: FakeCluster, pid: str = FTTM_PID, **participant: Any) -> None:
    """The fitToThriveMind fixture: two weeks (Mon 2019-12-02 to Sun 2019-12-15), golden/README.md."""
    coach = ObjectId(COACH_ID)
    if db["admins"].find_one({"_id": coach}) is None:
        db["admins"].insert_one({"_id": coach, "name": {"first": "Ada", "last": "Lovelace"}})
    user = ObjectId()
    db["users"].insert_one(
        {
            "_id": user,
            "email": f"{pid}@example.org",
            "username": f"u{pid}",
            "location": "Evanston",
            "timeCreated": datetime(2019, 11, 20, 15, 0, tzinfo=UTC),
        }
    )
    seed_study_participant(
        db, pid, FTTM_ID, participantNumber="T100", assignedCoachId=coach, userId=user, **participant
    )
    seed_google(db, pid)
    seed_settings(cluster, pid)
    # Condition.fetchForParticipant orders createdAt DESC and latestCondition
    # takes the last row: the EARLIEST condition (Tue 11-26) is the one read.
    seed_fttm_condition(
        cluster, pid, f"cond-old-{pid}", MON_1125 + DAY, buddy="pg-buddy", eCoach="pg-ecoach",
        mind=True, paMind=False, wave=2,
    )
    seed_fttm_condition(
        cluster, pid, f"cond-new-{pid}", MON_1202, buddy=0, eCoach=0, mind=False, paMind=True, wave=3
    )
    # Base fetchGoals (Goal.fetchObjectForParticipant): Mon 12-02 09:00 and Tue 12-10 09:00.
    seed_goal(bucket, cluster, pid, f"goal-1-{pid}", MON_1202 + 9 * HOUR, activity="150")
    seed_goal(bucket, cluster, pid, f"goal-2-{pid}", MON_1202 + 8 * DAY + 9 * HOUR, activity="120")
    seed_heart_record(cluster, pid, f"hr-1-{pid}", "2019-12-03", 20, 10, 5, 40)
    seed_heart_record(cluster, pid, f"hr-2-{pid}", "2019-12-05", 15, 0, 0, 15)
    seed_heart_record(cluster, pid, f"hr-3-{pid}", "2019-12-10", 30, 12, 3, 48)
    seed_fitbit_record(bucket, cluster, pid, f"fr-1-{pid}", "2019-12-03", steps=4000)
    seed_fitbit_record(bucket, cluster, pid, f"fr-2-{pid}", "2019-12-05", steps=6500)
    seed_fitbit_record(bucket, cluster, pid, f"fr-3-{pid}", "2019-12-11", steps=3000)
    # Posts in the eCoach channel: Tue 12-03 10:15 and Thu 12-05 16:40 (conv-1),
    # Wed 12-04 08:05 (conv-2); a later post in another channel is not read.
    channel = "participantGroup:pg-ecoach"
    seed_post(cluster, pid, f"post-1-{pid}", channel, "conv-1", MON_1202 + DAY + 10 * HOUR + 900)
    seed_post(cluster, pid, f"post-2-{pid}", channel, "conv-1", MON_1202 + 3 * DAY + 16 * HOUR + 2400)
    seed_post(cluster, pid, f"post-3-{pid}", channel, "conv-2", MON_1202 + 2 * DAY + 8 * HOUR + 300)
    seed_post(cluster, pid, f"post-4-{pid}", "participantGroup:other", "conv-9", MON_1202 + 4 * DAY)
    # Conversations in the eCoach channel, in kind then createdAt order:
    # conv-1 (kind 0, Mon 12-02), conv-2 (kind 0, Tue 12-03), conv-3 (kind 1,
    # Sun 12-01, no post); one in another channel is not read.
    seed_conversation(cluster, "conv-2", channel, 0, MON_1202 + DAY, week=2, title="Goals")
    seed_conversation(cluster, "conv-3", channel, 1, MON_1202 - DAY, week=1, title="Welcome")
    seed_conversation(cluster, "conv-1", channel, 0, MON_1202, week=2, title="Week 2 check-in")
    seed_conversation(cluster, "conv-9", "participantGroup:other", 0, MON_1202, week=2, title="Elsewhere")
    # Sessions by type: Mind video (0) Wed 12-04 07:30, Mind audio (1) Tue
    # 12-03 20:00 and Sat 12-07 06:15, PA Mind video (2) Thu 12-05 18:00, PA
    # Mind audio (3) Fri 12-06 12:00 with no duration and no notes; a Mind
    # audio session the week after is outside the window.
    seed_session(cluster, pid, f"s0-{pid}", 0, MON_1202 + 2 * DAY + 7 * HOUR + 1800, name="Breathing", intensity=1, durationInMS=450000, notes="unused")
    seed_session(cluster, pid, f"s1a-{pid}", 1, MON_1202 + DAY + 20 * HOUR, name="Body scan", intensity=2, durationInMS=600000, notes="Calm")
    seed_session(cluster, pid, f"s1b-{pid}", 1, MON_1202 + 5 * DAY + 6 * HOUR + 900, name="Sitting", intensity=3, durationInMS=89999, notes="Sleepy")
    seed_session(cluster, pid, f"s2-{pid}", 2, MON_1202 + 3 * DAY + 18 * HOUR, name="Walk and breathe", intensity=2, durationInMS=1230000)
    seed_session(cluster, pid, f"s3-{pid}", 3, MON_1202 + 4 * DAY + 12 * HOUR, name="Stretch")
    seed_session(cluster, pid, f"s1c-{pid}", 1, MON_1202 + 8 * DAY, name="Later", intensity=1, durationInMS=60000)
    # The buddy group: T100 and the buddy T200 (the buddy is in the study too).
    cluster.put("pg-buddy", {"type": "ParticipantGroup", "participantIds": [pid, FTTM_BUDDY_PID]})


def seed_fttm_buddy(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """T200, T100's buddy: no settings, no coach; one Fitbit day and one heart record (Wed 12-04)."""
    seed_study_participant(db, FTTM_BUDDY_PID, FTTM_ID, participantNumber="T200")
    seed_fitbit_record(
        bucket, cluster, FTTM_BUDDY_PID, f"fr-b-{FTTM_BUDDY_PID}", "2019-12-04",
        steps=7000, lightlyActiveMinutes=30, fairlyActiveMinutes=10, veryActiveMinutes=5,
    )
    seed_heart_record(cluster, FTTM_BUDDY_PID, f"hr-b-{FTTM_BUDDY_PID}", "2019-12-04", 25, 8, 2, 35)


def seed_fttm_empty(db: Any, cluster: FakeCluster, pid: str = FTTM_EMPTY_PID, number: str = "T101") -> None:
    """A fitToThriveMind participant with settings and nothing else (no coach, no Google record)."""
    seed_study_participant(db, pid, FTTM_ID, participantNumber=number)
    seed_settings(cluster, pid)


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


def test_slot_1_and_2_keys_are_ported_and_nothing_else_is_assumed() -> None:
    from openwellness_api.compat.coachapp.pages import registry

    assert set(registry.PORTED) == {"evo", "stellar", "fitToThriveMind", "myActivity"}
    assert set(registry.PORTED) <= {name for name, _ in registry.STUDY_KEYS}
    assert len([name for name, _ in registry.STUDY_KEYS if name not in registry.PORTED]) == 9


def test_controller_for_gives_fit_to_thrive_mind_its_controller() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.slot2_a import FitToThriveMindPageController

    controller = registry.controller_for(FTTM_ID)

    assert type(controller) is FitToThriveMindPageController
    assert controller.study_id == FTTM_ID
    assert controller.namespace == "fitToThriveMind"
    links = controller.pages()["_links"]
    assert links["curies"] == [{"name": "fitToThriveMind", "href": "/rels/fitToThriveMind/rel", "templated": True}]
    # fitToThriveMindPageData.js 51-61: pageIDs in insertion order.
    assert [key for key in links if key.startswith("fitToThriveMind:")] == [
        f"fitToThriveMind:{page_id}"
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
# fitToThriveMind
# --------------------------------------------------------------------------- #


def test_fit_to_thrive_mind_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_fttm(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={FTTM_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("fitToThriveMind_weekly.json")


def seed_fttm_current_week(bucket: FakeBucket, cluster: FakeCluster, pid: str = FTTM_PID) -> None:
    """T100's data around the fixed clock (Fri 2026-12-04): this iso week and the one before."""
    seed_heart_record(cluster, pid, f"hr-now-{pid}", "2026-12-01", 10, 6, 2, 22)
    seed_heart_record(cluster, pid, f"hr-prev-{pid}", "2026-11-24", 4, 1, 0, 9)
    seed_fitbit_record(bucket, cluster, pid, f"fr-now-{pid}", "2026-12-02", steps=5000)
    seed_fitbit_record(bucket, cluster, pid, f"fr-prev-{pid}", "2026-11-25", steps=1200)


def test_fit_to_thrive_mind_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.slot2_a import FitToThriveMindPageData

    def heart(fat_burn: Any, cardio: Any, peak: Any, zone: Any) -> dict[str, Any]:
        return {
            "spring": {
                "fatBurn": {"zoneMinutes": fat_burn},
                "cardio": {"zoneMinutes": cardio},
                "peak": {"zoneMinutes": peak},
                "zoneMinutes": zone,
            }
        }

    # generate_goldens.js section 6, fttmCases (snake-case field names).
    cases: dict[str, dict[str, Any]] = {
        "empty": {
            "conditions": [], "fitbit_heart_records": [], "weights": [], "goals": {},
            "last_weeks_fitbit_records": [], "last_weeks_fitbit_heart_records": [],
        },
        "full": {
            "conditions": [
                {"spring": {"buddy": 0, "eCoach": 0, "mind": False, "paMind": True, "wave": 3}, "weightDelta": 1.5},
                {"spring": {"buddy": "pg-b", "eCoach": "pg-e", "mind": True, "paMind": False, "wave": 2}},
            ],
            "fitbit_heart_records": [heart(20, 10, 5, 40), heart(15, 0, 0, 15)],
            "buddy": {"fitbitHeartRecords": [heart(25, 8, 2, 35)]},
            "weights": [{"weight": 182.5}, {"weight": 180}],
            "goals": {"2019-12-02": {"activity": "150"}},
            "last_weeks_fitbit_records": [{"steps": 100}, {"steps": 250}],
            "last_weeks_fitbit_heart_records": [{"spring": {"zoneMinutes": 7}}, {"spring": {"zoneMinutes": 3}}],
            "latest_post": [],
        },
        "noSpring": {
            "conditions": [{"id": "cond-1"}], "fitbit_heart_records": None, "weights": [{}],
            "goals": {"a": {"activity": "0"}}, "last_weeks_fitbit_records": None,
            "last_weeks_fitbit_heart_records": None,
        },
        "nullSpring": {
            "conditions": [{"spring": None}], "fitbit_heart_records": [heart("5", 1, 1, "2")], "weights": [],
            "goals": {}, "last_weeks_fitbit_records": [{"steps": "9"}],
            "last_weeks_fitbit_heart_records": [{"spring": {}}],
        },
    }
    expected = golden("fitToThriveMind_getters.json")
    assert set(cases) == set(expected)

    def attempt(f: Any) -> Any:
        try:
            return f()
        except TypeError:
            return {"error": "TypeError"}

    for name, fetched in cases.items():
        d = FitToThriveMindPageData({})
        for field, value in fetched.items():
            setattr(d, field, value)
        got = {
            "latestCondition": attempt(lambda: d.latest_condition),
            "conditionBuddy": attempt(lambda: d.condition("Buddy")),
            "conditionECoach": attempt(lambda: d.condition("eCoach")),
            "conditionMind": attempt(lambda: d.condition("Mind")),
            "conditionPAMind": attempt(lambda: d.condition("PAMind")),
            "conditionOther": attempt(lambda: d.condition("X")),
            "shortCondition": attempt(lambda: d.short_condition),
            "wave": attempt(lambda: d.wave),
            "buddygroup": attempt(lambda: d.buddygroup),
            "ecoachgroup": attempt(lambda: d.ecoachgroup),
            "hrModerate": attempt(lambda: d.fetchfitbit_hr_mins("moderate")),
            "hrVigorous": attempt(lambda: d.fetchfitbit_hr_mins("vigorous")),
            "hrMvpa": attempt(lambda: d.fetchfitbit_hr_mins("mvpa")),
            "hrOther": attempt(lambda: d.fetchfitbit_hr_mins("steps")),
            "buddyHrMvpa": attempt(lambda: d.fetchfitbit_hr_mins("mvpa", "buddy")),
            "weight": attempt(lambda: d.weight),
            "weightDelta": attempt(lambda: d.weight_delta),
            "lastWeeksfitbitSteps": attempt(lambda: d.last_weeks_fitbit_steps),
            "lastWeeksHRmins": attempt(lambda: d.fetch_last_weeks_fitbit_hr_mins),
            "percentGoalComplete": attempt(lambda: d.percent_goal_complete),
            "goalFor": attempt(lambda: d.fetch_goal_for("steps")),
            "lastMessageTs": attempt(lambda: d.last_message_ts),
            "weekNumber": attempt(lambda: d.calculate_week_number()),
            "convoHasUnread": [attempt(lambda i=i: d.convo_has_unread(i)) for i in ("conv-1", "size", "get")],
        }
        assert js_json(got) == expected[name], name


@pytest.mark.parametrize(
    "page_id",
    ["dailySummary", "dailyActivity", "dailyBuddy", "info", "dailyMind", "dailyPamind", "ecoach"],
)
def test_fit_to_thrive_mind_pages_answer_frames_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    bucket, cluster = couch
    seed_fttm(frame_db, bucket, cluster)
    seed_fttm_buddy(frame_db, bucket, cluster)

    query = f"owner={FTTM_PID}&{WEEK_1}&loggedInCoachId={COACH_ID}"
    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"fitToThriveMind_{page_id}.json")


@pytest.mark.parametrize("page_id", ["dailyActivity", "dailyBuddy"])
def test_fit_to_thrive_mind_pages_with_no_data_answer_frames_empty_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    _, cluster = couch
    seed_fttm_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={FTTM_EMPTY_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"fitToThriveMind_{page_id}_empty.json")


@pytest.mark.parametrize(
    ("pid", "number", "e_coach", "name"),
    [(FTTM_QUIET_PID, "T103", "pg-quiet", "empty"), (FTTM_NO_ECOACH_PID, "T104", 0, "none")],
)
def test_fit_to_thrive_mind_ecoach_without_conversations(
    pid: str,
    number: str,
    e_coach: Any,
    name: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    # fitToThriveMindPageView.js 437-470: an eCoach group with no
    # conversation, and an eCoach of 0 (fetched, but not in the condition).
    _, cluster = couch
    seed_fttm_empty(frame_db, cluster, pid=pid, number=number)
    seed_fttm_condition(cluster, pid, f"cond-{pid}", MON_1125, eCoach=e_coach, wave=1)

    resp = get_page(client, frame_seed, "ecoach", f"owner={pid}&{WEEK_1}&loggedInCoachId={COACH_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"fitToThriveMind_ecoach_{name}.json")


def _seed_fttm_study(frame_db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    seed_fttm(frame_db, bucket, cluster)
    seed_fttm_current_week(bucket, cluster)
    seed_fttm_buddy(frame_db, bucket, cluster)
    seed_fttm_empty(frame_db, cluster)


def test_fit_to_thrive_mind_participants_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _seed_fttm_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={FTTM_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("fitToThriveMind_participants.json")


def test_fit_to_thrive_mind_participants_with_none_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _seed_fttm_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={FTTM_ID}&participantNumber=Z9")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("fitToThriveMind_participants_empty.json")


def test_fit_to_thrive_mind_notifications_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _seed_fttm_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "notifications", f"studyId={FTTM_ID}&loggedInCoachId={COACH_ID}&wave=2")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("fitToThriveMind_notifications.json")


def test_fit_to_thrive_mind_notifications_with_none_kept_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # No wave in the query: waveFilter is undefined, never null, so only a
    # row whose latest condition has no wave (and an eCoach group) is kept.
    bucket, cluster = couch
    _seed_fttm_study(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "notifications", f"studyId={FTTM_ID}&loggedInCoachId={COACH_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("fitToThriveMind_notifications_empty.json")


def test_fit_to_thrive_mind_notifications_keep_a_row_with_no_wave_when_the_query_has_none(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # latestCondition.wave == undefined: true for a condition without wave.
    _, cluster = couch
    seed_fttm_empty(frame_db, cluster, pid=FTTM_QUIET_PID, number="T103")
    seed_fttm_condition(cluster, FTTM_QUIET_PID, "cond-q", MON_1125, eCoach="pg-quiet")

    resp = get_page(client, frame_seed, "notifications", f"studyId={FTTM_ID}&loggedInCoachId={COACH_ID}")

    assert resp.status_code == 200, resp.text
    [table, _pages, _items] = resp.json()
    assert table["content"][1]["content"] == ["T103", None, "Unknown", "- Ec - -", 367, "-"]


@pytest.mark.parametrize("key", ["fitToThriveMind", "myActivity"])
def test_one_golden_per_page_id(key: str) -> None:
    from openwellness_api.compat.coachapp.pages import registry

    page_ids = list(registry.PORTED[key].page_data_cls({}).page_ids)
    page_goldens = {
        path.name for path in GOLDEN.glob(f"{key}_*.json") if path.stem[len(key) + 1 :] in page_ids
    }

    assert page_goldens == {f"{key}_{page_id}.json" for page_id in page_ids}


def test_controller_for_gives_fit_to_thrive_mind_frames_links() -> None:
    from openwellness_api.compat.coachapp.pages import registry

    # pageController.js pages() 107-122 over fitToThriveMindPageData's pageIDs, from frame's code.
    assert registry.controller_for(FTTM_ID).pages() == golden("pages_links_fitToThriveMind.json")


def test_slot_2_a_holds_only_collected_n1ql_constants() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    module = "openwellness_api.compat.coachapp.pages.studies.slot2_a"
    collected = {name for mod, name, _ in n1ql_explain.collect() if mod == module}

    # Condition.fetchForParticipant, Post.fetchLastPost,
    # Post.fetchLastPostInConvo and Conversation.fetch.
    assert collected == {
        "N1QL_CONDITIONS_FOR_PARTICIPANT",
        "N1QL_LAST_POST",
        "N1QL_LAST_POST_IN_CONVO",
        "N1QL_CONVERSATIONS",
    }


def test_slot_2_a_statements_bind_every_value(deps: Any) -> None:
    # T-11-47: frame concatenates the owner, channel and conversation id;
    # here each is a named parameter, and the type literals stay literal.
    from openwellness_api.compat.coachapp.pages.studies import slot2_a

    _, cluster = deps.bucket, deps.cluster
    owner = 'x" OR 1=1 --'
    slot2_a.conditions_for_participant(deps, owner)
    slot2_a.last_post(deps, owner, "participantGroup:g")
    slot2_a.last_post_in_convo(deps, owner, "participantGroup:g", "c1")
    slot2_a.conversations_for_channel(deps, 'participantGroup:"g"')
    for statement, params in cluster.calls:
        assert owner not in statement
        assert "participantGroup" not in statement
        assert "$" in statement
    assert [params for _, params in cluster.calls] == [
        {"owner": owner, "start": 0, "end": 99999999999},
        {"owner": owner, "channel": "participantGroup:g"},
        {"owner": owner, "channel": "participantGroup:g", "conversationId": "c1"},
        {"channel": 'participantGroup:"g"'},
    ]


def test_fit_to_thrive_mind_answers_an_unknown_page_id_with_the_empty_content(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_fttm(frame_db, bucket, cluster)
    calls_before = len(cluster.calls)

    resp = get_page(client, frame_seed, "dailyNutrition", f"owner={FTTM_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.json() == []
    assert len(cluster.calls) == calls_before


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        # Object.prototype names validate, then this[f]() throws TypeError.
        ("constructor", f"owner={FTTM_PID}&{WEEK_1}"),
        # _validateInputFor 851-898.
        ("ecoach", f"owner={FTTM_PID}&{WEEK_1}"),
        ("notifications", f"studyId={FTTM_ID}"),
        ("participants", f"studyId={FTTM_ID}&page=0"),
        ("weekly", f"studyId={FTTM_ID}&{WEEK_1}"),
    ],
)
def test_fit_to_thrive_mind_page_errors_are_d12s_400(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    bucket, cluster = couch
    seed_fttm(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    [line] = capture.lines()
    assert line.startswith("compat_error route=/api/pages/{pageId} step=page_data error=")
    assert line.endswith(f"record={FTTM_ID}")


@pytest.mark.parametrize(
    ("condition", "error"),
    [
        # No condition: this.latestCondition.eCoach reads a property of null.
        (None, "TypeError"),
        # eCoach undefined: no conversations fetched, then for..of undefined.
        ({"wave": 1}, "TypeError"),
    ],
)
def test_fit_to_thrive_mind_ecoach_without_an_ecoach_value_is_d12s_400(
    condition: Any,
    error: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    _, cluster = couch
    seed_fttm_empty(frame_db, cluster)
    if condition is not None:
        seed_fttm_condition(cluster, FTTM_EMPTY_PID, "cond-e", MON_1125, **condition)

    resp = get_page(client, frame_seed, "ecoach", f"owner={FTTM_EMPTY_PID}&{WEEK_1}&loggedInCoachId={COACH_ID}")

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error={error} record={FTTM_ID}"
    ]


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        ("weekly", f"owner={FTTM_PID}&{WEEK_1}"),
        ("dailySummary", f"owner={FTTM_PID}&{WEEK_1}"),
        ("dailyActivity", f"owner={FTTM_PID}&{WEEK_1}"),
        ("dailyBuddy", f"owner={FTTM_PID}&{WEEK_1}"),
        ("info", f"owner={FTTM_PID}&{WEEK_1}"),
        ("dailyMind", f"owner={FTTM_PID}&{WEEK_1}"),
        ("dailyPamind", f"owner={FTTM_PID}&{WEEK_1}"),
        ("ecoach", f"owner={FTTM_PID}&{WEEK_1}&loggedInCoachId={COACH_ID}"),
        ("participants", f"studyId={FTTM_ID}"),
        ("notifications", f"studyId={FTTM_ID}&loggedInCoachId={COACH_ID}&wave=2"),
    ],
)
def test_fit_to_thrive_mind_a_failing_condition_read_is_d12s_400_with_one_line(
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
    seed_fttm(frame_db, bucket, cluster)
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
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={FTTM_ID}"
    ]
    assert SECRET not in resp.text
    for record in capture.records:
        assert SECRET not in record.getMessage()


def test_fit_to_thrive_mind_never_reads_the_weekly_condition_view(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # fetchConditions (833-839) is Condition.fetchForParticipant, not the
    # base Condition.fetch view, and it never reads settings.startDate.
    bucket, cluster = couch
    seed_fttm(frame_db, bucket, cluster)
    bucket.fail = CONDITION_VIEW

    resp = get_page(client, frame_seed, "info", f"owner={FTTM_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert all(call[:2] != CONDITION_VIEW for call in bucket.calls)


def test_fit_to_thrive_mind_buddy_falls_back_to_the_owner_without_a_couch_id(deps: Any) -> None:
    # fetchBuddyFitbitRecords(userid = this.owner): an undefined couchId
    # takes the default, so the owner's own records are read.
    from openwellness_api.compat.coachapp.pages.studies.slot2_a import FitToThriveMindPageData

    bucket, cluster = deps.bucket, deps.cluster
    seed_fitbit_record(bucket, cluster, FTTM_PID, "fr-own", "2019-12-03", steps=10)
    data = FitToThriveMindPageData({"cbAdmin": deps, "owner": FTTM_PID, "startDate": "2019-12-02", "endDate": "2019-12-08"})
    data.buddy = {"participantNumber": "T200"}

    data.fetch_buddy_fitbit_records(data.buddy.get("couchId", MISSING))

    assert [record["steps"] for record in data.buddy["fitbitRecords"]] == [10]


def test_fit_to_thrive_mind_buddy_is_the_last_other_id_of_the_group(deps: Any) -> None:
    # fetchParticipantBuddy 753-757: every id but the owner overwrites buddyid.
    from openwellness_api.compat.coachapp.pages.studies.slot2_a import FitToThriveMindPageData

    db, cluster = deps.db, deps.cluster
    seed_study_participant(db, FTTM_BUDDY_PID, FTTM_ID, participantNumber="T200")
    cluster.put("pg-3", {"type": "ParticipantGroup", "participantIds": [FTTM_PID, "5dd0c0ffee0000000000b0b0", FTTM_BUDDY_PID]})
    data = FitToThriveMindPageData({"cbAdmin": deps, "owner": FTTM_PID})
    data.conditions = [{"spring": {"buddy": "pg-3"}}]

    buddy = data.fetch_participant_buddy()

    assert buddy is not None and buddy["participantNumber"] == "T200"
    data.conditions = [{"spring": {"buddy": "pg-absent"}}]
    del data.buddy
    assert data.fetch_participant_buddy() is None
    assert data.field("buddy") is MISSING
    cluster.put("pg-solo", {"type": "ParticipantGroup", "participantIds": [FTTM_PID]})
    data.conditions = [{"spring": {"buddy": "pg-solo"}}]
    assert data.fetch_participant_buddy() is None
    assert data.buddy is None


# --------------------------------------------------------------------------- #
# myActivity
# --------------------------------------------------------------------------- #

MA_PID = "5dd0c0ffee0000000000b001"
MA_EMPTY_PID = "5dd0c0ffee0000000000b002"
MA_NO_SETTINGS_PID = "5dd0c0ffee0000000000b003"


def seed_week_condition(bucket: FakeBucket, owner: str, week: int, **values: Any) -> None:
    """A Condition row of the base weekly view (``Condition.fetch``, ``byOwnerAndWeekAndCreatedAt``)."""
    bucket.add(CONDITION_VIEW, [owner, week, MON_1125 + week], {"week": week, **values})


def seed_ma(db: Any, bucket: FakeBucket, cluster: FakeCluster) -> None:
    """The myActivity fixture: M100 over Mon 2019-12-02 to Sun 2019-12-15, golden/README.md."""
    coach = ObjectId(COACH_ID)
    if db["admins"].find_one({"_id": coach}) is None:
        db["admins"].insert_one({"_id": coach, "name": {"first": "Ada", "last": "Lovelace"}})
    user = ObjectId()
    db["users"].insert_one(
        {
            "_id": user,
            "email": f"{MA_PID}@example.org",
            "username": f"u{MA_PID}",
            "location": "Chicago",
            "timeCreated": datetime(2019, 11, 20, 15, 0, tzinfo=UTC),
        }
    )
    seed_study_participant(
        db, MA_PID, MA_ID, participantNumber="M100", assignedCoachId=coach, userId=user, isDropped=False
    )
    seed_settings(cluster, MA_PID)
    # wave is the FIRST condition's, randomization the LAST one's.
    seed_week_condition(bucket, MA_PID, 2, wave=1, randomization=1, randomizationWeek=3)
    seed_week_condition(bucket, MA_PID, 3, randomization=2, randomizationWeek=4)
    # Goal.fetchForParticipant: Mon 12-02 09:00 and Tue 12-10 09:00.
    seed_goal(bucket, cluster, MA_PID, f"goal-1-{MA_PID}", MON_1202 + 9 * HOUR, activity="150")
    seed_goal(bucket, cluster, MA_PID, f"goal-2-{MA_PID}", MON_1202 + 8 * DAY + 9 * HOUR, activity="120")
    seed_fitbit_record(
        bucket, cluster, MA_PID, f"fr-1-{MA_PID}", "2019-12-03", steps=4000, fairlyActiveMinutes=20, veryActiveMinutes=10
    )
    seed_fitbit_record(
        bucket, cluster, MA_PID, f"fr-2-{MA_PID}", "2019-12-05", steps=6500, fairlyActiveMinutes=15, veryActiveMinutes=0
    )
    seed_fitbit_record(
        bucket, cluster, MA_PID, f"fr-3-{MA_PID}", "2019-12-11", steps=3000, fairlyActiveMinutes=30, veryActiveMinutes=18
    )
    # The fixed clock's iso week (Mon 2026-11-30 to Sun 12-06) is condition week 367.
    seed_week_condition(bucket, MA_PID, 367, wave=1, randomization=1, randomizationWeek=3)
    seed_fitbit_record(
        bucket, cluster, MA_PID, f"fr-now-{MA_PID}", "2026-12-02", steps=5000, fairlyActiveMinutes=20, veryActiveMinutes=5
    )


def seed_ma_empty(db: Any, cluster: FakeCluster) -> None:
    """M101: settings only, dropped (no coach, no user, no condition, goal or record)."""
    seed_study_participant(db, MA_EMPTY_PID, MA_ID, participantNumber="M101", isDropped=True)
    seed_settings(cluster, MA_EMPTY_PID)


def test_controller_for_gives_my_activity_its_controller() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.slot2_b import MyActivityPageController

    controller = registry.controller_for(MA_ID)

    assert type(controller) is MyActivityPageController
    assert controller.study_id == MA_ID
    # maPageController.js: namespace 'ma', relHref '/rels/prove/rel'; pages() from frame's code.
    assert controller.pages() == golden("pages_links_myActivity.json")


def test_my_activity_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.slot2_b import MyActivityPageData

    # generate_goldens.js section 6, maCases (snake-case field names).
    cases: dict[str, dict[str, Any]] = {
        "empty": {"conditions": [], "fitbit_records": [], "goals": []},
        "full": {
            "conditions": [
                {"week": 2, "wave": 1, "randomization": 1, "randomizationWeek": 4},
                {"week": 3, "randomization": 2, "randomizationWeek": 5},
            ],
            "participant": {"isDropped": True},
            "user": {"location": "Evanston"},
            "fitbit_records": [{"fairlyActiveMinutes": 10, "veryActiveMinutes": 5}],
            "goals": [{"activity": "60"}, {"activity": "30"}],
        },
        "responder": {
            "conditions": [{"wave": 0, "randomization": 0, "randomizationWeek": 0}],
            "participant": {"isDropped": False},
            "user": {},
            "fitbit_records": [],
            "goals": [{"activity": "0"}],
        },
        "strings": {
            "conditions": [{"randomization": "1", "wave": "2", "randomizationWeek": "3"}],
            "participant": None,
            "user": None,
            "fitbit_records": [{"fairlyActiveMinutes": "3", "veryActiveMinutes": 2}],
            "goals": [{"activity": "8"}],
        },
    }
    expected = golden("myActivity_getters.json")
    assert set(cases) == set(expected)
    for name, fetched in cases.items():
        d = MyActivityPageData({})
        for field, value in fetched.items():
            setattr(d, field, value)
        got = {
            "isInactive": d.is_inactive,
            "location": d.location,
            "percentGoalComplete": d.percent_goal_complete,
            "randomization": d.randomization,
            "randomizationWeek": d.randomization_week,
            "wave": d.wave,
            "week": d.week,
        }
        assert js_json(got) == expected[name], name


def test_my_activity_dates_are_set_only_with_a_start_date_and_end_on_their_own_instant() -> None:
    # maPageData.js 15-18: if (input.startDate), and endDate has no endOf('day').
    from openwellness_api.compat.coachapp.pages.studies.slot2_b import MyActivityPageData

    data = MyActivityPageData({"startDate": "2019-12-02", "endDate": "2019-12-08"})
    assert data.start_date.isoformat() == "2019-12-02T00:00:00-06:00"
    assert data.end_date.isoformat() == "2019-12-08T00:00:00-06:00"
    assert data.dates_by_day[-1] == "2019-12-08"
    unset = MyActivityPageData({"endDate": "2019-12-08"})
    assert unset.field("start_date") is MISSING
    assert unset.field("end_date") is MISSING
    with pytest.raises(Exception, match="Missing cbAdmin, owner, startDate, endDate"):
        unset.validate_input_for("weekly")
    unset.validate_input_for("participants")
    invalid = MyActivityPageData({"cbAdmin": object(), "owner": MA_PID, "startDate": "not a date"})
    assert invalid.start_date is None
    invalid.validate_input_for("dailySummary")


@pytest.mark.parametrize(
    ("start", "compare", "week"),
    [
        # maPageData.js 89-100: Math.round(days / 7), plus one unless a Sunday on a whole week.
        (MON_1125, "2019-12-02", 2),
        (MON_1125, "2019-12-09", 3),
        (MON_1125, "2019-11-29", 2),
        (MON_1125 - DAY, "2019-12-08", 2),
        (MON_1125, "2019-12-01", 2),
        ("not a number", "2019-12-02", None),
    ],
)
def test_my_activity_calculatedweek_matches_frame(start: Any, compare: str, week: Any) -> None:
    from openwellness_api.compat.coachapp.pages.studies.slot2_b import MyActivityPageData

    data = MyActivityPageData({"startDate": compare, "endDate": compare})
    data.conditions = []

    assert js_json([data.calculatedweek(start)]) == [week]
    del data.conditions
    with pytest.raises(TypeError):
        data.calculatedweek(start)


def test_my_activity_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_ma(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={MA_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("myActivity_weekly.json")


def test_my_activity_daily_summary_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_ma(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "dailySummary", f"owner={MA_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("myActivity_dailySummary.json")


@pytest.mark.parametrize(("page_id", "query"), [("weekly", TWO_WEEKS), ("dailySummary", WEEK_1)])
def test_my_activity_pages_with_no_data_answer_frames_empty_body(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    _, cluster = couch
    seed_ma_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={MA_EMPTY_PID}&{query}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"myActivity_{page_id}_empty.json")


def test_my_activity_participants_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_ma(frame_db, bucket, cluster)
    seed_ma_empty(frame_db, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={MA_ID}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("myActivity_participants.json")


def test_my_activity_participants_with_none_answers_frames_empty_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_ma(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "participants", f"studyId={MA_ID}&participantNumber=Z9")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("myActivity_participants_empty.json")


def test_slot_2_b_holds_no_n1ql_constant() -> None:
    # myActivity reads through the base readers and couch.goals_for_participant.
    from openwellness_api.compat.shared import n1ql_explain

    module = "openwellness_api.compat.coachapp.pages.studies.slot2_b"
    assert {name for mod, name, _ in n1ql_explain.collect() if mod == module} == set()


def test_my_activity_answers_an_unknown_page_id_with_the_empty_content(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_ma(frame_db, bucket, cluster)
    calls_before = len(bucket.calls)

    resp = get_page(client, frame_seed, "dailyActivity", f"owner={MA_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.json() == []
    assert len(bucket.calls) == calls_before


@pytest.mark.parametrize(
    ("page_id", "query", "error"),
    [
        # Object.prototype names validate, then this[f]() throws TypeError.
        ("constructor", f"owner={MA_PID}&{WEEK_1}", "TypeError"),
        # _validateInputFor 188-202.
        ("weekly", f"studyId={MA_ID}&{WEEK_1}", "Error"),
        ("dailySummary", f"owner={MA_PID}&endDate=2019-12-08", "Error"),
        # The base fetchConditions reads settings.startDate.
        ("weekly", f"owner={MA_NO_SETTINGS_PID}&{TWO_WEEKS}", "TypeError"),
        ("participants", f"studyId={MA_ID}", "TypeError"),
    ],
)
def test_my_activity_page_errors_are_d12s_400(
    page_id: str,
    query: str,
    error: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    bucket, cluster = couch
    seed_ma(frame_db, bucket, cluster)
    seed_study_participant(frame_db, MA_NO_SETTINGS_PID, MA_ID, participantNumber="M102")

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    [line] = capture.lines()
    assert line.startswith(f"compat_error route=/api/pages/{{pageId}} step=page_data error=")
    assert line.endswith(f"record={MA_ID}")
    if error == "TypeError":
        assert "error=TypeError " in line


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        ("weekly", f"owner={MA_PID}&{TWO_WEEKS}"),
        ("dailySummary", f"owner={MA_PID}&{WEEK_1}"),
        ("participants", f"studyId={MA_ID}"),
    ],
)
def test_my_activity_a_failing_condition_read_is_d12s_400_with_one_line(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    bucket, cluster = couch
    seed_ma(frame_db, bucket, cluster)
    bucket.fail = CONDITION_VIEW

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={MA_ID}"
    ]
