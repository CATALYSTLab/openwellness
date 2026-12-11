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
    coach = ObjectId("5dd0c0ffee00000000c0ac01")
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

    assert set(registry.PORTED) == {"evo", "stellar", "fitToThriveMind"}
    assert set(registry.PORTED) <= {name for name, _ in registry.STUDY_KEYS}
    assert len([name for name, _ in registry.STUDY_KEYS if name not in registry.PORTED]) == 10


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
