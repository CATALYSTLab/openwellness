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
    seed_fitbit_record,
    seed_fttm_condition,
    seed_goal,
    seed_google,
    seed_heart_record,
    seed_post,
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
        "fitForSurgery",
    }
    assert set(registry.PORTED) <= {name for name, _ in registry.STUDY_KEYS}
    unported = [name for name, _ in registry.STUDY_KEYS if name not in registry.PORTED]
    assert len(unported) == 7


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


def test_opt_to_move_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_o2m(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={O2M_PID}&{TWO_WEEKS}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("optToMove_weekly.json")
