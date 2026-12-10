"""``GET /api/pages/weeklyBreakdown`` (R3, 11-13).

Frame (``api`` @ ``59dc146``): ``api/server/api/pages.js`` 32-111
(``fetchWeeklyBreakdown``) and 311-338 (the route): ``auth.scope: 'admin'``;
``validate.query: {owner, start, end}`` each required (``Joi.string()``,
``Joi.number()``, ``Joi.number()``); ``pre: [requireAdminGroup('root')]``. The
handler answers the weeks as they are, ``{goal, condition, date}`` per week
from the start week to the end week. No ``try``/``catch``: a failed read, no
UserSettings or a start week after the end week is hapi's 500.

The reads: ``UserSettings.fetch`` (N1QL, ``user-settings.js`` 37-54),
``Condition.fetch(owner, startWeek, endWeek, true)`` (view, ``condition.js``
78-111), ``Goal.fetchForParticipant`` (view plus each document by id,
``goal.js`` 31-51). The golden derivation is in ``golden/README.md``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.compat.conftest import FrameSeed, fixed_clock
from tests.compat.pages.fake_couch import FakeBucket, FakeCluster

GOLDEN = Path(__file__).parent / "golden"
JSON_UTF8 = "application/json; charset=utf-8"
BAD_REQUEST = {"statusCode": 400, "error": "Bad Request", "message": "Invalid request payload input"}
INTERNAL = {
    "statusCode": 500,
    "error": "Internal Server Error",
    "message": "An internal server error occurred",
}
MISSING_AUTH = {"statusCode": 401, "error": "Unauthorized", "message": "Missing authentication"}
INSUFFICIENT_SCOPE = {"statusCode": 403, "error": "Forbidden", "message": "Insufficient scope"}
NOT_ROOT = {"statusCode": 403, "error": "Forbidden", "message": "Missing required group membership."}
PAGE_ERROR = {"statusCode": 400, "error": "Bad Request", "message": "Page could not be generated."}

PATH = "/api/pages/weeklyBreakdown"
OWNER = "5a0c3e2b9f1d4c0012345678"
OTHER = "5a0c3e2b9f1d4c0087654321"

GOAL_VIEW = ("goal", "byOwnerAndStartDateAndCreatedAt")
CONDITION_VIEW = ("condition", "byOwnerAndWeekAndCreatedAt")

# America/Chicago (CST, UTC-6).
MON_1202 = 1575266400
WED_1204 = 1575439200
WED_1204_NOON = 1575482400
MON_1209 = 1575871200
TUE_1210_NOON = 1575979200
WED_1211 = 1576044000
SUN_1215_END = 1576475999
MON_1216 = 1576476000
WED_1127_NOON = 1574877600


def _golden(name: str) -> Any:
    return json.loads((GOLDEN / name).read_text())


def seed_settings(cluster: FakeCluster, start_date: Any = MON_1202) -> None:
    cluster.put("settings-1", {"type": "UserSettings", "owner": OWNER, "startDate": start_date, "createdAt": 1575000000})
    cluster.put("settings-old", {"type": "UserSettings", "owner": OWNER, "startDate": 1, "createdAt": 1})
    cluster.put("settings-other", {"type": "UserSettings", "owner": OTHER, "startDate": 2, "createdAt": 2})


def _goal(bucket: FakeBucket, cluster: FakeCluster, doc_id: str, rev: str, body: dict[str, Any]) -> None:
    start = body["startDate"]
    bucket.add(GOAL_VIEW, [OWNER, start, 1575000000], {"id": doc_id})
    cluster.put(doc_id, {"type": "Goal", "owner": OWNER, **body}, rev=rev)


def seed_breakdown(bucket: FakeBucket, cluster: FakeCluster) -> None:
    """Goals and conditions of golden/weekly_breakdown.json."""
    seed_settings(cluster)
    golden = _golden("weekly_breakdown.json")
    goal_a = {k: v for k, v in golden[0]["goal"].items() if k not in ("type", "owner", "_sync", "id")}
    goal_c = {k: v for k, v in golden[1]["goal"].items() if k not in ("type", "owner", "_sync", "id")}
    _goal(bucket, cluster, "goal-a", "3-aaa", goal_a)
    _goal(bucket, cluster, "goal-b", "1-bbb", {"startDate": WED_1204, "activity": 200})
    _goal(bucket, cluster, "goal-c", "1-ccc", goal_c)
    _goal(bucket, cluster, "goal-d", "1-ddd", {"startDate": MON_1216, "activity": 400})
    bucket.add(CONDITION_VIEW, [OWNER, 0, 1574000000], {"id": "cond-0", "week": 0})
    bucket.add(CONDITION_VIEW, [OWNER, 1, 1575300000], golden[0]["condition"])
    bucket.add(CONDITION_VIEW, [OWNER, 2, 1575900000], golden[1]["condition"])
    bucket.add(CONDITION_VIEW, [OTHER, 3, 1575900000], {"id": "cond-x", "week": 3})


@pytest.fixture
def couch() -> tuple[FakeBucket, FakeCluster]:
    return FakeBucket(), FakeCluster()


@pytest.fixture
def client(
    frame_db: Any, couch: tuple[FakeBucket, FakeCluster], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    from openwellness_api.compat.shared.deps import CompatDeps
    from openwellness_api.main import create_app

    monkeypatch.setenv("TZ", "America/Chicago")
    app = create_app()
    bucket, cluster = couch
    app.state.compat_deps = CompatDeps(db=frame_db, bucket=bucket, clock=fixed_clock, cluster=cluster)
    yield TestClient(app, raise_server_exceptions=False)


def _get(client: TestClient, path: str, header: str | None) -> Any:
    headers = {"Authorization": header} if header is not None else {}
    return client.get(path, headers=headers)


def _url(start: int = WED_1204_NOON, end: int = TUE_1210_NOON) -> str:
    return f"{PATH}?owner={OWNER}&start={start}&end={end}"


def test_weekly_breakdown_answers_the_golden_body(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    seed_breakdown(*couch)

    resp = _get(client, _url(), frame_seed.root_session())

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    assert resp.json() == _golden("weekly_breakdown.json")


def test_weekly_breakdown_with_no_goal_or_condition(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_settings(cluster)

    resp = _get(client, _url(WED_1204_NOON, WED_1204_NOON), frame_seed.root_session())

    assert resp.status_code == 200
    assert resp.json() == _golden("weekly_breakdown_empty.json")


def test_weekly_breakdown_reads_what_frames_models_read(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages import couch as couch_reads

    bucket, cluster = couch
    seed_breakdown(bucket, cluster)

    resp = _get(client, _url(), frame_seed.root_session())

    assert resp.status_code == 200
    calls = {(design, view): opts for design, view, opts in bucket.calls}
    condition = calls[CONDITION_VIEW]
    assert condition["startkey"] == [OWNER, 1, 0]
    assert condition["endkey"] == [OWNER, 3, 999999999999]
    assert condition["inclusive_end"] is True
    assert condition["group_level"] == 2
    assert condition["reduce"] is True
    # No stale() in Condition.fetch: no scan consistency is sent.
    assert "scan_consistency" not in condition
    goal = calls[GOAL_VIEW]
    assert goal["startkey"] == [OWNER, MON_1202, 0]
    assert goal["endkey"] == [OWNER, SUN_1215_END, 999999999999]
    assert goal["group_level"] == 2
    assert "scan_consistency" in goal
    # The goal documents of the window, read by key; nothing else.
    by_key = couch_reads.N1QL_DOCS_BY_ID.replace("{keyspace}", "`spring`")
    settings = couch_reads.N1QL_USER_SETTINGS.replace("{keyspace}", "`spring`")
    assert [statement for statement, _ in cluster.calls] == [settings, by_key]
    assert cluster.calls[0][1] == {"owner": OWNER}
    assert cluster.calls[1][1] == {"ids": ["goal-a", "goal-b", "goal-c"]}


def test_the_first_goal_key_in_object_keys_order_wins_the_week(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_settings(cluster)
    # startDate 1575266400.5 is not an array-index key, so Object.keys puts it
    # after the integer key of the later goal (pages.js:58-61, 75, 80-86).
    _goal(bucket, cluster, "goal-early", "1-e", {"startDate": MON_1202 + 0.5})
    _goal(bucket, cluster, "goal-late", "1-l", {"startDate": WED_1204})

    resp = _get(client, _url(WED_1204_NOON, WED_1204_NOON), frame_seed.root_session())

    assert resp.status_code == 200
    assert resp.json()[0]["goal"]["id"] == "goal-late"


def test_the_condition_key_is_the_string_of_its_week(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    seed_settings(cluster)
    # weekToCondition[aCondition.week], read back as weekToCondition[curWeek]
    # (pages.js:65-69, 95-97): both are property keys, String(week).
    bucket.add(CONDITION_VIEW, [OWNER, 1, 1575300000], {"id": "cond-1", "week": 1})
    bucket.add(CONDITION_VIEW, [OWNER, 2, 1575900000], {"id": "cond-2", "week": "2"})

    resp = _get(client, _url(WED_1204_NOON, WED_1204_NOON), frame_seed.root_session())

    assert resp.status_code == 200
    # "2" files under week 2 as 2 does.
    assert [w["condition"]["id"] for w in resp.json()] == ["cond-1", "cond-2"]


@pytest.mark.parametrize(
    ("setup", "step"),
    [
        ("no-settings", "user_settings"),
        ("condition-view", "condition/byOwnerAndWeekAndCreatedAt"),
        ("goal-view", "goal/byOwnerAndStartDateAndCreatedAt"),
        ("goal-document", "N1QL_DOCS_BY_ID"),
        ("query-service", "N1QL_USER_SETTINGS"),
        ("null-condition", "rows"),
    ],
)
def test_every_failure_is_hapis_500_with_one_compat_error_line(
    client: TestClient,
    frame_seed: FrameSeed,
    couch: tuple[FakeBucket, FakeCluster],
    caplog: pytest.LogCaptureFixture,
    setup: str,
    step: str,
) -> None:
    bucket, cluster = couch
    if setup != "no-settings":
        seed_breakdown(bucket, cluster)
    if setup == "condition-view":
        bucket.fail = CONDITION_VIEW
    elif setup == "goal-view":
        bucket.fail = GOAL_VIEW
    elif setup == "goal-document":
        del cluster.docs["goal-c"]
    elif setup == "query-service":
        cluster.fail = True
    elif setup == "null-condition":
        # aCondition.week on null (pages.js:67-68).
        bucket.add(CONDITION_VIEW, [OWNER, 3, 1575900000], None)

    with caplog.at_level("ERROR", logger="openwellness_api.compat"):
        resp = _get(client, _url(), frame_seed.root_session())

    # No Boom.badRequest(error) echo in this handler: never D-12's 400.
    assert resp.status_code == 500
    assert resp.json() == INTERNAL
    assert resp.json() != PAGE_ERROR
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert len(lines) == 1
    assert lines[0].startswith(f"compat_error route=/api/pages/weeklyBreakdown step={step} error=")
    # The exception text never reaches the log ("weeklyBreakdown" has "down").
    assert "view engine down" not in caplog.text
    assert "query service down" not in caplog.text


def test_the_start_week_after_the_end_week_is_hapis_500(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_settings(cluster)

    resp = _get(client, _url(TUE_1210_NOON, WED_1127_NOON), frame_seed.root_session())

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


@pytest.mark.parametrize(
    "query",
    [
        f"owner={OWNER}&start={WED_1204_NOON}",
        f"owner={OWNER}&end={WED_1204_NOON}",
        f"start={WED_1204_NOON}&end={WED_1204_NOON}",
        f"owner={OWNER}&start=x&end={WED_1204_NOON}",
        f"owner={OWNER}&start={WED_1204_NOON}&end={WED_1204_NOON}&page=1",
    ],
    ids=["no-end", "no-start", "no-owner", "start-not-a-number", "unknown-key"],
)
def test_a_query_joi_refuses_is_production_frames_400(
    client: TestClient, frame_seed: FrameSeed, query: str
) -> None:
    resp = _get(client, f"{PATH}?{query}", frame_seed.root_session())

    assert resp.status_code == 400
    assert resp.json() == BAD_REQUEST


def test_guard(client: TestClient, frame_seed: FrameSeed) -> None:
    participant = frame_seed.seed_session(frame_seed.seed_participant_user())
    non_root = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    assert _get(client, _url(), None).status_code == 401
    assert _get(client, _url(), None).json() == MISSING_AUTH
    assert _get(client, _url(), participant).json() == INSUFFICIENT_SCOPE
    assert _get(client, _url(), non_root).json() == NOT_ROOT


def test_head_answers_like_get(
    client: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    seed_settings(cluster)

    resp = client.head(_url(), headers={"Authorization": frame_seed.root_session()})

    assert resp.status_code == 200


def test_weekly_breakdown_never_reaches_the_page_id_handler(
    client: TestClient,
    frame_seed: FrameSeed,
    couch: tuple[FakeBucket, FakeCluster],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openwellness_api.compat.coachapp.pages import routes

    called: list[str] = []
    monkeypatch.setattr(routes, "controller_for", lambda study_id: called.append(study_id))
    _, cluster = couch
    seed_settings(cluster)

    resp = _get(client, _url(), frame_seed.root_session())

    assert resp.status_code == 200
    assert called == []


def test_the_literal_routes_register_before_page_id() -> None:
    from openwellness_api.compat.coachapp.pages import build_router

    paths = [getattr(route, "path", "") for route in build_router().routes]

    assert paths == [
        "/api/pages/daily/ftmb",
        "/api/pages/weeklyBreakdown/ftmb",
        "/api/pages/weeklyBreakdown",
        "/api/pages/{pageId}",
    ]


def test_the_pages_n1ql_constants_are_collected() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    collected = {(module, name) for module, name, _ in n1ql_explain.collect()}

    assert ("openwellness_api.compat.coachapp.pages.couch", "N1QL_DOCS_BY_ID") in collected
    assert ("openwellness_api.compat.coachapp.pages.couch", "N1QL_USER_SETTINGS") in collected
