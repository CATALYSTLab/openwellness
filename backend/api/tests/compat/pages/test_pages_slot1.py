"""D-26 slot 1: the evo and stellar study page controllers (11-14).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/evo/`` (``evPageController.js``,
``evPageData.js``, ``evPageView.js``) and ``api/server/models/pages/stellar/``
(``stellarPageController.js``, ``stellarPageData.js``, ``stellarPageView.js``),
over the base classes ``pageController.js``, ``pageData.js`` and
``pageView.js``.

Every page id of each controller answers frame's body, proven by one golden
per page id (``golden/<key>_<pageId>.json``) plus an empty-data golden where
the JS has an empty branch. The page goldens are derived by hand from the
fixtures below (every row passes through Moment, which the golden generator
stubs); ``golden/README.md`` derives each one with line citations.
``pages_links_<key>.json`` and ``<key>_getters.json`` come from frame's own
classes, run by ``golden/generate_goldens.js`` section 5.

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
EVO_ID = STUDY_KEYS_ENV["evoId"]
STELLAR_ID = STUDY_KEYS_ENV["stellarId"]
SECRET = "secret slot failure text"
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)

# The participants' Mongo ids; each one's couchId is the same hex (frame's
# coachapp sends couchId as ``owner``).
EVO_PID = "5dd0c0ffee0000000000e001"
EVO_TZ_PID = "5dd0c0ffee0000000000e002"
EVO_EMPTY_PID = "5dd0c0ffee0000000000e003"

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the intervention start
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
DAY = 86400

CONDITION_VIEW = ("condition", "byOwnerAndWeekAndCreatedAt")
USER_FOOD_VIEW = ("userFood", "byOwnerAndDateEatenAndCreatedAt")
ACTIVITY_VIEW = ("physicalActivity", "allByOwnerAndDateOfActivityAndCreatedAt")
GOAL_VIEW = ("goal", "byOwnerAndStartDateAndCreatedAt")
FITBIT_RECORD_VIEW = ("fitbitRecord", "byOwnerAndFitbitDateAndCreatedAt")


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


def seed_condition(bucket: FakeBucket, owner: str, week: int, **values: Any) -> None:
    bucket.add(CONDITION_VIEW, [owner, week, MON_1125 + week], {"week": week, **values})


def seed_food(bucket: FakeBucket, owner: str, eaten_at: int, **values: Any) -> None:
    bucket.add(USER_FOOD_VIEW, [owner, eaten_at, eaten_at + 1], {"eatenAt": eaten_at, **values})


def seed_activity(
    bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, date: int, met: Any, **values: Any
) -> None:
    bucket.add(ACTIVITY_VIEW, [owner, date, date + 1], {"date": date, **values}, id=doc_id)
    cluster.put(doc_id, {"type": "PhysicalActivity", "owner": owner, "date": date, "met": met, **values})


def seed_goal(bucket: FakeBucket, cluster: FakeCluster, owner: str, doc_id: str, start: int, **values: Any) -> None:
    bucket.add(GOAL_VIEW, [owner, start, start + 1], {"id": doc_id})
    cluster.put(doc_id, {"type": "Goal", "owner": owner, "startDate": start, **values})


def seed_weight(cluster: FakeCluster, owner: str, doc_id: str, created: int, weight: Any) -> None:
    """A manual Weight; ``createdAtTzOffset`` CST, so its ``ymd`` is the CST date."""
    cluster.put(
        doc_id,
        {"type": "Weight", "owner": owner, "createdAt": created, "createdAtTzOffset": -21600, "weight": weight},
    )


def seed_evo(db: Any, bucket: FakeBucket, cluster: FakeCluster, pid: str = EVO_PID, **participant: Any) -> None:
    """The evo fixture: two weeks (Mon 2019-12-02 to Sun 2019-12-15), golden/README.md."""
    seed_study_participant(db, pid, EVO_ID, participantNumber="E100", startWeight=200, **participant)
    # Mon 12-02 09:00
    seed_goal(bucket, cluster, pid, f"goal-{pid}", MON_1202 + 32400, calories=1500, fat=50, weight=190, activity="150")
    # Tue 12-03 07:00 and Fri 12-06 07:30
    seed_weight(cluster, pid, f"weight-1-{pid}", MON_1202 + DAY + 25200, 198.4)
    seed_weight(cluster, pid, f"weight-2-{pid}", MON_1202 + 4 * DAY + 27000, 197)
    seed_settings(cluster, pid)
    seed_condition(
        bucket, pid, 2, appGroup=0, coaching=0, mealReplacements=0, notificationGroup=1, weightDelta=-1.5
    )
    seed_condition(
        bucket, pid, 3, appGroup=1, coaching=1, mealReplacements=1, notificationGroup=2, weightDelta=-2.25
    )
    seed_condition(
        bucket, pid, 4, appGroup=0, coaching=0, mealReplacements=1, notificationGroup=0, weightDelta=0.5
    )
    # Tue 12-03 12:30, Thu 12-05 08:15, Wed 12-11 19:00
    seed_food(bucket, pid, MON_1202 + DAY + 45000, name="Oatmeal", calories=500.4, fat=20)
    seed_food(bucket, pid, MON_1202 + 3 * DAY + 29700, name="Salad", calories=250, fat=10.6)
    seed_food(bucket, pid, MON_1202 + 9 * DAY + 68400, name="Pasta", calories=1000, fat=40)
    # Wed 12-04 07:00 (MET 4), Sat 12-07 10:00 (MET 2), Tue 12-10 18:00 (MET 3.5)
    seed_activity(bucket, cluster, pid, f"act-a-{pid}", MON_1202 + 2 * DAY + 25200, 4, mvpa=30, paName="Walking", steps=3000)
    seed_activity(bucket, cluster, pid, f"act-b-{pid}", MON_1202 + 5 * DAY + 36000, 2, mvpa=15, paName="Yoga")
    seed_activity(bucket, cluster, pid, f"act-c-{pid}", MON_1202 + 8 * DAY + 64800, 3.5, mvpa=45, paName="Running")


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


def test_slot_1_keys_are_ported_and_nothing_else_is_assumed() -> None:
    from openwellness_api.compat.coachapp.pages import registry

    assert "evo" in registry.PORTED
    assert set(registry.PORTED) <= {name for name, _ in registry.STUDY_KEYS}


def test_controller_for_gives_evo_its_controller_and_frames_links() -> None:
    from openwellness_api.compat.coachapp.pages import registry
    from openwellness_api.compat.coachapp.pages.studies.slot1_a import EvoPageController

    controller = registry.controller_for(EVO_ID)

    assert type(controller) is EvoPageController
    assert controller.study_id == EVO_ID
    assert controller.namespace == "ev"
    # pageController.js pages() 107-122 over evPageData's pageIDs, from frame's code.
    assert controller.pages() == golden("pages_links_evo.json")


def _page_data_cls(key: str) -> Any:
    from openwellness_api.compat.coachapp.pages import registry

    return registry.PORTED[key].page_data_cls


@pytest.mark.parametrize("key", ["evo"])
def test_one_golden_per_page_id(key: str) -> None:
    page_ids = list(_page_data_cls(key)({}).page_ids)
    page_goldens = {
        path.name for path in GOLDEN.glob(f"{key}_*.json") if path.stem[len(key) + 1 :] in page_ids
    }

    assert page_goldens == {f"{key}_{page_id}.json" for page_id in page_ids}


def test_slot_1_modules_hold_only_collected_n1ql_constants() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    studies = "openwellness_api.compat.coachapp.pages.studies"
    collected = {(module, name) for module, name, _ in n1ql_explain.collect() if module.startswith(studies)}

    # evo runs no statement of its own (its reads are the base readers).
    assert {name for module, name in collected if module == f"{studies}.slot1_a"} == set()


# --------------------------------------------------------------------------- #
# evo
# --------------------------------------------------------------------------- #


def test_evo_weekly_answers_frames_body(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_evo(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "weekly", f"owner={EVO_PID}&startDate=2019-12-02&endDate=2019-12-15")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("evo_weekly.json")


def test_evo_getters_match_frame() -> None:
    from openwellness_api.compat.coachapp.pages.studies.slot1_a import EvoPageData

    cases = golden("evo_getters.json")
    fetched: dict[str, dict[str, Any]] = {
        "empty": {"conditions": [], "foods": [], "weights": []},
        "runIn": {
            "conditions": [
                {"week": 2, "appGroup": 0, "coaching": 0, "mealReplacements": 0, "notificationGroup": 1, "weightDelta": -1.5}
            ],
            "foods": [{"calories": 500.4, "fat": 20}, {"calories": 250, "fat": 10.6}],
            "weights": [{"weight": 180.2}, {"weight": 179.6}],
        },
        "app": {
            "conditions": [
                {"week": 2, "appGroup": 3, "weightDelta": 2},
                {"week": 3, "appGroup": 1, "coaching": 1, "mealReplacements": 1, "notificationGroup": 2},
            ],
            "foods": [{"calories": "12", "fat": 1}],
            "weights": [],
        },
        "unknown": {
            "conditions": [{"week": 4, "appGroup": 2}, {"week": 5, "appGroup": 9}],
            "foods": [{"name": "no numbers"}],
            "weights": [{}],
        },
        "noGroup": {"conditions": [{"week": 6, "appGroup": "1"}], "foods": [], "weights": [{"weight": 0}]},
    }
    assert set(fetched) == set(cases)
    for name, values in fetched.items():
        data = EvoPageData({})
        for field, value in values.items():
            setattr(data, field, value)
        got = {
            "calories": data.calories,
            "fat": data.fat,
            "condition": data.condition,
            "group": data.group,
            "weight": data.weight,
            "coaching": data.coaching,
            "mealReplacements": data.meal_replacements,
            "notificationGroup": data.notification_group,
            "weightDelta": data.weight_delta,
        }
        assert js_json(got) == cases[name], name


WEEK_1 = "startDate=2019-12-02&endDate=2019-12-08"


@pytest.mark.parametrize("page_id", ["dailySummary", "dailyNutrition", "dailyActivity"])
def test_evo_daily_pages_answer_frames_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    bucket, cluster = couch
    seed_evo(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, f"owner={EVO_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"evo_{page_id}.json")


def test_evo_daily_nutrition_in_the_participant_zone(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # evPageData.js 247-288 and evPageView.js 132-206 with participant.tz:
    # the parent's foods and each chart day move to the zone's days, the
    # chart labels stay on the process zone's clock (a day early here).
    bucket, cluster = couch
    seed_evo(frame_db, bucket, cluster, pid=EVO_TZ_PID, tz="America/New_York")
    # Mon 12-09 07:00 EST: inside the zone's end of day, past the CST window.
    seed_food(bucket, EVO_TZ_PID, MON_1202 + 7 * DAY + 21600, name="Bagel", calories=300, fat=5)

    resp = get_page(client, frame_seed, "dailyNutrition", f"owner={EVO_TZ_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden("evo_dailyNutrition_tz.json")


@pytest.mark.parametrize("page_id", ["dailyNutrition", "dailyActivity"])
def test_evo_daily_pages_with_no_data_answer_frames_empty_body(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    _, cluster = couch
    seed_study_participant(frame_db, EVO_EMPTY_PID, EVO_ID, participantNumber="E101")
    seed_settings(cluster, EVO_EMPTY_PID)

    resp = get_page(client, frame_seed, page_id, f"owner={EVO_EMPTY_PID}&{WEEK_1}")

    assert resp.status_code == 200, resp.text
    assert resp.json() == golden(f"evo_{page_id}_empty.json")


def test_evo_daily_summary_in_run_in_has_no_goals_table(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # evPageView.js 56-81: group 0 (the latest condition, week 4, is Run In).
    bucket, cluster = couch
    seed_evo(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "dailySummary", f"owner={EVO_PID}&startDate=2019-12-09&endDate=2019-12-15")

    assert resp.status_code == 200, resp.text
    titles = [item.get("title") for item in resp.json()]
    assert titles == [
        "Participant Information",
        "Summary",
        "Nutrition",
        "Activity",
        "Week 3 - Day by Day Nutrition Summary",
        "Week 3 - Day by Day Activity Summary",
    ]


def test_evo_answers_an_unknown_page_id_with_the_empty_content(
    client: TestClient, frame_seed: FrameSeed, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_evo(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, "dailySleep", f"owner={EVO_PID}&{WEEK_1}")

    assert resp.status_code == 200
    assert resp.content == b"[]"
    assert bucket.calls == []
    assert cluster.calls == []


@pytest.mark.parametrize(
    ("page_id", "query"),
    [
        # _validateInputFor (evPageData.js 193-204): no owner.
        ("weekly", f"studyId={EVO_ID}&{WEEK_1}"),
        # pageIDs['constructor'] is Object's: this[f] is not a function.
        ("constructor", f"owner={EVO_PID}&{WEEK_1}"),
    ],
)
def test_evo_page_errors_are_d12s_400(
    page_id: str,
    query: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    bucket, cluster = couch
    seed_evo(frame_db, bucket, cluster)

    resp = get_page(client, frame_seed, page_id, query)

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    [line] = capture.lines()
    assert line.startswith("compat_error route=/api/pages/{pageId} step=page_data error=")
    assert line.endswith(f"record={EVO_ID}")


@pytest.mark.parametrize("page_id", ["weekly", "dailySummary", "dailyNutrition", "dailyActivity"])
def test_evo_a_failing_read_is_d12s_400_with_one_line(
    page_id: str,
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    bucket, cluster = couch
    seed_evo(frame_db, bucket, cluster)
    bucket.fail = CONDITION_VIEW

    resp = get_page(client, frame_seed, page_id, f"owner={EVO_PID}&{WEEK_1}")

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={EVO_ID}"
    ]
    assert "view engine down" not in resp.text
    for record in capture.records:
        assert "view engine down" not in record.getMessage()


def test_evo_with_no_user_settings_is_d12s_400(
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
    capture: _Capture,
) -> None:
    # fetchConditions reads this.settings.startDate: TypeError with none.
    seed_study_participant(frame_db, EVO_EMPTY_PID, EVO_ID, participantNumber="E101")

    resp = get_page(client, frame_seed, "dailyActivity", f"owner={EVO_EMPTY_PID}&{WEEK_1}")

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert capture.lines() == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=TypeError record={EVO_ID}"
    ]
