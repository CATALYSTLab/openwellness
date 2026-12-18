"""frame's base PageData readers over Couchbase views (11-19, WINDOWS #13 part 1).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/pageData.js``
505-888 (the readers) and the Couchbase models they call under
``api/server/models/couchbase/`` (``base.js`` constructor 9-17 and
``topLevelProperties`` 81-92; ``couchbase-admin.js`` view options 11-65).

frame's base has no page ids, so no page golden proves these readers. The
route test drives them through ``GET /api/pages/{pageId}`` with a test-only
study controller in ``registry.PORTED``; the unit tests call each reader on a
``PageData`` built as the route builds one (``cbAdmin`` is the route's
``CompatDeps``) and assert the view frame issues from ``FakeBucket.calls``.

The process zone is America/Chicago (frame and ``ow_api`` read ``TZ`` from
the same ``.env``).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openwellness_api.compat.shared.joi import MISSING
from tests.compat.conftest import FrameSeed, fixed_clock
from tests.compat.pages.conftest import WELLS_ID, seed_participant
from tests.compat.pages.fake_couch import BUCKET, FakeBucket, FakeCluster

OWNER = "5a0c3e2b9f1d4c0012345678"
OTHER = "5a0c3e2b9f1d4c0087654321"
SECRET = "secret reader failure text"
PAGE_ERROR_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Page could not be generated."}'
)

# America/Chicago (CST, UTC-6).
MON_1125 = 1574661600  # Mon 2019-11-25 00:00, the intervention start
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
SUN_1208_END = 1575871199  # Sun 2019-12-08 23:59:59
NOW = fixed_clock().timestamp()  # Base's createdAt/updatedAt default (seconds)

USER_SLEEP_VIEW = ("userSleep", "byOwnerSleepDateAndCreatedAt")
CONDITION_VIEW = ("condition", "byOwnerAndWeekAndCreatedAt")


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


def _data(deps: Any, owner: Any = OWNER, start: int = MON_1202, end: int = SUN_1208_END) -> Any:
    """A base PageData as a study PageData sets it up before reading."""
    from openwellness_api.compat.coachapp.pages.moment import from_unix
    from openwellness_api.compat.coachapp.pages.page_data import PageData

    data = PageData({"studyId": WELLS_ID, "cbAdmin": deps})
    data.owner = owner
    data.start_date = from_unix(start)
    data.end_date = from_unix(end)
    return data


def _calls(bucket: FakeBucket) -> dict[tuple[str, str], dict[str, Any]]:
    return {(design, view): opts for design, view, opts in bucket.calls}


def _settings(cluster: FakeCluster, doc_id: str, owner: str, created: int, start: int, **extra: Any) -> None:
    cluster.put(
        doc_id,
        {"type": "UserSettings", "owner": owner, "createdAt": created, "startDate": start, **extra},
        rev=f"3-{doc_id}",
    )


# --------------------------------------------------------------------------- #
# Test-only study controller (never under src/)
# --------------------------------------------------------------------------- #


def _reader_controller() -> type[Any]:
    from openwellness_api.compat.coachapp.pages.controller import PageController
    from openwellness_api.compat.coachapp.pages.moment import from_unix
    from openwellness_api.compat.coachapp.pages.page_data import PageData
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    class _ReaderPageData(PageData):
        def __init__(self, page_input: dict[str, Any] | None = None) -> None:
            super().__init__(page_input)
            page_input = page_input or {}
            self.owner = page_input.get("owner", MISSING)
            self.start_date = from_unix(page_input.get("start", MISSING))
            self.end_date = from_unix(page_input.get("end", MISSING))

        def fetch_for(self, page_id: str) -> None:
            self.fetch_user_settings()
            self.fetch_conditions()
            self.fetch_user_sleep()

    class _ReaderPageView(PageView):
        def generate_content(self, page_id: str) -> Any:
            data = self.data
            return [
                {
                    "settings": data.field("settings"),
                    "conditions": data.field("conditions"),
                    "userSleep": data.field("user_sleep"),
                }
            ]

    class _ReaderController(PageController):
        namespace = "readers"
        page_data_cls = _ReaderPageData
        page_view_cls = _ReaderPageView

    return _ReaderController


@pytest.fixture
def ported(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from openwellness_api.compat.coachapp.pages import registry

    table: dict[str, Any] = {"wells": _reader_controller()}
    monkeypatch.setattr(registry, "PORTED", table)
    return table


@pytest.fixture
def client(
    frame_db: Any, couch: tuple[FakeBucket, FakeCluster], ported: dict[str, Any]
) -> Iterator[TestClient]:
    from openwellness_api.compat.shared.deps import CompatDeps
    from openwellness_api.main import create_app

    app = create_app()
    bucket, cluster = couch
    app.state.compat_deps = CompatDeps(db=frame_db, bucket=bucket, clock=fixed_clock, cluster=cluster)
    yield TestClient(app, raise_server_exceptions=False)


def _seed_reader_page(bucket: FakeBucket, cluster: FakeCluster, owner: str) -> None:
    _settings(cluster, "settings-old", owner, 100, MON_1202, label="old")
    _settings(cluster, "settings-new", owner, 200, MON_1125, label="new")
    _settings(cluster, "settings-other", OTHER, 300, MON_1202, label="other")
    bucket.add(CONDITION_VIEW, [owner, 2, 1575300000], {"week": 2, "condition": "A"})
    bucket.add(CONDITION_VIEW, [owner, 4, 1576300000], {"week": 4, "condition": "B"})
    bucket.add(CONDITION_VIEW, [OTHER, 2, 1575300000], {"week": 2, "condition": "X"})
    bucket.add(
        USER_SLEEP_VIEW,
        [owner, "2019-12-03", 1575400000],
        {"sleepDate": "2019-12-03", "hours": 7, "createdAt": 1575400000},
    )
    bucket.add(USER_SLEEP_VIEW, [owner, "2019-12-09", 1575900000], {"sleepDate": "2019-12-09", "hours": 9})
    bucket.add(USER_SLEEP_VIEW, [OTHER, "2019-12-04", 1575500000], {"sleepDate": "2019-12-04", "hours": 1})


# --------------------------------------------------------------------------- #
# Task 1 (tracer): settings, conditions and sleep end to end
# --------------------------------------------------------------------------- #


def test_a_study_page_data_serves_its_reads_through_the_route(
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    bucket, cluster = couch
    participant = seed_participant(frame_db, WELLS_ID)
    _seed_reader_page(bucket, cluster, participant)

    resp = client.get(
        f"/api/pages/readers?studyId={WELLS_ID}&owner={participant}&start={MON_1202}&end={SUN_1208_END}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 200, resp.text
    [page] = resp.json()
    # fetchUserSettings: the newest UserSettings' body (rows[0][bucket]).
    assert page["settings"] == {
        "type": "UserSettings",
        "owner": participant,
        "createdAt": 200,
        "startDate": MON_1125,
        "label": "new",
    }
    # fetchConditions: weeks 2..3 from the intervention start, grouped by week.
    assert page["conditions"] == [{"week": 2, "condition": "A"}]
    # fetchUserSleep: the row value as a UserSleep model object.
    assert page["userSleep"] == [
        {
            "owner": participant,
            "studyId": "",
            "updatedBy": participant,
            "createdAt": 1575400000,
            "updatedAt": NOW,
            "sleepDate": "2019-12-03",
            "hours": 7,
            "type": "UserSleep",
        }
    ]
    assert list(page["userSleep"][0]) == [
        "owner",
        "studyId",
        "updatedBy",
        "createdAt",
        "updatedAt",
        "sleepDate",
        "hours",
        "type",
    ]


class _SecretBucket(FakeBucket):
    """A view engine whose failure carries text no reply or log may hold."""

    def view_query(self, design: str, view: str, options: Any) -> Any:
        if (design, view) == USER_SLEEP_VIEW:
            raise RuntimeError(SECRET)
        return super().view_query(design, view, options)


def test_a_failing_read_is_d12s_400_with_one_compat_error_line(
    frame_db: Any,
    frame_seed: FrameSeed,
    ported: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    from openwellness_api.compat.shared.deps import CompatDeps
    from openwellness_api.main import create_app

    bucket, cluster = _SecretBucket(), FakeCluster()
    participant = seed_participant(frame_db, WELLS_ID)
    _seed_reader_page(bucket, cluster, participant)
    app = create_app()
    app.state.compat_deps = CompatDeps(db=frame_db, bucket=bucket, clock=fixed_clock, cluster=cluster)
    client = TestClient(app, raise_server_exceptions=False)
    header = frame_seed.root_session()

    with caplog.at_level(logging.DEBUG):
        resp = client.get(
            f"/api/pages/readers?owner={participant}&start={MON_1202}&end={SUN_1208_END}",
            headers={"Authorization": header},
        )

    assert resp.status_code == 400
    assert resp.content == PAGE_ERROR_BYTES
    assert SECRET not in resp.text
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [
        f"compat_error route=/api/pages/{{pageId}} step=page_data error=ReadFailed record={WELLS_ID}"
    ]
    assert SECRET not in caplog.text
    for record in caplog.records:
        assert SECRET not in record.getMessage()
        assert record.exc_text is None or SECRET not in record.exc_text


def test_fetch_user_settings_is_the_newest_body_of_the_owner(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages import couch as couch_reads

    _, cluster = couch
    _settings(cluster, "s-old", OWNER, 100, MON_1202)
    _settings(cluster, "s-new", OWNER, 200, MON_1125)
    _settings(cluster, "s-other", OTHER, 300, MON_1202)
    data = _data(deps)

    settings = data.fetch_user_settings()

    assert settings == {"type": "UserSettings", "owner": OWNER, "createdAt": 200, "startDate": MON_1125}
    assert data.settings is settings
    statement = couch_reads.N1QL_USER_SETTINGS.replace("{keyspace}", f"`{BUCKET}`")
    assert cluster.calls == [(statement, {"owner": OWNER})]


def test_fetch_user_settings_with_none_is_undefined(deps: Any) -> None:
    data = _data(deps)

    assert data.fetch_user_settings() is MISSING
    assert data.settings is MISSING


def test_fetch_conditions_reads_the_weeks_of_the_window(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _settings(cluster, "s", OWNER, 100, MON_1125)
    bucket.add(CONDITION_VIEW, [OWNER, 1, 1574700000], {"week": 1, "condition": "Z"})
    bucket.add(CONDITION_VIEW, [OWNER, 2, 1575300000], {"week": 2, "condition": "A"})
    bucket.add(CONDITION_VIEW, [OWNER, 3, 1575900000], {"week": 3, "condition": "B"})
    bucket.add(CONDITION_VIEW, [OWNER, 4, 1576500000], {"week": 4, "condition": "C"})
    bucket.add(CONDITION_VIEW, [OTHER, 2, 1575300000], {"week": 2, "condition": "X"})
    data = _data(deps)

    conditions = data.fetch_conditions()

    # Week 1 holds 11-25: 12-02 is week 2; Sun 12-08 23:59:59 is 13 days in,
    # Math.round(13 / 7) + 1 = week 3.
    assert conditions == [{"week": 2, "condition": "A"}, {"week": 3, "condition": "B"}]
    assert data.conditions is conditions
    assert data.settings["startDate"] == MON_1125
    opts = _calls(bucket)[CONDITION_VIEW]
    assert opts["startkey"] == [OWNER, 2, 0]
    assert opts["endkey"] == [OWNER, 3, 999999999999]
    assert opts["inclusive_end"] is True
    assert opts["group_level"] == 2
    assert opts["reduce"] is True
    assert "scan_consistency" not in opts


def test_fetch_conditions_reads_settings_only_when_unset(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    bucket.add(CONDITION_VIEW, [OWNER, 2, 1575300000], {"week": 2})
    data = _data(deps)
    data.settings = {"startDate": MON_1125}

    assert data.fetch_conditions() == [{"week": 2}]
    assert cluster.calls == []


def test_fetch_conditions_with_no_settings_is_a_type_error(deps: Any) -> None:
    data = _data(deps)

    with pytest.raises(TypeError):
        data.fetch_conditions()


def test_fetch_conditions_with_no_conditions_is_empty(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _settings(cluster, "s", OWNER, 100, MON_1125)

    assert _data(deps).fetch_conditions() == []


def test_fetch_user_sleep_issues_frames_view(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, _ = couch
    _seed_reader_page(bucket, FakeCluster(), OWNER)
    data = _data(deps)

    sleep = data.fetch_user_sleep()

    assert data.user_sleep is sleep
    assert [s["sleepDate"] for s in sleep] == ["2019-12-03"]
    assert all(s["owner"] == OWNER for s in sleep)
    opts = _calls(bucket)[USER_SLEEP_VIEW]
    assert opts["startkey"] == [OWNER, "2019-12-02", 0]
    assert opts["endkey"] == [OWNER, "2019-12-08", 99999999999999]
    assert opts["inclusive_end"] is True
    assert "scan_consistency" not in opts
    assert "reduce" not in opts
    assert "group_level" not in opts


def test_fetch_user_sleep_shape_takes_base_defaults(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, _ = couch
    bucket.add(USER_SLEEP_VIEW, [OWNER, "2019-12-04", 1], {"sleepDate": "2019-12-04", "type": "Old"})

    [sleep] = _data(deps).fetch_user_sleep()

    # Base: owner, studyId ('' from null), updatedBy, createdAt/updatedAt now;
    # then the value; then the class type (in the value's own key position).
    assert sleep == {
        "owner": OWNER,
        "studyId": "",
        "updatedBy": OWNER,
        "createdAt": NOW,
        "updatedAt": NOW,
        "sleepDate": "2019-12-04",
        "type": "UserSleep",
    }
    assert list(sleep) == ["owner", "studyId", "updatedBy", "createdAt", "updatedAt", "sleepDate", "type"]


def test_fetch_user_sleep_with_no_rows_is_empty(deps: Any) -> None:
    data = _data(deps)

    assert data.fetch_user_sleep() == []
    assert data.user_sleep == []


def test_the_new_module_defines_no_n1ql_constant() -> None:
    from openwellness_api.compat.coachapp.pages import model_views

    assert [name for name in vars(model_views) if name.startswith("N1QL_")] == []


# --------------------------------------------------------------------------- #
# Task 2: actigraph, stress, food and goal readers
# --------------------------------------------------------------------------- #

ACTIGRAPH_VIEW = ("actigraphMinutes", "byOwnerAndStartAndEndTimeStamp")
USER_STRESS_VIEW = ("userStress", "byOwnerStressDateAndCreatedAt")
USER_FOOD_VIEW = ("userFood", "byOwnerAndDateEatenAndCreatedAt")
GOAL_VIEW = ("goal", "byOwnerAndStartDateAndCreatedAt")
WED_1204 = 1575439200  # Wed 2019-12-04 00:00


def _request_plus(opts: dict[str, Any]) -> bool:
    from couchbase.views import ViewScanConsistency

    return opts.get("scan_consistency") == ViewScanConsistency.REQUEST_PLUS


def test_fetch_actigraph_records_issues_frames_view(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, _ = couch
    bucket.add(ACTIGRAPH_VIEW, [OWNER, MON_1202 + 60], {"steps": 12}, id="a-1")
    bucket.add(ACTIGRAPH_VIEW, [OTHER, MON_1202 + 60], {"steps": 99}, id="a-x")
    data = _data(deps)

    records = data.fetch_actigraph_records()

    assert data.a_records is records
    assert [r["id"] for r in records] == ["a-1"]
    opts = _calls(bucket)[ACTIGRAPH_VIEW]
    assert opts["startkey"] == [OWNER, MON_1202]
    assert opts["endkey"] == [OWNER, SUN_1208_END]
    assert opts["inclusive_end"] is True
    assert _request_plus(opts)
    assert opts["reduce"] is False
    assert "group_level" not in opts


def test_fetch_actigraph_records_shape(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, _ = couch
    value = {"steps": 12, "timestampSubjectTZ": "2019-12-02T00:01:00", "owner": "from-value"}
    bucket.add(ACTIGRAPH_VIEW, [OWNER, MON_1202 + 60], value, id="a-1")

    [record] = _data(deps).fetch_actigraph_records()

    # fetchBetween: properties = row.value with id = row.id; studyId ''.
    assert record == {
        "owner": "from-value",
        "studyId": "",
        "updatedBy": OWNER,
        "createdAt": NOW,
        "updatedAt": NOW,
        "steps": 12,
        "timestampSubjectTZ": "2019-12-02T00:01:00",
        "id": "a-1",
        "type": "ActigraphRecord",
    }
    assert list(record)[:5] == ["owner", "studyId", "updatedBy", "createdAt", "updatedAt"]
    # The fake datastore's value is not changed by the read.
    assert value == {"steps": 12, "timestampSubjectTZ": "2019-12-02T00:01:00", "owner": "from-value"}


def test_fetch_actigraph_records_end_key_is_inclusive(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, _ = couch
    bucket.add(ACTIGRAPH_VIEW, [OWNER, MON_1202 - 1], {"steps": 1}, id="before")
    bucket.add(ACTIGRAPH_VIEW, [OWNER, MON_1202], {"steps": 2}, id="at-start")
    bucket.add(ACTIGRAPH_VIEW, [OWNER, SUN_1208_END], {"steps": 3}, id="at-end")
    bucket.add(ACTIGRAPH_VIEW, [OWNER, SUN_1208_END + 1], {"steps": 4}, id="past-end")

    records = _data(deps).fetch_actigraph_records()

    assert [r["id"] for r in records] == ["at-start", "at-end"]


def test_fetch_actigraph_records_a_null_value_is_a_type_error(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, _ = couch
    bucket.add(ACTIGRAPH_VIEW, [OWNER, MON_1202 + 60], None, id="a-1")

    with pytest.raises(TypeError):
        _data(deps).fetch_actigraph_records()


def test_fetch_actigraph_records_with_no_rows_is_empty(deps: Any) -> None:
    data = _data(deps)

    assert data.fetch_actigraph_records() == []
    assert data.a_records == []


def test_fetch_user_stress_issues_frames_view(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, _ = couch
    bucket.add(USER_STRESS_VIEW, [OWNER, "2019-12-08", 5], {"stressDate": "2019-12-08", "level": 3})
    bucket.add(USER_STRESS_VIEW, [OWNER, "2019-12-09", 5], {"stressDate": "2019-12-09", "level": 4})
    bucket.add(USER_STRESS_VIEW, [OTHER, "2019-12-03", 5], {"stressDate": "2019-12-03", "level": 9})
    data = _data(deps)

    stress = data.fetch_user_stress()

    assert data.user_stress is stress
    assert stress == [
        {
            "owner": OWNER,
            "studyId": "",
            "updatedBy": OWNER,
            "createdAt": NOW,
            "updatedAt": NOW,
            "stressDate": "2019-12-08",
            "level": 3,
            "type": "UserStress",
        }
    ]
    opts = _calls(bucket)[USER_STRESS_VIEW]
    assert opts["startkey"] == [OWNER, "2019-12-02", 0]
    assert opts["endkey"] == [OWNER, "2019-12-08", 99999999999999]
    assert opts["inclusive_end"] is True
    assert "scan_consistency" not in opts
    assert "reduce" not in opts
    assert "group_level" not in opts


def test_fetch_user_stress_with_no_rows_is_empty(deps: Any) -> None:
    data = _data(deps)

    assert data.fetch_user_stress() == []
    assert data.user_stress == []


def test_fetch_user_foods_issues_frames_view(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, _ = couch
    bucket.add(USER_FOOD_VIEW, [OWNER, MON_1202 + 3600, 1], {"name": "apple", "calories": 95})
    bucket.add(USER_FOOD_VIEW, [OTHER, MON_1202 + 3600, 1], {"name": "pear", "calories": 1})
    data = _data(deps)

    foods = data.fetch_user_foods()

    assert data.foods is foods
    assert [f["name"] for f in foods] == ["apple"]
    opts = _calls(bucket)[USER_FOOD_VIEW]
    assert opts["startkey"] == [OWNER, MON_1202, 0]
    assert opts["endkey"] == [OWNER, SUN_1208_END, 9999999999999]
    assert opts["inclusive_end"] is True
    assert "scan_consistency" not in opts


def test_fetch_user_foods_takes_explicit_bounds(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, _ = couch
    data = _data(deps)

    data.fetch_user_foods(10, 20)

    opts = _calls(bucket)[USER_FOOD_VIEW]
    assert opts["startkey"] == [OWNER, 10, 0]
    assert opts["endkey"] == [OWNER, 20, 9999999999999]


def test_fetch_user_foods_shape_defaults_protein_and_fv_credit(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, _ = couch
    bucket.add(USER_FOOD_VIEW, [OWNER, MON_1202 + 1, 1], {"name": "apple", "protein": None, "createdAt": 7})
    bucket.add(USER_FOOD_VIEW, [OWNER, MON_1202 + 2, 1], {"name": "egg", "protein": 6, "fvCredit": 0.5})

    apple, egg = _data(deps).fetch_user_foods()

    # UserFood's constructor: protein and fvCredit default to 0.0 when
    # falsy (a present key keeps its place), then type.
    assert apple == {
        "owner": OWNER,
        "studyId": "",
        "updatedBy": OWNER,
        "createdAt": 7,
        "updatedAt": NOW,
        "name": "apple",
        "protein": 0,
        "fvCredit": 0,
        "type": "UserFood",
    }
    assert list(apple)[5:] == ["name", "protein", "fvCredit", "type"]
    assert egg["protein"] == 6
    assert egg["fvCredit"] == 0.5
    assert list(egg)[5:] == ["name", "protein", "fvCredit", "type"]


def test_fetch_user_foods_with_no_rows_is_empty(deps: Any) -> None:
    data = _data(deps)

    assert data.fetch_user_foods() == []
    assert data.foods == []


def _goal(bucket: FakeBucket, cluster: FakeCluster, doc_id: str, owner: str, start: int, **fields: Any) -> None:
    bucket.add(GOAL_VIEW, [owner, start, start + 100], {"id": doc_id})
    cluster.put(doc_id, {"type": "Goal", "owner": owner, "startDate": start, **fields}, rev=f"2-{doc_id}")


def test_fetch_goals_issues_frames_view(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, cluster = couch
    _goal(bucket, cluster, "goal-a", OWNER, MON_1202, steps=1000)
    _goal(bucket, cluster, "goal-x", OTHER, MON_1202, steps=9)
    data = _data(deps)

    goals = data.fetch_goals()

    assert data.goals is goals
    assert goals == {
        "2019-12-02": {
            "type": "Goal",
            "owner": OWNER,
            "startDate": MON_1202,
            "steps": 1000,
            "_sync": {"rev": "2-goal-a"},
            "id": "goal-a",
        }
    }
    opts = _calls(bucket)[GOAL_VIEW]
    assert opts["startkey"] == [OWNER, MON_1202, 0]
    assert opts["endkey"] == [OWNER, SUN_1208_END, 999999999999]
    assert opts["inclusive_end"] is True
    assert opts["group_level"] == 2
    assert _request_plus(opts)


def test_fetch_goals_keys_follow_rows_and_a_later_goal_on_a_date_wins(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _goal(bucket, cluster, "goal-mon", OWNER, MON_1202, steps=1)
    _goal(bucket, cluster, "goal-mon-later", OWNER, MON_1202 + 33600, steps=2)  # 09:20 the same day
    _goal(bucket, cluster, "goal-wed", OWNER, WED_1204, steps=3)

    goals = _data(deps).fetch_goals()

    assert list(goals) == ["2019-12-02", "2019-12-04"]
    assert goals["2019-12-02"]["id"] == "goal-mon-later"
    assert goals["2019-12-04"]["id"] == "goal-wed"


def test_fetch_goals_with_no_rows_is_an_empty_object(deps: Any) -> None:
    data = _data(deps)

    assert data.fetch_goals() == {}
    assert data.goals == {}


# --------------------------------------------------------------------------- #
# Task 3: readers that read each row's document by key
# --------------------------------------------------------------------------- #

CPAP_VIEW = ("cpapSession", "byOwnerAndDateOfSleep")
PROCESSED_SLEEP_VIEW = ("processedSleep", "byOwnerAndProcessedDateAndCreatedAt")
ACTIVITY_VIEW = ("physicalActivity", "allByOwnerAndDateOfActivityAndCreatedAt")
DAILY_STATE_VIEW = ("dailyState", "byOwnerAndDateAndCreatedAt")
FITBIT_RECORD_VIEW = ("fitbitRecord", "byOwnerAndFitbitDateAndCreatedAt")
FITBIT_SLEEP_VIEW = ("fitbitSleepSession", "byOwnerAndDateSleepAndCreatedAt")

# (view, reader, start key, end key, request_plus, reduce, type)
DOC_READERS: list[tuple[tuple[str, str], str, list[Any], list[Any], bool, Any, str]] = [
    (
        CPAP_VIEW,
        "fetch_sleep_sessions",
        [OWNER, "2019-12-02", 0],
        [OWNER, "2019-12-08", 99999999999],
        True,
        False,
        "CPAPSession",
    ),
    (
        PROCESSED_SLEEP_VIEW,
        "fetch_processed_sleep",
        [OWNER, "2019-12-02", 0],
        [OWNER, "2019-12-08", 99999999999],
        True,
        MISSING,
        "processedSleep",
    ),
    (
        DAILY_STATE_VIEW,
        "fetch_daily_states",
        [OWNER, "2019-12-02", 0],
        [OWNER, "2019-12-08", 999999999999],
        True,
        MISSING,
        "DailyState",
    ),
    (
        FITBIT_RECORD_VIEW,
        "fetch_fitbit_records",
        [OWNER, "2019-12-02", 0],
        [OWNER, "2019-12-08", 99999999999],
        False,
        MISSING,
        "FitbitRecord",
    ),
    (
        FITBIT_SLEEP_VIEW,
        "fetch_fitbit_sleep_sessions",
        [OWNER, "2019-12-02", 0],
        [OWNER, "2019-12-08", 99999999999999],
        False,
        MISSING,
        "FitbitSleep",
    ),
]
FIELDS = {
    "fetch_sleep_sessions": "s_sessions",
    "fetch_processed_sleep": "processed_sleep_docs",
    "fetch_daily_states": "daily_states",
    "fetch_fitbit_records": "fitbit_records",
    "fetch_fitbit_sleep_sessions": "fitbit_sleep_sessions",
    "fetch_activities": "activities",
}
CATCHING = [r for r in DOC_READERS if r[1] != "fetch_daily_states"]


def _doc_row(
    bucket: FakeBucket, cluster: FakeCluster, view: tuple[str, str], doc_id: str, key: list[Any], **body: Any
) -> None:
    bucket.add(view, key, {"summary": True}, id=doc_id)
    cluster.put(doc_id, {"owner": key[0], "studyId": "study-1", **body}, rev=f"5-{doc_id}")


@pytest.mark.parametrize("view, reader, startkey, endkey, request_plus, reduce, type_name", DOC_READERS)
def test_a_document_reader_issues_frames_view(
    deps: Any,
    couch: tuple[FakeBucket, FakeCluster],
    view: tuple[str, str],
    reader: str,
    startkey: list[Any],
    endkey: list[Any],
    request_plus: bool,
    reduce: Any,
    type_name: str,
) -> None:
    bucket, cluster = couch
    _doc_row(bucket, cluster, view, "d-1", [OWNER, "2019-12-03", 1], value=1)
    _doc_row(bucket, cluster, view, "d-x", [OTHER, "2019-12-03", 1], value=9)
    data = _data(deps)

    result = getattr(data, reader)()

    assert getattr(data, FIELDS[reader]) is result
    assert [r["id"] for r in result] == ["d-1"]
    opts = _calls(bucket)[view]
    assert opts["startkey"] == startkey
    assert opts["endkey"] == endkey
    assert opts["inclusive_end"] is True
    assert _request_plus(opts) is request_plus
    assert ("scan_consistency" in opts) is request_plus
    assert opts.get("reduce", MISSING) == reduce
    assert "group_level" not in opts


@pytest.mark.parametrize("view, reader, startkey, endkey, request_plus, reduce, type_name", DOC_READERS)
def test_a_document_reader_builds_the_model_from_the_document(
    deps: Any,
    couch: tuple[FakeBucket, FakeCluster],
    view: tuple[str, str],
    reader: str,
    startkey: list[Any],
    endkey: list[Any],
    request_plus: bool,
    reduce: Any,
    type_name: str,
) -> None:
    bucket, cluster = couch
    bucket.add(view, [OWNER, "2019-12-03", 1], {"summary": True}, id="d-1")
    cluster.put(
        "d-1",
        {"owner": "doc-owner", "studyId": "study-1", "createdAt": 11, "value": 1, "type": "Stored"},
        rev="5-d-1",
    )

    [obj] = getattr(_data(deps), reader)()

    # topLevelProperties(getDoc(id)) with id = the row id; owner and studyId
    # from the document; then the class type.
    assert obj == {
        "owner": "doc-owner",
        "studyId": "study-1",
        "updatedBy": "doc-owner",
        "createdAt": 11,
        "updatedAt": NOW,
        "value": 1,
        "type": type_name,
        "_sync": {"rev": "5-d-1"},
        "id": "d-1",
    }
    assert list(obj) == [
        "owner",
        "studyId",
        "updatedBy",
        "createdAt",
        "updatedAt",
        "value",
        "type",
        "_sync",
        "id",
    ]


@pytest.mark.parametrize("view, reader, startkey, endkey, request_plus, reduce, type_name", DOC_READERS)
def test_a_document_reader_with_no_rows_is_empty(
    deps: Any,
    couch: tuple[FakeBucket, FakeCluster],
    view: tuple[str, str],
    reader: str,
    startkey: list[Any],
    endkey: list[Any],
    request_plus: bool,
    reduce: Any,
    type_name: str,
) -> None:
    _, cluster = couch
    data = _data(deps)

    assert getattr(data, reader)() == []
    assert getattr(data, FIELDS[reader]) == []
    assert cluster.calls == []


@pytest.mark.parametrize("view, reader, startkey, endkey, request_plus, reduce, type_name", CATCHING)
def test_a_catching_reader_skips_a_row_whose_document_is_gone(
    deps: Any,
    couch: tuple[FakeBucket, FakeCluster],
    caplog: pytest.LogCaptureFixture,
    view: tuple[str, str],
    reader: str,
    startkey: list[Any],
    endkey: list[Any],
    request_plus: bool,
    reduce: Any,
    type_name: str,
) -> None:
    bucket, cluster = couch
    _doc_row(bucket, cluster, view, "d-1", [OWNER, "2019-12-03", 1])
    bucket.add(view, [OWNER, "2019-12-04", 1], {"summary": True}, id="d-gone")
    _doc_row(bucket, cluster, view, "d-3", [OWNER, "2019-12-05", 1])

    with caplog.at_level(logging.WARNING, logger="openwellness_api.compat"):
        result = getattr(_data(deps), reader)()

    assert [r["id"] for r in result] == ["d-1", "d-3"]
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [f"pages_reader_skip step={'/'.join(view)} error=LookupError record=d-gone"]


@pytest.mark.parametrize("view, reader, startkey, endkey, request_plus, reduce, type_name", CATCHING)
def test_a_catching_reader_skips_every_row_when_the_document_read_fails(
    deps: Any,
    couch: tuple[FakeBucket, FakeCluster],
    caplog: pytest.LogCaptureFixture,
    view: tuple[str, str],
    reader: str,
    startkey: list[Any],
    endkey: list[Any],
    request_plus: bool,
    reduce: Any,
    type_name: str,
) -> None:
    bucket, cluster = couch
    _doc_row(bucket, cluster, view, "d-1", [OWNER, "2019-12-03", 1])
    _doc_row(bucket, cluster, view, "d-2", [OWNER, "2019-12-04", 1])
    cluster.fail = True

    with caplog.at_level(logging.WARNING, logger="openwellness_api.compat"):
        result = getattr(_data(deps), reader)()

    assert result == []
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [f"pages_reader_skip step={'/'.join(view)} error=RuntimeError record=-"]
    assert "query service down" not in caplog.text


def test_fetch_daily_states_raises_when_a_document_is_gone(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages.couch import ReadFailed

    bucket, cluster = couch
    _doc_row(bucket, cluster, DAILY_STATE_VIEW, "d-1", [OWNER, "2019-12-03", 1])
    bucket.add(DAILY_STATE_VIEW, [OWNER, "2019-12-04", 1], {}, id="d-gone")

    with pytest.raises(ReadFailed):
        _data(deps).fetch_daily_states()


def test_fetch_daily_states_raises_when_the_document_read_fails(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages.couch import ReadFailed

    bucket, cluster = couch
    _doc_row(bucket, cluster, DAILY_STATE_VIEW, "d-1", [OWNER, "2019-12-03", 1])
    cluster.fail = True

    with pytest.raises(ReadFailed):
        _data(deps).fetch_daily_states()


def test_fetch_fitbit_records_end_date_is_inclusive(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _doc_row(bucket, cluster, FITBIT_RECORD_VIEW, "before", [OWNER, "2019-12-01", 1])
    _doc_row(bucket, cluster, FITBIT_RECORD_VIEW, "at-start", [OWNER, "2019-12-02", 0])
    _doc_row(bucket, cluster, FITBIT_RECORD_VIEW, "at-end", [OWNER, "2019-12-08", 99999999999])
    _doc_row(bucket, cluster, FITBIT_RECORD_VIEW, "next-day", [OWNER, "2019-12-09", 0])

    records = _data(deps).fetch_fitbit_records()

    assert [r["id"] for r in records] == ["at-start", "at-end"]


def test_fetch_fitbit_records_takes_explicit_dates(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, _ = couch

    _data(deps).fetch_fitbit_records("2019-11-01", "2019-11-30")

    opts = _calls(bucket)[FITBIT_RECORD_VIEW]
    assert opts["startkey"] == [OWNER, "2019-11-01", 0]
    assert opts["endkey"] == [OWNER, "2019-11-30", 99999999999]


def test_a_fitbit_record_has_frames_mvpa_minutes_getter(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages.components import js_plain
    from openwellness_api.compat.coachapp.pages.page_data import js_prop

    bucket, cluster = couch
    _doc_row(
        bucket, cluster, FITBIT_RECORD_VIEW, "r-1", [OWNER, "2019-12-03", 1],
        fairlyActiveMinutes=10, veryActiveMinutes=5,
    )

    [record] = _data(deps).fetch_fitbit_records()

    # fitbit-record.js 22-24: a getter, read like a property, not an own key
    # (JSON.stringify leaves it out).
    assert js_prop(record, "mvpaMinutes") == 15
    assert "mvpaMinutes" not in js_plain(record)


def test_a_fitbit_record_document_with_mvpa_minutes_is_skipped(
    deps: Any, couch: tuple[FakeBucket, FakeCluster], caplog: pytest.LogCaptureFixture
) -> None:
    bucket, cluster = couch
    _doc_row(bucket, cluster, FITBIT_RECORD_VIEW, "r-1", [OWNER, "2019-12-03", 1], mvpaMinutes=3)
    _doc_row(bucket, cluster, FITBIT_RECORD_VIEW, "r-2", [OWNER, "2019-12-04", 1])

    with caplog.at_level(logging.WARNING, logger="openwellness_api.compat"):
        records = _data(deps).fetch_fitbit_records()

    # Object.assign onto the getter-only property throws in the constructor,
    # inside frame's per-row catch.
    assert [r["id"] for r in records] == ["r-2"]
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == ["pages_reader_skip step=fitbitRecord/byOwnerAndFitbitDateAndCreatedAt error=TypeError record=r-1"]


def test_fetch_activities_issues_frames_view_and_adds_met(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    value = {"date": MON_1202 + 60, "steps": 100, "mvpa": 10}
    bucket.add(ACTIVITY_VIEW, [OWNER, MON_1202 + 60, 1], value, id="pa-1")
    cluster.put("pa-1", {"met": 4.5})
    bucket.add(ACTIVITY_VIEW, [OWNER, MON_1202 + 120, 1], {"date": MON_1202 + 120}, id="pa-2")
    cluster.put("pa-2", {"met": 0})
    bucket.add(ACTIVITY_VIEW, [OWNER, MON_1202 + 180, 1], {"date": MON_1202 + 180}, id="pa-3")
    cluster.put("pa-3", {})
    bucket.add(ACTIVITY_VIEW, [OTHER, MON_1202 + 60, 1], {"date": MON_1202 + 60}, id="pa-x")
    data = _data(deps)

    activities = data.fetch_activities()

    assert data.activities is activities
    # Row values (not model objects) with met = fullDoc.met || null.
    assert activities == [
        {"date": MON_1202 + 60, "steps": 100, "mvpa": 10, "met": 4.5},
        {"date": MON_1202 + 120, "met": None},
        {"date": MON_1202 + 180, "met": None},
    ]
    assert value == {"date": MON_1202 + 60, "steps": 100, "mvpa": 10}
    opts = _calls(bucket)[ACTIVITY_VIEW]
    assert opts["startkey"] == [OWNER, MON_1202, 0]
    assert opts["endkey"] == [OWNER, SUN_1208_END, 99999999999]
    assert opts["inclusive_end"] is True
    assert "scan_consistency" not in opts
    assert "reduce" not in opts


def test_fetch_activities_takes_explicit_bounds(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    bucket, _ = couch

    _data(deps).fetch_activities(10, 20)

    opts = _calls(bucket)[ACTIVITY_VIEW]
    assert opts["startkey"] == [OWNER, 10, 0]
    assert opts["endkey"] == [OWNER, 20, 99999999999]


def test_fetch_activities_met_is_null_for_a_gone_document(
    deps: Any, couch: tuple[FakeBucket, FakeCluster], caplog: pytest.LogCaptureFixture
) -> None:
    bucket, cluster = couch
    bucket.add(ACTIVITY_VIEW, [OWNER, MON_1202 + 60, 1], {"date": 1}, id="pa-1")
    cluster.put("pa-1", {"met": 3})
    bucket.add(ACTIVITY_VIEW, [OWNER, MON_1202 + 120, 1], {"date": 2}, id="pa-gone")

    with caplog.at_level(logging.WARNING, logger="openwellness_api.compat"):
        activities = _data(deps).fetch_activities()

    assert activities == [{"date": 1, "met": 3}, {"date": 2, "met": None}]
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [
        "pages_reader_skip step=physicalActivity/allByOwnerAndDateOfActivityAndCreatedAt "
        "error=LookupError record=pa-gone"
    ]


def test_fetch_activities_met_is_null_when_the_document_read_fails(
    deps: Any, couch: tuple[FakeBucket, FakeCluster], caplog: pytest.LogCaptureFixture
) -> None:
    bucket, cluster = couch
    bucket.add(ACTIVITY_VIEW, [OWNER, MON_1202 + 60, 1], {"date": 1}, id="pa-1")
    cluster.put("pa-1", {"met": 3})
    cluster.fail = True

    with caplog.at_level(logging.WARNING, logger="openwellness_api.compat"):
        activities = _data(deps).fetch_activities()

    assert activities == [{"date": 1, "met": None}]
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [
        "pages_reader_skip step=physicalActivity/allByOwnerAndDateOfActivityAndCreatedAt "
        "error=RuntimeError record=-"
    ]
    assert "query service down" not in caplog.text


def test_fetch_activities_with_no_rows_is_empty(deps: Any) -> None:
    data = _data(deps)

    assert data.fetch_activities() == []
    assert data.activities == []


def test_no_reader_writes(
    deps: Any, frame_db: Any, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    import copy

    bucket, cluster = couch
    frame_seed.seed_study(name="Unrelated")
    seed_participant(frame_db, WELLS_ID)
    _seed_reader_page(bucket, cluster, OWNER)
    _settings(cluster, "s-owner", OWNER, 500, MON_1125)
    bucket.add(ACTIGRAPH_VIEW, [OWNER, MON_1202 + 60], {"steps": 12}, id="a-1")
    bucket.add(USER_STRESS_VIEW, [OWNER, "2019-12-03", 5], {"level": 3})
    bucket.add(USER_FOOD_VIEW, [OWNER, MON_1202 + 3600, 1], {"name": "apple"})
    _goal(bucket, cluster, "goal-a", OWNER, MON_1202, steps=1000)
    for view, *_ in DOC_READERS:
        _doc_row(bucket, cluster, view, f"{view[0]}-1", [OWNER, "2019-12-03", 1], value=1)
    bucket.add(ACTIVITY_VIEW, [OWNER, MON_1202 + 60, 1], {"date": 1}, id="pa-1")
    cluster.put("pa-1", {"met": 3})

    def snapshot() -> Any:
        mongo = {
            name: sorted(map(repr, frame_db[name].find()))
            for name in sorted(frame_db.list_collection_names())
        }
        views = {v: [(r.key, r.value, r.id) for r in rows] for v, rows in bucket.views.items()}
        return copy.deepcopy((mongo, views, cluster.docs))

    before = snapshot()
    data = _data(deps)
    readers = [
        "fetch_actigraph_records",
        "fetch_sleep_sessions",
        "fetch_processed_sleep",
        "fetch_user_sleep",
        "fetch_user_stress",
        "fetch_user_foods",
        "fetch_activities",
        "fetch_daily_states",
        "fetch_fitbit_records",
        "fetch_fitbit_sleep_sessions",
        "fetch_goals",
        "fetch_user_settings",
        "fetch_conditions",
    ]
    for reader in readers:
        getattr(data, reader)()

    assert snapshot() == before
    assert cluster.calls
    assert all(statement.lstrip().startswith("SELECT") for statement, _ in cluster.calls)
