"""Read batch R2: ``GET /api/summary`` at frame's path (11-08).

Frame's route is ``api/server/api/summary.js`` (184 lines, frame ``api`` @
``59dc146``):

- ``auth.scope: 'admin'``, ``validate.query: {owner: Joi.string().required(),
  start: Joi.number().required()}``, ``pre: [requireAdminGroup('root')]``
  (lines 98-115);
- the handler (116-130) takes ``Moment.unix(start).startOf('day')`` in the
  process's local time (frame and ``ow_api`` share ``TZ`` from ``.env``) and,
  for seven days, sums one window ``[day start, Moment(day).endOf('day')]``
  (``summaryWithParams``, 133-173);
- per day: ``PhysicalActivity.fetch`` (view ``physicalActivity/
  byOwnerAndDateOfActivityAndCreatedAt``) sums ``mvpa``;
  ``FitbitRecord.fetchSummariesInRange`` (view ``fitbitRecord/
  summariesByOwnerAndFitbitDateAndCreatedAt``, ``group_level(2)``, keys on
  the local ``YYYY-MM-DD``) sums each defined ``mvpa``; ``UserFood.fetch``
  (view ``userFood/byOwnerAndDateEatenAndCreatedAt``) sums ``calories`` and
  ``fat``; ``Participant.fetchWeightByDay`` (N1QL over ``Weight`` and
  ``FitbitWeight`` documents, not Mongo) gives one weight per date, used only
  when the day has exactly one date;
- the body is ``[{activity, calories, fat, date, weight, weightType}]`` x 7,
  with JavaScript's ``+`` (a missing ``mvpa`` makes ``NaN``, written
  ``null``; a string concatenates). Any rejection is hapi's 500.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from .conftest import FrameSeed, fixed_clock

JSON_UTF8 = "application/json; charset=utf-8"
BAD_REQUEST_BYTES = (
    b'{"statusCode":400,"error":"Bad Request","message":"Invalid request payload input"}'
)
INTERNAL = {
    "statusCode": 500,
    "error": "Internal Server Error",
    "message": "An internal server error occurred",
}
MISSING_AUTH = {"statusCode": 401, "error": "Unauthorized", "message": "Missing authentication"}
INSUFFICIENT_SCOPE = {"statusCode": 403, "error": "Forbidden", "message": "Insufficient scope"}
NOT_ROOT = {
    "statusCode": 403,
    "error": "Forbidden",
    "message": "Missing required group membership.",
}

OWNER = "5a0c3e2b9f1d4c0012345678"
BUCKET = "spring"

PA_VIEW = ("physicalActivity", "byOwnerAndDateOfActivityAndCreatedAt")
FITBIT_VIEW = ("fitbitRecord", "summariesByOwnerAndFitbitDateAndCreatedAt")
FOOD_VIEW = ("userFood", "byOwnerAndDateEatenAndCreatedAt")

# Monday 2017-07-03 00:00 in America/Chicago (CDT, UTC-5): summary.js's
# apidoc example week.
MONDAY_CHICAGO = 1499058000
DAY = 86400


class Row:
    def __init__(self, key: list[Any], value: Any, id: str) -> None:
        self.key = key
        self.value = value
        self.id = id


class FakeViewResult:
    def __init__(self, rows: list[Row]) -> None:
        self._rows = rows

    def rows(self) -> list[Row]:
        return self._rows


class FakeBucket:
    """``bucket.view_query``: rows whose key is within [startkey, endkey]."""

    name = BUCKET

    def __init__(self) -> None:
        self.views: dict[tuple[str, str], list[Row]] = {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.fail: tuple[str, str] | None = None

    def add(self, view: tuple[str, str], key: list[Any], value: Any) -> None:
        rows = self.views.setdefault(view, [])
        rows.append(Row(key, value, f"doc{len(rows)}"))

    def view_query(self, design: str, view: str, options: Any) -> FakeViewResult:
        opts = dict(options)
        self.calls.append((design, view, opts))
        if self.fail == (design, view):
            raise RuntimeError("view engine down")
        lo, hi = opts["startkey"], opts["endkey"]
        rows = sorted(
            (r for r in self.views.get((design, view), []) if lo <= r.key <= hi),
            key=lambda r: r.key,
        )
        return FakeViewResult(rows)


class FakeQueryResult:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    def rows(self) -> list[dict[str, Any]]:
        return self._rows


class FakeCluster:
    """``cluster.query`` for the two weight statements, by named parameter."""

    def __init__(self) -> None:
        self.docs: list[dict[str, Any]] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail = False

    def query(self, statement: str, options: Any = None) -> FakeQueryResult:
        params = dict(options or {}).get("named_parameters", {})
        self.calls.append((statement, params))
        if self.fail:
            raise RuntimeError("query service down")
        if 'type="Weight"' in statement:
            docs = [
                d
                for d in self.docs
                if d["type"] == "Weight"
                and d["owner"] == params["owner"]
                and params["start"] <= d["createdAt"] <= params["end"]
            ]
            docs.sort(key=lambda d: d["createdAt"])
        else:
            docs = [
                d
                for d in self.docs
                if d["type"] == "FitbitWeight"
                and d["owner"] == params["owner"]
                and params["startDate"] <= d["fitbitDate"] <= params["endDate"]
            ]
            docs.sort(key=lambda d: (d["fitbitDate"], d["createdAt"]))
        return FakeQueryResult([{"id": d["_key"], BUCKET: _strip(d)} for d in docs])


def _strip(doc: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in doc.items() if k != "_key"}


@pytest.fixture
def couch() -> tuple[FakeBucket, FakeCluster]:
    return FakeBucket(), FakeCluster()


@pytest.fixture
def summary_client(
    frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> Callable[[str], TestClient]:
    from openwellness_api.main import create_app

    def build(tz: str) -> TestClient:
        app: FastAPI = create_app()
        bucket, cluster = couch
        # What install_compat_deps sets, with the fakes (see the CompatDeps
        # test at the end of this file).
        app.state.compat_deps = SimpleNamespace(
            db=frame_db, bucket=bucket, clock=fixed_clock, cluster=cluster
        )
        return TestClient(app, raise_server_exceptions=False)

    return build


@pytest.fixture
def chicago(monkeypatch: pytest.MonkeyPatch, summary_client: Callable[[str], TestClient]) -> TestClient:
    monkeypatch.setenv("TZ", "America/Chicago")
    return summary_client("America/Chicago")


@pytest.fixture
def utc(monkeypatch: pytest.MonkeyPatch, summary_client: Callable[[str], TestClient]) -> TestClient:
    monkeypatch.setenv("TZ", "UTC")
    return summary_client("UTC")


def _get(client: TestClient, seed: FrameSeed, query: str, header: str | None = None) -> Any:
    auth = header if header is not None else seed.root_session()
    return client.get("/api/summary" + query, headers={"Authorization": auth})


def _empty_day(date: int) -> dict[str, Any]:
    return {
        "activity": 0,
        "calories": 0,
        "fat": 0,
        "date": date,
        "weight": 0,
        "weightType": "Unknown",
    }


def _seed_week(bucket: FakeBucket, cluster: FakeCluster) -> None:
    d0, d1, d2 = MONDAY_CHICAGO, MONDAY_CHICAGO + DAY, MONDAY_CHICAGO + 2 * DAY
    # Day 0: two manual activities, one Fitbit summary, two foods, one weight.
    bucket.add(PA_VIEW, [OWNER, d0 + 7200, d0 + 7300], {"mvpa": 30, "paName": "walk"})
    bucket.add(PA_VIEW, [OWNER, d0 + 9000, d0 + 9100], {"mvpa": 15})
    bucket.add(FITBIT_VIEW, [OWNER, "2017-07-03", d0 + 12000], {"mvpa": 20, "steps": 100})
    bucket.add(FOOD_VIEW, [OWNER, d0 + 30000, d0 + 30001], {"calories": 500.5, "fat": 20.25})
    bucket.add(FOOD_VIEW, [OWNER, d0 + 40000, d0 + 40001], {"calories": 300, "fat": 10})
    cluster.docs.append(
        {"_key": "w1", "type": "Weight", "owner": OWNER, "weight": 193,
         "createdAt": d0 + 22000, "createdAtTzOffset": -18000}
    )
    # Day 1: a Fitbit summary without mvpa, one food, a manual and a later
    # Fitbit weight on the same date (the later createdAt wins).
    bucket.add(FITBIT_VIEW, [OWNER, "2017-07-04", d1 + 100], {"steps": 5})
    bucket.add(FOOD_VIEW, [OWNER, d1 + 500, d1 + 501], {"calories": 1576.261, "fat": 59.73896})
    cluster.docs.append(
        {"_key": "w2", "type": "Weight", "owner": OWNER, "weight": 191,
         "createdAt": d1 + 5600, "createdAtTzOffset": -18000}
    )
    cluster.docs.append(
        {"_key": "fw1", "type": "FitbitWeight", "owner": OWNER, "fitbitDate": "2017-07-04",
         "date": "2017-07-04", "time": "07:00:00", "weight": 86.62, "createdAt": d1 + 15600}
    )
    # Day 2: an activity without mvpa (NaN -> null); two manual weights whose
    # device offsets put them on two dates (no weight).
    bucket.add(PA_VIEW, [OWNER, d2 + 600, d2 + 601], {"steps": 900})
    cluster.docs.append(
        {"_key": "w3", "type": "Weight", "owner": OWNER, "weight": 190,
         "createdAt": d2 + 3600, "createdAtTzOffset": -18000}
    )
    cluster.docs.append(
        {"_key": "w4", "type": "Weight", "owner": OWNER, "weight": 189,
         "createdAt": d2 + 3700, "createdAtTzOffset": -36000}
    )
    # Another owner's data never shows.
    bucket.add(PA_VIEW, ["someone-else", d0 + 1, d0 + 2], {"mvpa": 999})


# The golden body, derived by hand from summary.js 133-173: activity is
# fitbitMinutes + manualMinutes (line 166), calories and fat sum the foods
# (156-157), weight/weightType come from fetchWeightByDay only when it
# returns exactly one date (162-165), FitbitWeight converts kg with
# kgToPounds (kg * 2.2046), and date is the day's start (166).
GOLDEN: list[dict[str, Any]] = [
    {"activity": 65, "calories": 800.5, "fat": 30.25, "date": MONDAY_CHICAGO,
     "weight": 193, "weightType": "Manual"},
    {"activity": 0, "calories": 1576.261, "fat": 59.73896, "date": MONDAY_CHICAGO + DAY,
     "weight": 86.62 * 2.2046, "weightType": "Aria"},
    {"activity": None, "calories": 0, "fat": 0, "date": MONDAY_CHICAGO + 2 * DAY,
     "weight": 0, "weightType": "Unknown"},
    _empty_day(MONDAY_CHICAGO + 3 * DAY),
    _empty_day(MONDAY_CHICAGO + 4 * DAY),
    _empty_day(MONDAY_CHICAGO + 5 * DAY),
    _empty_day(MONDAY_CHICAGO + 6 * DAY),
]


def test_a_participants_week_is_summary_js_golden_body(
    chicago: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _seed_week(*couch)

    resp = _get(chicago, frame_seed, f"?owner={OWNER}&start={MONDAY_CHICAGO}")

    assert resp.status_code == 200
    assert resp.headers["content-type"] == JSON_UTF8
    body = json.loads(resp.content)
    assert body == GOLDEN
    assert [list(day) for day in body] == [
        ["activity", "calories", "fat", "date", "weight", "weightType"]
    ] * 7


def test_sync_gateways_revision_copies_never_become_a_weight(
    chicago: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, cluster = couch
    _seed_week(bucket, cluster)
    # Old revision bodies, newer than the documents' own createdAt.
    cluster.docs.append(
        {"_key": "_sync:rev:w1:34:1-abc", "type": "Weight", "owner": OWNER, "weight": 999,
         "createdAt": MONDAY_CHICAGO + 23000, "createdAtTzOffset": -18000}
    )
    cluster.docs.append(
        {"_key": "_sync:rev:fw1:34:1-abc", "type": "FitbitWeight", "owner": OWNER, "fitbitDate": "2017-07-04",
         "date": "2017-07-04", "time": "07:00:00", "weight": 999, "createdAt": MONDAY_CHICAGO + DAY + 16000}
    )

    resp = _get(chicago, frame_seed, f"?owner={OWNER}&start={MONDAY_CHICAGO}")

    assert json.loads(resp.content) == GOLDEN


def test_each_day_queries_frames_views_with_frames_keys(
    chicago: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, _ = couch

    _get(chicago, frame_seed, f"?owner={OWNER}&start={MONDAY_CHICAGO}")

    pa = [opts for d, v, opts in bucket.calls if (d, v) == PA_VIEW]
    fitbit = [opts for d, v, opts in bucket.calls if (d, v) == FITBIT_VIEW]
    food = [opts for d, v, opts in bucket.calls if (d, v) == FOOD_VIEW]
    assert len(pa) == len(fitbit) == len(food) == 7
    assert pa[0] == {
        "startkey": [OWNER, MONDAY_CHICAGO, 0],
        "endkey": [OWNER, MONDAY_CHICAGO + DAY - 1, 99999999999],
        "inclusive_end": True,
    }
    assert fitbit[0] == {
        "startkey": [OWNER, "2017-07-03", 0],
        "endkey": [OWNER, "2017-07-03", 99999999999],
        "inclusive_end": True,
        "group_level": 2,
    }
    assert food[6] == {
        "startkey": [OWNER, MONDAY_CHICAGO + 6 * DAY, 0],
        "endkey": [OWNER, MONDAY_CHICAGO + 7 * DAY - 1, 9999999999999],
        "inclusive_end": True,
    }


def test_the_weight_reads_pass_the_owner_as_a_named_parameter(
    chicago: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    owner = 'x" OR "1"="1'

    resp = _get(chicago, frame_seed, f"?owner={owner}&start={MONDAY_CHICAGO}")

    assert resp.status_code == 200
    assert len(cluster.calls) == 14
    for statement, params in cluster.calls:
        assert owner not in statement
        assert "$owner" in statement
        assert f"FROM `{BUCKET}`" in statement
        assert params["owner"] == owner
    manual = [p for s, p in cluster.calls if 'type="Weight"' in s]
    assert manual[0] == {
        "owner": owner,
        "start": MONDAY_CHICAGO,
        "end": MONDAY_CHICAGO + DAY - 1,
    }
    fitbit = [p for s, p in cluster.calls if 'type="FitbitWeight"' in s]
    assert fitbit[0] == {"owner": owner, "startDate": "2017-07-03", "endDate": "2017-07-03"}


def test_a_start_inside_the_day_snaps_to_local_midnight(
    utc: TestClient, frame_seed: FrameSeed
) -> None:
    monday_utc = 1499040000

    resp = _get(utc, frame_seed, f"?owner={OWNER}&start={monday_utc + 5000.5}")

    assert resp.status_code == 200
    assert [d["date"] for d in resp.json()] == [monday_utc + i * DAY for i in range(7)]


def test_a_week_over_the_spring_dst_change_keeps_local_midnights(
    chicago: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # Monday 2017-03-06 00:00 CST; DST starts Sunday 2017-03-12 at 02:00, so
    # the last day is 23 hours long.
    bucket, _ = couch
    monday = 1488780000

    resp = _get(chicago, frame_seed, f"?owner={OWNER}&start={monday}")

    assert [d["date"] for d in resp.json()] == [monday + i * DAY for i in range(7)]
    last = [opts for d, v, opts in bucket.calls if (d, v) == PA_VIEW][6]
    assert last["startkey"] == [OWNER, monday + 6 * DAY, 0]
    assert last["endkey"] == [OWNER, monday + 6 * DAY + 23 * 3600 - 1, 99999999999]


def test_an_owner_with_no_data_is_seven_empty_days(
    chicago: TestClient, frame_seed: FrameSeed
) -> None:
    resp = _get(chicago, frame_seed, f"?owner=nobody&start={MONDAY_CHICAGO}")

    assert resp.status_code == 200
    assert resp.json() == [_empty_day(MONDAY_CHICAGO + i * DAY) for i in range(7)]


def test_javascripts_plus_concatenates_a_string_calorie(
    chicago: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, _ = couch
    bucket.add(FOOD_VIEW, [OWNER, MONDAY_CHICAGO + 10, 1], {"calories": "12", "fat": 1})

    resp = _get(chicago, frame_seed, f"?owner={OWNER}&start={MONDAY_CHICAGO}")

    assert resp.json()[0]["calories"] == "012"
    assert resp.json()[0]["fat"] == 1


@pytest.mark.parametrize(
    ("view", "value"),
    [(PA_VIEW, None), (PA_VIEW, 5), (FITBIT_VIEW, None), (FOOD_VIEW, None)],
    ids=["activity-null", "activity-number", "fitbit-null", "food-null"],
)
def test_a_row_value_frames_code_cannot_read_is_hapis_500(
    chicago: TestClient,
    frame_seed: FrameSeed,
    couch: tuple[FakeBucket, FakeCluster],
    view: tuple[str, str],
    value: Any,
) -> None:
    bucket, _ = couch
    date: Any = "2017-07-03" if view == FITBIT_VIEW else MONDAY_CHICAGO + 10
    bucket.add(view, [OWNER, date, 1], value)

    resp = _get(chicago, frame_seed, f"?owner={OWNER}&start={MONDAY_CHICAGO}")

    assert resp.status_code == 500
    assert resp.json() == INTERNAL


def test_a_view_error_is_a_fixed_500_and_one_compat_error_line(
    chicago: TestClient,
    frame_seed: FrameSeed,
    couch: tuple[FakeBucket, FakeCluster],
    caplog: pytest.LogCaptureFixture,
) -> None:
    bucket, _ = couch
    bucket.fail = FOOD_VIEW

    with caplog.at_level("ERROR", logger="openwellness_api.compat"):
        resp = _get(chicago, frame_seed, f"?owner={OWNER}&start={MONDAY_CHICAGO}")

    assert resp.status_code == 500
    assert resp.json() == INTERNAL
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [
        "compat_error route=/api/summary step=userFood/byOwnerAndDateEatenAndCreatedAt "
        "error=RuntimeError record=-"
    ]


def test_a_weight_query_error_is_a_fixed_500_naming_the_statement(
    chicago: TestClient,
    frame_seed: FrameSeed,
    couch: tuple[FakeBucket, FakeCluster],
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, cluster = couch
    cluster.fail = True

    with caplog.at_level("ERROR", logger="openwellness_api.compat"):
        resp = _get(chicago, frame_seed, f"?owner={OWNER}&start={MONDAY_CHICAGO}")

    assert resp.status_code == 500
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [
        "compat_error route=/api/summary step=N1QL_WEIGHTS error=RuntimeError record=-"
    ]


@pytest.mark.parametrize(
    "query",
    [
        f"?start={MONDAY_CHICAGO}",
        f"?owner={OWNER}",
        f"?owner={OWNER}&start=abc",
        f"?owner=&start={MONDAY_CHICAGO}",
        f"?owner={OWNER}&start={MONDAY_CHICAGO}&x=1",
        f"?owner={OWNER}&owner={OWNER}&start={MONDAY_CHICAGO}",
    ],
    ids=["no-owner", "no-start", "start-not-a-number", "empty-owner", "unknown-key", "two-owners"],
)
def test_a_query_joi_refuses_is_production_frames_400(
    chicago: TestClient, frame_seed: FrameSeed, query: str
) -> None:
    resp = _get(chicago, frame_seed, query)

    assert resp.status_code == 400
    assert resp.content == BAD_REQUEST_BYTES


def test_no_session_is_missing_authentication(chicago: TestClient) -> None:
    resp = chicago.get(f"/api/summary?owner={OWNER}&start={MONDAY_CHICAGO}")

    assert resp.status_code == 401
    assert resp.json() == MISSING_AUTH


def test_a_participant_session_is_insufficient_scope(
    chicago: TestClient, frame_seed: FrameSeed
) -> None:
    header = frame_seed.seed_session(frame_seed.seed_participant_user())

    resp = _get(chicago, frame_seed, f"?owner={OWNER}&start=1", header=header)

    assert resp.status_code == 403
    assert resp.json() == INSUFFICIENT_SCOPE


def test_a_non_root_admin_is_refused_by_the_group_check(
    chicago: TestClient, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    header = frame_seed.seed_session(frame_seed.seed_admin(root=False))

    resp = _get(chicago, frame_seed, f"?owner={OWNER}&start=1", header=header)

    assert resp.status_code == 403
    assert resp.json() == NOT_ROOT
    assert couch[0].calls == []


def test_the_summary_prefix_keeps_its_catch_all(chicago: TestClient) -> None:
    resp = chicago.post("/api/summary")

    assert resp.status_code == 404


def test_compat_deps_carry_the_cluster_for_the_weight_reads() -> None:
    from openwellness_api.compat import install_compat_deps
    from openwellness_api.compat.shared.deps import CompatDeps

    cluster = object()
    state = SimpleNamespace()
    install_compat_deps(state, db=None, bucket=None, clock=fixed_clock, cluster=cluster)

    assert state.compat_deps.cluster is cluster
    assert CompatDeps(db=None, bucket=None).cluster is None
