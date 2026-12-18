"""frame's base PageData readers over N1QL and Mongo (11-20, WINDOWS #13 part 2).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/pageData.js``
505-888 (the readers) and the models they call: ``couchbase/session.js``,
``couchbase/fitbit-heart-record.js``, ``couchbase/fitbit-sleep.js``,
``couchbase/surveyResult.js``, ``couchbase/weight.js``,
``couchbase/fitbit-weight.js``, ``mongoose/participant.js``, ``user.js``,
``admin.js``, ``fitbit.js``, ``couchbase/participantGroup.js`` and
``util.js``.

frame's base has no page ids, so no page golden proves these readers. The
route test drives them through ``GET /api/pages/{pageId}`` with a test-only
study controller in ``registry.PORTED`` (as 11-19's); the unit tests call
each reader on a ``PageData`` built as the route builds one (``cbAdmin`` is
the route's ``CompatDeps``) and assert the statement frame issues from
``FakeCluster.calls`` or the Mongo read from mongomock.

The process zone is America/Chicago (frame and ``ow_api`` read ``TZ`` from
the same ``.env``).
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

import pytest
from bson import ObjectId
from bson.errors import InvalidId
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
KEYSPACE = f"`{BUCKET}`"

# America/Chicago (CST, UTC-6).
MON_1202 = 1575266400  # Mon 2019-12-02 00:00
SUN_1208_END = 1575871199  # Sun 2019-12-08 23:59:59
NOW = fixed_clock().timestamp()  # Base's createdAt/updatedAt default (seconds)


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


def _data(deps: Any, owner: Any = OWNER, start: int = MON_1202, end: int = SUN_1208_END, **fields: Any) -> Any:
    """A base PageData as a study PageData sets it up before reading."""
    from openwellness_api.compat.coachapp.pages.moment import from_unix
    from openwellness_api.compat.coachapp.pages.page_data import PageData

    data = PageData({"studyId": fields.pop("studyId", WELLS_ID), "cbAdmin": deps})
    data.owner = owner
    data.start_date = from_unix(start)
    data.end_date = from_unix(end)
    for name, value in fields.items():
        setattr(data, name, value)
    return data


def _filled(statement: str) -> str:
    return statement.replace("{keyspace}", KEYSPACE)


def _statements(cluster: FakeCluster) -> list[str]:
    return [statement for statement, _ in cluster.calls]


def _session(cluster: FakeCluster, doc_id: str, owner: str, start_ms: int, created: int, **extra: Any) -> None:
    cluster.put(
        doc_id,
        {
            "type": "Session",
            "owner": owner,
            "studyId": WELLS_ID,
            "timeStartInMS": start_ms,
            "createdAt": created,
            **extra,
        },
    )


# --------------------------------------------------------------------------- #
# Test-only study controller (never under src/)
# --------------------------------------------------------------------------- #


def _reader_controller() -> type[Any]:
    from openwellness_api.compat.coachapp.pages.controller import PageController
    from openwellness_api.compat.coachapp.pages.moment import from_unix
    from openwellness_api.compat.coachapp.pages.page_data import PageData
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    class _QueryReaderPageData(PageData):
        def __init__(self, page_input: dict[str, Any] | None = None) -> None:
            super().__init__(page_input)
            page_input = page_input or {}
            self.owner = page_input.get("owner", MISSING)
            self.start_date = from_unix(page_input.get("start", MISSING))
            self.end_date = from_unix(page_input.get("end", MISSING))

        def fetch_for(self, page_id: str) -> None:
            self.fetch_sessions()
            self.fetch_participant()

    class _QueryReaderPageView(PageView):
        def generate_content(self, page_id: str) -> Any:
            data = self.data
            return [{"sessions": data.field("sessions"), "participant": data.field("participant")}]

    class _QueryReaderController(PageController):
        namespace = "readers"
        page_data_cls = _QueryReaderPageData
        page_view_cls = _QueryReaderPageView

    return _QueryReaderController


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


def _seed_sessions(cluster: FakeCluster, owner: str) -> None:
    _session(cluster, "s-late", owner, MON_1202 * 1000 + 5000, 1575400000, name="late")
    _session(cluster, "s-early", owner, MON_1202 * 1000 + 9000, 1575300000, name="early")
    _session(cluster, "s-after", owner, SUN_1208_END * 1000 + 1, 1575300001, name="after")
    _session(cluster, "s-other", OTHER, MON_1202 * 1000 + 5000, 1575300002, name="other")


# --------------------------------------------------------------------------- #
# Task 1 (tracer): sessions and the participant end to end
# --------------------------------------------------------------------------- #


def test_a_study_page_data_serves_sessions_and_participant_through_the_route(
    client: TestClient,
    frame_seed: FrameSeed,
    frame_db: Any,
    couch: tuple[FakeBucket, FakeCluster],
) -> None:
    _, cluster = couch
    participant = seed_participant(frame_db, WELLS_ID, isActive=False)
    _seed_sessions(cluster, participant)

    resp = client.get(
        f"/api/pages/readers?studyId={WELLS_ID}&owner={participant}&start={MON_1202}&end={SUN_1208_END}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 200, resp.text
    [page] = resp.json()
    # fetchSessions: the owner's sessions in the window, createdAt order, as
    # Session model objects (Base's defaults, the row, then type).
    assert [s["name"] for s in page["sessions"]] == ["early", "late"]
    assert page["sessions"][0] == {
        "owner": participant,
        "studyId": WELLS_ID,
        "updatedBy": participant,
        "createdAt": 1575300000,
        "updatedAt": NOW,
        "type": "Session",
        "timeStartInMS": MON_1202 * 1000 + 9000,
        "name": "early",
    }
    # fetchParticipant: the mongoose document, schema defaults filled.
    got = page["participant"]
    assert got["_id"] == participant
    assert got["studyId"] == WELLS_ID
    assert got["participantNumber"] == "P100"
    assert got["isActive"] is False
    assert got["participantType"] == 0
    assert got["timeCreated"] == "2026-12-04T12:00:00.000Z"


class _SecretCluster(FakeCluster):
    """A query service whose failure carries text no reply or log may hold."""

    def query(self, statement: str, options: Any = None) -> Any:
        raise RuntimeError(SECRET)


def test_a_failing_query_is_d12s_400_with_one_compat_error_line(
    frame_db: Any,
    frame_seed: FrameSeed,
    ported: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    from openwellness_api.compat.shared.deps import CompatDeps
    from openwellness_api.main import create_app

    participant = seed_participant(frame_db, WELLS_ID)
    app = create_app()
    app.state.compat_deps = CompatDeps(
        db=frame_db, bucket=FakeBucket(), clock=fixed_clock, cluster=_SecretCluster()
    )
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


def test_n1ql_sessions_is_frames_generate_fetch_query_parameterized() -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    assert model_queries.N1QL_SESSIONS == (
        'SELECT {keyspace}.* FROM {keyspace} WHERE type="Session" AND owner=$owner'
        " AND timeStartInMS BETWEEN $start AND $end ORDER BY createdAt"
    )


def test_fetch_sessions_binds_owner_and_millisecond_bounds(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    _, cluster = couch
    _data(deps).fetch_sessions()

    [(statement, params)] = cluster.calls
    assert statement == _filled(model_queries.N1QL_SESSIONS)
    assert params == {"owner": OWNER, "start": MON_1202 * 1000, "end": SUN_1208_END * 1000}
    # T-11-64: the request's values arrive only as named parameters.
    assert OWNER not in statement
    assert str(MON_1202) not in statement


def test_fetch_sessions_builds_session_objects_in_created_at_order(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _seed_sessions(cluster, OWNER)
    _session(cluster, "s-study", OWNER, MON_1202 * 1000 + 1, 1575350000, name="mid", studyId="")

    data = _data(deps)
    got = data.fetch_sessions()

    assert data.sessions is got
    assert [s["name"] for s in got] == ["early", "mid", "late"]
    assert list(got[0]) == [
        "owner",
        "studyId",
        "updatedBy",
        "createdAt",
        "updatedAt",
        "type",
        "timeStartInMS",
        "name",
    ]
    # new Session(owner, obj.studyId, obj): a falsy studyId is ''.
    assert got[1]["studyId"] == ""
    assert got[0]["type"] == "Session"


def test_fetch_sessions_bounds_are_inclusive(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    _, cluster = couch
    _session(cluster, "at-start", OWNER, MON_1202 * 1000, 1, name="at-start")
    _session(cluster, "before", OWNER, MON_1202 * 1000 - 1, 2, name="before")
    _session(cluster, "at-end", OWNER, SUN_1208_END * 1000, 3, name="at-end")
    _session(cluster, "past-end", OWNER, SUN_1208_END * 1000 + 1, 4, name="past-end")

    got = _data(deps).fetch_sessions()

    assert [s["name"] for s in got] == ["at-start", "at-end"]


def test_fetch_sessions_with_no_rows_is_empty(deps: Any) -> None:
    data = _data(deps)
    assert data.fetch_sessions() == []
    assert data.sessions == []


def test_the_fake_query_service_refuses_an_unknown_statement() -> None:
    cluster = FakeCluster()
    with pytest.raises(AssertionError):
        cluster.query("SELECT 1", None)
    with pytest.raises(AssertionError):
        # A substring of a known statement is not the statement.
        from openwellness_api.compat.coachapp.pages import model_queries

        cluster.query(_filled(model_queries.N1QL_SESSIONS) + " LIMIT 1", None)


def _participant_doc(frame_db: Any, **fields: Any) -> ObjectId:
    pid = ObjectId()
    frame_db["participants"].insert_one({"_id": pid, "studyId": ObjectId(WELLS_ID), **fields})
    return pid


def test_fetch_participant_fills_mongoose_defaults(deps: Any, frame_db: Any) -> None:
    pid = _participant_doc(frame_db, couchId="c-1", startWeight=180)

    data = _data(deps, owner=str(pid))
    got = data.fetch_participant()

    assert data.participant is got
    assert got["_id"] == pid
    assert got["couchId"] == "c-1"
    assert got["startWeight"] == 180
    # Absent paths take the schema defaults mongoose applies on hydration.
    assert got["isActive"] is True
    assert got["isDropped"] is False
    assert got["participantType"] == 0
    assert got["participantNumber"] is None
    assert got["heightInInches"] == 0.0
    assert got["googleId"] is None
    assert got["participantStates"] is None
    assert got["timeCreated"] == fixed_clock()
    # No default: an absent path stays absent.
    assert "userId" not in got
    assert "assignedCoachId" not in got
    assert "tz" not in got


def test_fetch_participant_keeps_stored_values_over_defaults(deps: Any, frame_db: Any) -> None:
    from datetime import datetime

    created = datetime(2019, 1, 2, 3, 4, 5)
    pid = _participant_doc(
        frame_db, isActive=False, participantType=3, participantNumber="P7", timeCreated=created
    )

    got = _data(deps, owner=str(pid)).fetch_participant()

    assert got["isActive"] is False
    assert got["participantType"] == 3
    assert got["participantNumber"] == "P7"
    assert got["timeCreated"] == created


def test_fetch_participant_key_order_is_mongooses_hydration_order(deps: Any, frame_db: Any) -> None:
    pid = _participant_doc(frame_db, couchId="c-1", participantNumber="P1")

    got = _data(deps, owner=str(pid)).fetch_participant()

    # Non-function defaults are set before the stored fields (schema order;
    # a stored value takes its default's place), then the stored fields
    # mongoose has not placed, then Date.now's timeCreated.
    assert list(got) == [
        "isActive",
        "isDropped",
        "googleId",
        "deviceId",
        "participantNumber",
        "user",
        "couchbaseUser",
        "condition",
        "settings",
        "study",
        "coach",
        "assessmentWeight",
        "startWeight",
        "participantType",
        "heightInInches",
        "participantStates",
        "age",
        "gender",
        "_id",
        "studyId",
        "couchId",
        "timeCreated",
    ]


def test_fetch_participant_with_no_document_is_none(deps: Any) -> None:
    data = _data(deps, owner=OTHER)
    assert data.fetch_participant() is None
    assert data.participant is None


def test_fetch_participant_with_no_owner_matches_nothing(deps: Any, frame_db: Any) -> None:
    _participant_doc(frame_db)
    # new ObjectID(undefined) is a fresh id.
    assert _data(deps, owner=MISSING).fetch_participant() is None
    assert _data(deps, owner=None).fetch_participant() is None


def test_fetch_participant_with_an_owner_that_cannot_cast_raises(deps: Any) -> None:
    with pytest.raises(InvalidId):
        _data(deps, owner="not-an-object-id").fetch_participant()


# --------------------------------------------------------------------------- #
# Task 2: the other N1QL readers
# --------------------------------------------------------------------------- #

MODEL_QUERIES = "openwellness_api.compat.coachapp.pages.model_queries"
SUMMARY = "openwellness_api.compat.coachapp.summary"


def test_the_five_statements_are_collected_for_the_explain_gate() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    collected = n1ql_explain.collect()
    ours = sorted(name for module, name, _ in collected if module == MODEL_QUERIES)
    assert ours == [
        "N1QL_FITBIT_HEART_RECORDS",
        "N1QL_FITBIT_SLEEP",
        "N1QL_SESSIONS",
        "N1QL_SESSIONS_BY_TYPE",
        "N1QL_SURVEY_RESULTS",
    ]
    # fetch_weights reuses the summary's two statements without redefining them.
    weights = [(module, name) for module, name, _ in collected if name in ("N1QL_WEIGHTS", "N1QL_FITBIT_WEIGHTS")]
    assert sorted(weights) == [(SUMMARY, "N1QL_FITBIT_WEIGHTS"), (SUMMARY, "N1QL_WEIGHTS")]


def test_every_new_statement_is_a_select_that_binds_the_owner() -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    for name in ("N1QL_SESSIONS", "N1QL_SESSIONS_BY_TYPE", "N1QL_FITBIT_HEART_RECORDS", "N1QL_FITBIT_SLEEP", "N1QL_SURVEY_RESULTS"):
        statement = getattr(model_queries, name)
        assert statement.startswith("SELECT "), name
        assert "$owner" in statement, name
        assert "{keyspace}" in statement, name


# fetchSessionByType ------------------------------------------------------- #


def test_n1ql_sessions_by_type_is_frames_fetch_by_session_type_parameterized() -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    assert model_queries.N1QL_SESSIONS_BY_TYPE == (
        'SELECT {keyspace}.*, META().id AS _ow_doc_id FROM {keyspace} WHERE type="Session" AND owner=$owner'
        " AND sessionType=$sessionType"
        " AND createdAt >= $start AND createdAt <= $end ORDER BY createdAt DESC"
    )


def test_fetch_session_by_type_binds_owner_type_and_second_bounds(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    _, cluster = couch
    _data(deps).fetch_session_by_type(2)

    [(statement, params)] = cluster.calls
    assert statement == _filled(model_queries.N1QL_SESSIONS_BY_TYPE)
    assert params == {"owner": OWNER, "sessionType": 2, "start": MON_1202, "end": SUN_1208_END}
    assert OWNER not in statement


def _typed_session(cluster: FakeCluster, doc_id: str, owner: str, session_type: int, created: int) -> None:
    cluster.put(doc_id, {"type": "Session", "owner": owner, "sessionType": session_type, "createdAt": created, "name": doc_id})


def test_fetch_session_by_type_keeps_one_map_of_raw_rows_newest_first(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _typed_session(cluster, "v-old", OWNER, 0, MON_1202 + 10)
    _typed_session(cluster, "v-new", OWNER, 0, MON_1202 + 20)
    _typed_session(cluster, "a-1", OWNER, 1, MON_1202 + 30)
    _typed_session(cluster, "v-other", OTHER, 0, MON_1202 + 40)

    data = _data(deps)
    first = data.fetch_session_by_type(0)
    second = data.fetch_session_by_type(1)

    assert first is second is data.sessions_by_type
    assert list(second) == [0, 1]
    assert [s["name"] for s in second[0]] == ["v-new", "v-old"]
    # Raw rows: no Base defaults, no model object.
    assert second[1] == [{"type": "Session", "owner": OWNER, "sessionType": 1, "createdAt": MON_1202 + 30, "name": "a-1"}]


def test_fetch_session_by_type_drops_sync_gateways_revision_copies(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _typed_session(cluster, "v-1", OWNER, 0, MON_1202 + 10)
    _typed_session(cluster, "_sync:rev:v-1:34:1-abc", OWNER, 0, MON_1202 + 20)

    assert [s["name"] for s in _data(deps).fetch_session_by_type(0)[0]] == ["v-1"]


def test_fetch_session_by_type_bounds_are_inclusive(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    _, cluster = couch
    _typed_session(cluster, "at-start", OWNER, 0, MON_1202)
    _typed_session(cluster, "before", OWNER, 0, MON_1202 - 1)
    _typed_session(cluster, "at-end", OWNER, 0, SUN_1208_END)
    _typed_session(cluster, "past-end", OWNER, 0, SUN_1208_END + 1)

    got = _data(deps).fetch_session_by_type(0)

    assert [s["name"] for s in got[0]] == ["at-end", "at-start"]


def test_fetch_session_by_type_with_no_rows_holds_the_type_with_empty(deps: Any) -> None:
    data = _data(deps)
    assert data.fetch_session_by_type(3) == {3: []}


# fetchFitbitHeartRecords --------------------------------------------------- #


def test_n1ql_fitbit_heart_records_is_frames_fetch_between_parameterized() -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    assert model_queries.N1QL_FITBIT_HEART_RECORDS == (
        'SELECT meta().id, * FROM {keyspace} WHERE type="FitbitHeartRecord" AND owner=$owner'
        " AND fitbitDate >= $start AND fitbitDate <= $end"
        " ORDER BY fitbitDate, createdAt DESC"
    )


def _heart(cluster: FakeCluster, doc_id: str, owner: str, day: str, created: int) -> None:
    cluster.put(doc_id, {"type": "FitbitHeartRecord", "owner": owner, "fitbitDate": day, "createdAt": created, "fatBurn": 10})


def test_fetch_fitbit_heart_records_binds_owner_and_local_dates(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    _, cluster = couch
    _data(deps).fetch_fitbit_heart_records()

    [(statement, params)] = cluster.calls
    assert statement == _filled(model_queries.N1QL_FITBIT_HEART_RECORDS)
    assert params == {"owner": OWNER, "start": "2019-12-02", "end": "2019-12-08"}
    assert OWNER not in statement


def test_fetch_fitbit_heart_records_are_raw_rows_in_date_then_newest_order(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _heart(cluster, "h-b", OWNER, "2019-12-04", 1)
    _heart(cluster, "h-a-old", OWNER, "2019-12-03", 1)
    _heart(cluster, "h-a-new", OWNER, "2019-12-03", 2)
    _heart(cluster, "h-other", OTHER, "2019-12-03", 3)

    data = _data(deps)
    got = data.fetch_fitbit_heart_records()

    assert data.fitbit_heart_records is got
    assert [row["id"] for row in got] == ["h-a-new", "h-a-old", "h-b"]
    assert got[0] == {
        "id": "h-a-new",
        BUCKET: {"type": "FitbitHeartRecord", "owner": OWNER, "fitbitDate": "2019-12-03", "createdAt": 2, "fatBurn": 10},
    }


def test_fetch_fitbit_heart_records_drops_sync_gateways_revision_copies(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _heart(cluster, "h-1", OWNER, "2019-12-03", 1)
    _heart(cluster, "_sync:rev:h-1:34:1-abc", OWNER, "2019-12-03", 2)

    assert [row["id"] for row in _data(deps).fetch_fitbit_heart_records()] == ["h-1"]


def test_fetch_fitbit_heart_records_end_date_is_inclusive(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    _, cluster = couch
    _heart(cluster, "h-first", OWNER, "2019-12-02", 1)
    _heart(cluster, "h-before", OWNER, "2019-12-01", 1)
    _heart(cluster, "h-last", OWNER, "2019-12-08", 1)
    _heart(cluster, "h-after", OWNER, "2019-12-09", 1)

    got = _data(deps).fetch_fitbit_heart_records()

    assert [row["id"] for row in got] == ["h-first", "h-last"]


def test_fetch_fitbit_heart_records_with_no_rows_is_empty(deps: Any) -> None:
    assert _data(deps).fetch_fitbit_heart_records() == []


# fetchFitbitSleep ---------------------------------------------------------- #


def test_n1ql_fitbit_sleep_is_frames_fitbit_sleep_fetch_parameterized() -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    assert model_queries.N1QL_FITBIT_SLEEP == (
        'SELECT {keyspace}.*, META().id AS _ow_doc_id FROM {keyspace} WHERE type="FitbitSleep" AND owner=$owner'
        " AND fitbitDate >= $start AND fitbitDate <= $end"
        " ORDER BY fitbitDate, createdAt DESC"
    )


def _sleep(cluster: FakeCluster, doc_id: str, owner: str, day: str, created: int, **extra: Any) -> None:
    body = {"type": "FitbitSleep", "owner": owner, "fitbitDate": day, "createdAt": created, "id": doc_id, "minutes": 400}
    body.update(extra)
    cluster.put(doc_id, body, rev=f"2-{doc_id}")


def test_fetch_fitbit_sleep_binds_owner_and_dates_then_reads_each_document(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages import couch as couch_reads
    from openwellness_api.compat.coachapp.pages import model_queries

    _, cluster = couch
    _sleep(cluster, "fs-1", OWNER, "2019-12-03", 5)
    _data(deps).fetch_fitbit_sleep()

    (statement, params), (by_id, id_params) = cluster.calls
    assert statement == _filled(model_queries.N1QL_FITBIT_SLEEP)
    assert params == {"owner": OWNER, "start": "2019-12-02", "end": "2019-12-08"}
    assert OWNER not in statement
    assert by_id == _filled(couch_reads.N1QL_DOCS_BY_ID)
    assert id_params == {"ids": ["fs-1"]}


def test_fetch_fitbit_sleep_builds_fitbit_sleep_objects_in_statement_order(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _sleep(cluster, "fs-b", OWNER, "2019-12-04", 1)
    _sleep(cluster, "fs-a-old", OWNER, "2019-12-03", 1)
    _sleep(cluster, "fs-a-new", OWNER, "2019-12-03", 2, studyId=WELLS_ID)
    _sleep(cluster, "fs-other", OTHER, "2019-12-03", 3)

    data = _data(deps)
    got = data.fetch_fitbit_sleep()

    assert data.fitbit_sleep is got
    assert [s["id"] for s in got] == ["fs-a-new", "fs-a-old", "fs-b"]
    assert got[0] == {
        "owner": OWNER,
        "studyId": WELLS_ID,
        "updatedBy": OWNER,
        "createdAt": 2,
        "updatedAt": NOW,
        "type": "FitbitSleep",
        "fitbitDate": "2019-12-03",
        "id": "fs-a-new",
        "minutes": 400,
        "_sync": {"rev": "2-fs-a-new"},
    }
    assert list(got[0]) == ["owner", "studyId", "updatedBy", "createdAt", "updatedAt", "type", "fitbitDate", "id", "minutes", "_sync"]
    assert got[1]["studyId"] == ""


def test_fetch_fitbit_sleep_drops_sync_gateways_revision_copies(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _sleep(cluster, "fs-1", OWNER, "2019-12-03", 1)
    # A copy's body keeps the document's own id, so only the key tells them apart.
    _sleep(cluster, "_sync:rev:fs-1:34:1-abc", OWNER, "2019-12-03", 2, id="fs-1")

    got = _data(deps).fetch_fitbit_sleep()

    assert [(s["id"], s["_sync"]) for s in got] == [("fs-1", {"rev": "2-fs-1"})]


def test_fetch_fitbit_sleep_end_date_is_inclusive(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    _, cluster = couch
    _sleep(cluster, "fs-last", OWNER, "2019-12-08", 1)
    _sleep(cluster, "fs-after", OWNER, "2019-12-09", 1)
    _sleep(cluster, "fs-first", OWNER, "2019-12-02", 1)
    _sleep(cluster, "fs-before", OWNER, "2019-12-01", 1)

    assert [s["id"] for s in _data(deps).fetch_fitbit_sleep()] == ["fs-first", "fs-last"]


def test_fetch_fitbit_sleep_skips_a_row_whose_document_is_gone(
    deps: Any, couch: tuple[FakeBucket, FakeCluster], caplog: pytest.LogCaptureFixture
) -> None:
    _, cluster = couch
    _sleep(cluster, "fs-1", OWNER, "2019-12-03", 1)
    # A row whose own id names no document (frame's getDoc 404, caught).
    _sleep(cluster, "fs-2", OWNER, "2019-12-04", 1, id="fs-missing")

    with caplog.at_level(logging.WARNING):
        got = _data(deps).fetch_fitbit_sleep()

    assert [s["id"] for s in got] == ["fs-1"]
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == ["pages_reader_skip step=N1QL_FITBIT_SLEEP error=LookupError record=fs-missing"]


class _DocsDownCluster(FakeCluster):
    """A query service whose keyed document read fails."""

    def query(self, statement: str, options: Any = None) -> Any:
        if "USE KEYS $ids" in statement:
            raise RuntimeError(SECRET)
        return super().query(statement, options)


def test_fetch_fitbit_sleep_skips_every_row_when_the_document_read_fails(
    frame_db: Any, caplog: pytest.LogCaptureFixture
) -> None:
    from openwellness_api.compat.shared.deps import CompatDeps

    cluster = _DocsDownCluster()
    _sleep(cluster, "fs-1", OWNER, "2019-12-03", 1)
    _sleep(cluster, "fs-2", OWNER, "2019-12-04", 1)
    deps = CompatDeps(db=frame_db, bucket=FakeBucket(), clock=fixed_clock, cluster=cluster)

    with caplog.at_level(logging.WARNING):
        got = _data(deps).fetch_fitbit_sleep()

    assert got == []
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == ["pages_reader_skip step=N1QL_FITBIT_SLEEP error=RuntimeError record=-"]
    assert SECRET not in caplog.text


def test_fetch_fitbit_sleep_with_no_rows_reads_no_document(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    _, cluster = couch
    assert _data(deps).fetch_fitbit_sleep() == []
    assert len(cluster.calls) == 1


# fetchSurveyResults -------------------------------------------------------- #


def test_n1ql_survey_results_is_frames_survey_result_query_with_kind_null() -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    assert model_queries.N1QL_SURVEY_RESULTS == (
        "SELECT {keyspace}.*, META().id, META().xattrs._sync.rev AS _rev FROM {keyspace}"
        " USE KEYS (SELECT RAW META().id FROM {keyspace}"
        " WHERE type='SurveyResult' AND owner=$owner AND surveyDate BETWEEN $start AND $end"
        " AND (kind IS MISSING OR kind IS NULL) ORDER BY surveyDate, createdAt)"
    )


def _survey(cluster: FakeCluster, doc_id: str, owner: str, day: str, created: int, **extra: Any) -> None:
    cluster.put(
        doc_id,
        {"type": "SurveyResult", "owner": owner, "surveyDate": day, "createdAt": created, "label": doc_id, **extra},
        rev=f"4-{doc_id}",
    )


def test_fetch_survey_results_binds_owner_and_dates(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    from openwellness_api.compat.coachapp.pages import model_queries

    _, cluster = couch
    _data(deps).fetch_survey_results()

    [(statement, params)] = cluster.calls
    assert statement == _filled(model_queries.N1QL_SURVEY_RESULTS)
    assert params == {"owner": OWNER, "start": "2019-12-02", "end": "2019-12-08"}
    assert OWNER not in statement


def test_fetch_survey_results_keys_rows_by_date_and_a_later_row_wins(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _survey(cluster, "sr-late", OWNER, "2019-12-03", 20)
    _survey(cluster, "sr-early", OWNER, "2019-12-03", 10)
    _survey(cluster, "sr-next", OWNER, "2019-12-05", 5)
    _survey(cluster, "sr-kind", OWNER, "2019-12-04", 5, kind=2)
    _survey(cluster, "sr-other", OTHER, "2019-12-04", 5)

    data = _data(deps)
    got = data.fetch_survey_results()

    assert data.survey_results is got
    assert list(got) == ["2019-12-03", "2019-12-05"]
    assert got["2019-12-03"] == {
        "type": "SurveyResult",
        "owner": OWNER,
        "surveyDate": "2019-12-03",
        "createdAt": 20,
        "label": "sr-late",
        "id": "sr-late",
        "_rev": "4-sr-late",
    }


def test_fetch_survey_results_keeps_a_revision_copy_as_frame_does(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    # SurveyResult.query has no ``meta().id NOT LIKE "_sync:rev%"`` (surveyResult.js 113-135).
    _, cluster = couch
    _survey(cluster, "sr-1", OWNER, "2019-12-03", 10)
    _survey(cluster, "_sync:rev:sr-1:34:1-abc", OWNER, "2019-12-04", 10)

    got = _data(deps).fetch_survey_results()

    assert {day: row["id"] for day, row in got.items()} == {
        "2019-12-03": "sr-1",
        "2019-12-04": "_sync:rev:sr-1:34:1-abc",
    }


def test_fetch_survey_results_bounds_are_inclusive(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    _, cluster = couch
    _survey(cluster, "first", OWNER, "2019-12-02", 1)
    _survey(cluster, "before", OWNER, "2019-12-01", 1)
    _survey(cluster, "last", OWNER, "2019-12-08", 1)
    _survey(cluster, "after", OWNER, "2019-12-09", 1)

    assert list(_data(deps).fetch_survey_results()) == ["2019-12-02", "2019-12-08"]


def test_fetch_survey_results_with_no_rows_is_an_empty_object(deps: Any) -> None:
    data = _data(deps)
    assert data.fetch_survey_results() == {}
    assert data.survey_results == {}


# fetchWeights -------------------------------------------------------------- #


def _weight(cluster: FakeCluster, doc_id: str, owner: str, created: int, pounds: float) -> None:
    cluster.put(
        doc_id,
        {"type": "Weight", "owner": owner, "weight": pounds, "createdAt": created, "createdAtTzOffset": -21600},
    )


def _fitbit_weight(cluster: FakeCluster, doc_id: str, owner: str, day: str, created: int, kg: float) -> None:
    cluster.put(
        doc_id,
        {
            "type": "FitbitWeight",
            "owner": owner,
            "fitbitDate": day,
            "date": day,
            "weight": kg,
            "time": "08:15:00",
            "createdAt": created,
        },
    )


def test_fetch_weights_runs_the_summary_weight_statements(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp import summary

    _, cluster = couch
    _data(deps).fetch_weights()

    assert cluster.calls == [
        (_filled(summary.N1QL_WEIGHTS), {"owner": OWNER, "start": MON_1202, "end": SUN_1208_END}),
        (
            _filled(summary.N1QL_FITBIT_WEIGHTS),
            {"owner": OWNER, "startDate": "2019-12-02", "endDate": "2019-12-08"},
        ),
    ]


def test_fetch_weights_keeps_the_latest_weight_per_day_in_date_order(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    from openwellness_api.compat.coachapp.pages.page_data import js_prop

    _, cluster = couch
    # 2019-12-03 19:06:40 UTC, local (UTC-6) 13:06:40: date 2019-12-03.
    _weight(cluster, "w-old", OWNER, 1575400000, 181.5)
    _weight(cluster, "w-new", OWNER, 1575400100, 180.0)
    _weight(cluster, "w-other", OTHER, 1575400200, 150.0)
    _fitbit_weight(cluster, "fw-1", OWNER, "2019-12-02", 1575300000, 80)

    data = _data(deps)
    got = data.fetch_weights()

    assert data.weights is got
    assert [w["id"] for w in got] == ["fw-1", "w-new"]
    assert got[1] == {
        "type": "Weight",
        "owner": OWNER,
        "weight": 180.0,
        "createdAt": 1575400100,
        "createdAtTzOffset": -21600,
        "id": "w-new",
        "date": "2019-12-03",
        "weightType": "Manual",
    }
    # Weight.ymd is a class getter: js_prop reads it, the dict does not hold it.
    assert js_prop(got[1], "ymd") == "2019-12-03"
    assert "ymd" not in got[1]
    assert got[0] == {
        "type": "FitbitWeight",
        "owner": OWNER,
        "fitbitDate": "2019-12-02",
        "date": "2019-12-02",
        "weight": 80 * 2.2046,
        "time": 1575274500,  # 2019-12-02T08:15:00Z
        "createdAt": 1575300000,
        "id": "fw-1",
        "weightType": "Aria",
    }
    assert list(got[0]) == ["type", "owner", "fitbitDate", "date", "weight", "time", "createdAt", "id", "weightType"]


def test_fetch_weights_drops_sync_gateways_revision_copies(
    deps: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    _, cluster = couch
    _weight(cluster, "w-1", OWNER, 1575400000, 181.5)
    _weight(cluster, "_sync:rev:w-1:34:1-abc", OWNER, 1575400100, 170.0)
    _fitbit_weight(cluster, "fw-1", OWNER, "2019-12-05", 1575500000, 80)
    _fitbit_weight(cluster, "_sync:rev:fw-1:34:1-abc", OWNER, "2019-12-05", 1575500100, 70)

    assert [w["id"] for w in _data(deps).fetch_weights()] == ["w-1", "fw-1"]


def test_fetch_weights_bounds_are_inclusive(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    _, cluster = couch
    _weight(cluster, "w-start", OWNER, MON_1202, 1.0)
    _weight(cluster, "w-before", OWNER, MON_1202 - 1, 2.0)
    _fitbit_weight(cluster, "fw-end", OWNER, "2019-12-08", 1, 3.0)
    _fitbit_weight(cluster, "fw-after", OWNER, "2019-12-09", 1, 4.0)

    got = _data(deps).fetch_weights()

    assert sorted(w["id"] for w in got) == ["fw-end", "w-start"]


def test_fetch_weights_with_no_rows_is_empty(deps: Any) -> None:
    data = _data(deps)
    assert data.fetch_weights() == []
    assert data.weights == []


# --------------------------------------------------------------------------- #
# Task 3: the other Mongo readers
# --------------------------------------------------------------------------- #

PG_VIEW = ("participantGroup", "byStudyAndCreatedAt")
GOOGLE_FILTER_KEYS = ("participantId", "provider", "supersededAt")
FULL_SCOPE = " ".join(
    [
        "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
        "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
        "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
    ]
)


def _user(frame_db: Any, **fields: Any) -> ObjectId:
    uid = ObjectId()
    frame_db["users"].insert_one({"_id": uid, "email": "Pat@Example.org", "username": "Pat_1", **fields})
    return uid


def _admin(frame_db: Any, **fields: Any) -> ObjectId:
    aid = ObjectId()
    doc: dict[str, Any] = {"_id": aid, "name": {"first": "Ada", "last": "Lovelace"}, **fields}
    frame_db["admins"].insert_one(doc)
    return aid


# fetchUser / fetchCoach ---------------------------------------------------- #


def test_fetch_user_reads_the_participant_first_and_applies_the_schema(deps: Any, frame_db: Any) -> None:
    uid = _user(frame_db)
    pid = _participant_doc(frame_db, userId=uid)

    data = _data(deps, owner=str(pid))
    got = data.fetch_user()

    assert data.participant["_id"] == pid
    assert data.user is got
    # new User(doc): lowercase conversions, defaults appended in schema order.
    assert got == {
        "_id": uid,
        "email": "pat@example.org",
        "username": "pat_1",
        "isActive": True,
        "roles": {},
        "timeCreated": fixed_clock(),
        "location": "",
        "verifiedId": "",
    }
    assert list(got) == ["_id", "email", "username", "isActive", "roles", "timeCreated", "location", "verifiedId"]


def test_fetch_user_uses_a_participant_already_set(deps: Any, frame_db: Any) -> None:
    uid = _user(frame_db, isActive="FALSE", roles={"participant": {"pid": "p", "pnum": None}})

    got = _data(deps, participant={"userId": uid}).fetch_user()

    assert got["isActive"] is False
    assert got["roles"] == {"participant": {"pid": "p", "pnum": None}}


def test_fetch_user_refuses_a_document_outside_the_schema(deps: Any, frame_db: Any) -> None:
    from openwellness_api.compat.shared.joi import JoiError

    uid = ObjectId()
    frame_db["users"].insert_one({"_id": uid, "email": "pat@example.org"})  # no username
    with pytest.raises(JoiError):
        _data(deps, participant={"userId": uid}).fetch_user()
    other = ObjectId()
    frame_db["users"].insert_one({"_id": other, "email": "not an email", "username": "pat"})
    with pytest.raises(JoiError):
        _data(deps, participant={"userId": other}).fetch_user()
    token = ObjectId()
    frame_db["users"].insert_one({"_id": token, "email": "pat@example.org", "username": "pat smith"})
    with pytest.raises(JoiError):
        _data(deps, participant={"userId": token}).fetch_user()


def test_fetch_user_with_no_document_or_no_user_id_is_none(deps: Any) -> None:
    assert _data(deps, participant={"userId": ObjectId()}).fetch_user() is None
    # findById(undefined): a fresh ObjectID matches nothing.
    assert _data(deps, participant={"participantNumber": "P1"}).fetch_user() is None
    assert _data(deps, participant={"userId": None}).fetch_user() is None


def test_fetch_user_with_no_participant_is_a_type_error(deps: Any) -> None:
    # this.participant.userId on null.
    with pytest.raises(TypeError):
        _data(deps, owner=OTHER).fetch_user()


def test_fetch_coach_reads_the_admin_and_applies_the_schema(deps: Any, frame_db: Any) -> None:
    aid = _admin(frame_db, user={"id": "u-1", "name": "Ada"})
    pid = _participant_doc(frame_db, assignedCoachId=aid)

    data = _data(deps, owner=str(pid))
    got = data.fetch_coach()

    assert data.participant["_id"] == pid
    assert data.coach is got
    assert got == {
        "_id": aid,
        "name": {"first": "Ada", "last": "Lovelace"},
        "user": {"id": "u-1", "name": "ada", "location": ""},
        "groups": {},
        "timeCreated": fixed_clock(),
    }
    assert list(got) == ["_id", "name", "user", "groups", "timeCreated"]


def test_fetch_coach_refuses_a_document_outside_the_schema(deps: Any, frame_db: Any) -> None:
    from openwellness_api.compat.shared.joi import JoiError

    aid = ObjectId()
    frame_db["admins"].insert_one({"_id": aid, "name": {"last": "Lovelace"}})  # no first name
    with pytest.raises(JoiError):
        _data(deps, participant={"assignedCoachId": aid}).fetch_coach()


def test_fetch_coach_with_no_document_or_no_participant(deps: Any) -> None:
    assert _data(deps, participant={"assignedCoachId": ObjectId()}).fetch_coach() is None
    assert _data(deps, participant={"assignedCoachId": None}).fetch_coach() is None
    with pytest.raises(TypeError):
        _data(deps, owner=OTHER).fetch_coach()


def test_coach_last_first_name_reads_the_fetched_coach(deps: Any, frame_db: Any) -> None:
    aid = _admin(frame_db)
    data = _data(deps, participant={"assignedCoachId": aid})
    data.fetch_coach()
    assert data.coach_last_first_name == "Lovelace, Ada"


# fetchFitbit -------------------------------------------------------------- #


class _RecordingCollection:
    def __init__(self, inner: Any, fail: bool = False) -> None:
        self.inner = inner
        self.fail = fail
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def find_one(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append((args, kwargs))
        if self.fail:
            raise RuntimeError(SECRET)
        return self.inner.find_one(*args, **kwargs)


class _RecordingDb:
    """frame's Mongo with the ``fitbits`` reads recorded."""

    def __init__(self, db: Any, fail: bool = False) -> None:
        self.db = db
        self.fitbits = _RecordingCollection(db["fitbits"], fail)

    def __getitem__(self, name: str) -> Any:
        return self.fitbits if name == "fitbits" else self.db[name]


def _fitbit_deps(frame_db: Any, fail: bool = False) -> tuple[Any, _RecordingDb]:
    from openwellness_api.compat.shared.deps import CompatDeps

    db = _RecordingDb(frame_db, fail)
    return CompatDeps(db=db, bucket=FakeBucket(), clock=fixed_clock, cluster=FakeCluster()), db


def _google(frame_db: Any, owner: str = OWNER, **fields: Any) -> ObjectId:
    rid = ObjectId()
    doc: dict[str, Any] = {
        "_id": rid,
        "participantId": owner,
        "provider": "googleHealth",
        "supersededAt": None,
        "scope": FULL_SCOPE,
        "lastSyncAt": int(NOW) - 60,
        "accessToken": "google-access-token",
        "refreshToken": "google-refresh-token",
        **fields,
    }
    frame_db["fitbits"].insert_one(doc)
    return rid


def test_fetch_fitbit_reads_the_active_google_record_with_frames_projection(frame_db: Any) -> None:
    deps, db = _fitbit_deps(frame_db)
    _google(frame_db)

    data = _data(deps)
    got = data.fetch_fitbit()

    assert db.fitbits.calls == [
        (
            ({"participantId": OWNER, "provider": "googleHealth", "supersededAt": None},),
            {
                "projection": {"_id": 1, "scope": 1, "reconsentRequiredAt": 1, "migrationStatus": 1, "lastSyncAt": 1},
                "sort": [("_id", -1)],
            },
        )
    ]
    assert data.fitbit is got
    assert got == {
        "provider": "googleHealth",
        "devices": [],
        "lastSyncAt": int(NOW) - 60,
        "missingScopes": "",
        "googleHealthReason": None,
    }
    assert data.is_fitbit_connected is True
    assert data.fitbit_status.startswith("Data received ")


def test_fetch_fitbit_takes_the_newest_active_record(frame_db: Any) -> None:
    deps, _ = _fitbit_deps(frame_db)
    _google(frame_db, migrationStatus="pending")
    _google(frame_db)  # a later ObjectId
    _google(frame_db, supersededAt=5, reconsentRequiredAt=1)
    _google(frame_db, owner=OTHER, reconsentRequiredAt=1)

    got = _data(deps).fetch_fitbit()

    assert got["googleHealthReason"] is None


@pytest.mark.parametrize(
    ("fields", "reason", "last"),
    [
        ({"reconsentRequiredAt": 0, "migrationStatus": "pending"}, "Google Health re-consent needed", int(NOW) - 60),
        ({"migrationStatus": "pending", "lastSyncAt": None}, "Google Health migration pending", None),
        ({"lastSyncAt": int(NOW) - 48 * 3600}, None, int(NOW) - 48 * 3600),
        ({"lastSyncAt": int(NOW) - 48 * 3600 - 1}, "Google Health sync stale", int(NOW) - 48 * 3600 - 1),
        ({"lastSyncAt": "1796385000"}, "Google Health sync stale", None),
        ({"reconsentRequiredAt": None}, None, int(NOW) - 60),
    ],
)
def test_fetch_fitbit_reasons_follow_frames_buckets_in_order(
    frame_db: Any, fields: dict[str, Any], reason: Any, last: Any
) -> None:
    deps, _ = _fitbit_deps(frame_db)
    _google(frame_db, **fields)

    got = _data(deps).fetch_fitbit()

    assert got["googleHealthReason"] == reason
    assert got["lastSyncAt"] == last


def test_fetch_fitbit_names_the_missing_scopes_as_frame_joins_them(frame_db: Any) -> None:
    deps, _ = _fitbit_deps(frame_db)
    _google(frame_db, scope="https://www.googleapis.com/auth/googlehealth.sleep.readonly  openid")

    got = _data(deps).fetch_fitbit()

    assert got["missingScopes"] == (
        "googlehealth.activity_and_fitness.readonly, googlehealth.health_metrics_and_measurements.readonly"
    )


def test_fetch_fitbit_with_no_scope_misses_all_three(frame_db: Any) -> None:
    deps, _ = _fitbit_deps(frame_db)
    _google(frame_db, scope=None)

    got = _data(deps).fetch_fitbit()

    assert got["missingScopes"].count(", ") == 2


def test_fetch_fitbit_with_no_google_record_is_unset_and_never_reads_the_legacy_record(frame_db: Any) -> None:
    deps, db = _fitbit_deps(frame_db)
    frame_db["fitbits"].insert_one(
        {"participantId": OWNER, "accessToken": "legacy-token", "refreshToken": "legacy-refresh"}
    )

    data = _data(deps)
    got = data.fetch_fitbit()

    assert got is None
    assert data.fitbit is None
    assert data.is_fitbit_connected is False
    assert data.fitbit_status == "No Fitbit credentials"
    # One read, the Google filter: the legacy record is never queried.
    [(args, _)] = db.fitbits.calls
    assert tuple(args[0]) == GOOGLE_FILTER_KEYS
    assert args[0]["provider"] == "googleHealth"


def test_fetch_fitbit_after_a_failed_google_read_is_unavailable_with_one_line(
    frame_db: Any, caplog: pytest.LogCaptureFixture
) -> None:
    deps, _ = _fitbit_deps(frame_db, fail=True)

    with caplog.at_level(logging.DEBUG):
        got = _data(deps).fetch_fitbit()

    assert got == {
        "devices": [],
        "missingScopes": "",
        "googleHealthReason": "Fitbit status unavailable (read error)",
    }
    lines = [r.getMessage() for r in caplog.records if r.name == "openwellness_api.compat"]
    assert lines == [f"pages_reader_warning event=fitbitGoogleSnapshot error=RuntimeError record={OWNER}"]
    assert SECRET not in caplog.text


def test_model_mongo_imports_no_http_client() -> None:
    import ast
    import inspect

    from openwellness_api.compat.coachapp.pages import model_mongo

    tree = ast.parse(inspect.getsource(model_mongo))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imported.add(node.module.split(".")[0])
    assert not imported & {"httpx", "requests", "urllib", "urllib3", "aiohttp", "http"}


def test_google_snapshot_is_frames_pure_function() -> None:
    from openwellness_api.compat.coachapp.pages import model_mongo

    assert model_mongo.GOOGLE_STALE_SECONDS == 48 * 3600
    assert model_mongo.GOOGLE_SNAPSHOT_PROJECTION == {
        "_id": 1,
        "scope": 1,
        "reconsentRequiredAt": 1,
        "migrationStatus": 1,
        "lastSyncAt": 1,
    }
    assert model_mongo.google_snapshot({"scope": FULL_SCOPE, "lastSyncAt": 100.5}, 200) == {
        "provider": "googleHealth",
        "devices": [],
        "lastSyncAt": 100.5,
        "missingScopes": "",
        "googleHealthReason": None,
    }
    assert model_mongo.unavailable_snapshot() == {
        "devices": [],
        "missingScopes": "",
        "googleHealthReason": "Fitbit status unavailable (read error)",
    }


# fetchParticipantsPaged ---------------------------------------------------- #


def _paged_world(frame_db: Any, bucket: FakeBucket) -> dict[str, Any]:
    study = ObjectId()
    frame_db["studies"].insert_one({"_id": study, "name": "Paged"})
    coach_a = _admin(frame_db)
    coach_b = _admin(frame_db, name={"first": "Bo"})
    user = _user(frame_db)
    ids = {"study": study, "coach_a": coach_a, "coach_b": coach_b, "user": user}
    for key, number, active, coach, extra in (
        ("p1", "P-101", True, coach_a, {"userId": user}),
        ("p2", "P-102", False, coach_b, {}),
        ("p3", "Q-200", True, coach_a, {}),
    ):
        pid = ObjectId()
        frame_db["participants"].insert_one(
            {
                "_id": pid,
                "studyId": study,
                "couchId": "c" + key[1],
                "participantNumber": number,
                "isActive": active,
                "assignedCoachId": coach,
                **extra,
            }
        )
        ids[key] = pid
    frame_db["participants"].insert_one({"_id": ObjectId(), "studyId": ObjectId(), "couchId": "c9", "participantNumber": "P-109"})
    bucket.add(PG_VIEW, [str(study), 100], {"participantIds": ["c1", "c3"]}, id="pg-1")
    bucket.add(PG_VIEW, [WELLS_ID, 100], {"participantIds": ["c2"]}, id="pg-other")
    return ids


def _paged(deps: Any, study: ObjectId, **fields: Any) -> Any:
    fields.setdefault("page", 1)
    fields.setdefault("sort", "_id")
    fields.setdefault("order", 1)
    return _data(deps, studyId=str(study), **fields)


def test_fetch_participants_paged_joins_and_pages_as_frame_does(
    deps: Any, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, _ = couch
    ids = _paged_world(frame_db, bucket)

    data = _paged(deps, ids["study"])
    got = data.fetch_participants_paged()

    assert data.participants_page is got
    assert list(got) == ["items", "pages", "data"]
    assert got["items"] == {"limit": 20, "begin": 1, "end": 3, "total": 3}
    assert got["pages"] == {"total": 1, "current": 1, "prev": 0, "hasPrev": False, "next": 2, "hasNext": False}
    rows = got["data"]
    assert [r["_id"] for r in rows] == [ids["p1"], ids["p2"], ids["p3"]]
    assert rows[0]["study"] == [{"_id": ids["study"], "name": "Paged"}]
    assert [u["_id"] for u in rows[0]["user"]] == [ids["user"]]
    assert [c["_id"] for c in rows[0]["coach"]] == [ids["coach_a"]]
    assert rows[1]["user"] == []
    assert rows[0]["participantGroupId"] == "pg-1"
    assert rows[2]["participantGroupId"] == "pg-1"
    # pidToPgIds[p.couchId] is undefined for a participant in no group.
    assert "participantGroupId" not in rows[1] or rows[1]["participantGroupId"] is MISSING
    # fetchPidToPgid reads the study's groups.
    opts = {(d, v): o for d, v, o in bucket.calls}[PG_VIEW]
    assert opts["startkey"] == [str(ids["study"]), 0]
    assert opts["endkey"] == [str(ids["study"]), 99999999999999]


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"participant_number": "p-1"}, ["p1", "p2"]),
        ({"exclude_inactive": True}, ["p1", "p3"]),
        ({"exclude_inactive": False}, ["p1", "p2", "p3"]),
        ({"in_participant_group": True}, ["p1", "p3"]),
        ({"in_participant_group": False}, ["p2"]),
    ],
)
def test_fetch_participants_paged_filters_as_frames_to_match(
    deps: Any, frame_db: Any, couch: tuple[FakeBucket, FakeCluster], fields: dict[str, Any], expected: list[str]
) -> None:
    bucket, _ = couch
    ids = _paged_world(frame_db, bucket)

    got = _paged(deps, ids["study"], **fields).fetch_participants_paged()

    assert [r["_id"] for r in got["data"]] == [ids[k] for k in expected]
    assert got["items"]["total"] == len(expected)


def test_fetch_participants_paged_filters_by_assigned_coach(
    deps: Any, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, _ = couch
    ids = _paged_world(frame_db, bucket)

    got = _paged(deps, ids["study"], assigned_coach_id=str(ids["coach_a"])).fetch_participants_paged()

    assert [r["_id"] for r in got["data"]] == [ids["p1"], ids["p3"]]


def test_fetch_participants_paged_sorts_skips_and_limits(
    deps: Any, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, _ = couch
    ids = _paged_world(frame_db, bucket)

    got = _paged(deps, ids["study"], limit=2, page=2).fetch_participants_paged()
    assert [r["_id"] for r in got["data"]] == [ids["p3"]]
    assert got["items"] == {"limit": 2, "begin": 3, "end": 3, "total": 3}
    assert got["pages"] == {"total": 2, "current": 2, "prev": 1, "hasPrev": True, "next": 3, "hasNext": False}

    by_number = _paged(deps, ids["study"], sort="participantNumber", order=-1).fetch_participants_paged()
    assert [r["participantNumber"] for r in by_number["data"]] == ["Q-200", "P-102", "P-101"]


def test_fetch_participants_paged_with_no_match_is_an_empty_first_page(
    deps: Any, frame_db: Any, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    bucket, _ = couch
    _paged_world(frame_db, bucket)

    got = _paged(deps, ObjectId()).fetch_participants_paged()

    assert got == {
        "items": {"limit": 20, "begin": 0, "end": 0, "total": 0},
        "pages": {"total": 1, "current": 1, "prev": 0, "hasPrev": False, "next": 2, "hasNext": False},
        "data": [],
    }


def test_generate_items_and_pages_are_frames_util() -> None:
    from openwellness_api.compat.coachapp.pages import model_mongo

    assert model_mongo.generate_items(20, 40, 45, 5) == {"limit": 20, "begin": 41, "end": 45, "total": 45}
    assert model_mongo.generate_pages(45, 3, 20) == {
        "total": 3,
        "current": 3,
        "prev": 2,
        "hasPrev": True,
        "next": 4,
        "hasNext": False,
    }
    assert model_mongo.generate_pages(40, 1, 20)["total"] == 2


def test_pid_to_pgid_is_shared_with_ftmb(deps: Any, couch: tuple[FakeBucket, FakeCluster]) -> None:
    from openwellness_api.compat.coachapp.pages import ftmb

    bucket, _ = couch
    bucket.add(PG_VIEW, [WELLS_ID, 1], {"participantIds": ["a", "b"]}, id="pg-1")
    bucket.add(PG_VIEW, [WELLS_ID, 2], {"participantIds": ["b"]}, id="pg-2")

    assert ftmb.pid_to_pgid(deps, WELLS_ID) == {"a": "pg-1", "b": "pg-2"}


def test_no_query_or_mongo_reader_writes(
    deps: Any, frame_db: Any, frame_seed: FrameSeed, couch: tuple[FakeBucket, FakeCluster]
) -> None:
    import copy

    bucket, cluster = couch
    frame_seed.seed_study(name="Unrelated")
    ids = _paged_world(frame_db, bucket)
    pid = ids["p1"]
    owner = str(pid)
    _seed_sessions(cluster, owner)
    _typed_session(cluster, "t-1", owner, 0, MON_1202 + 1)
    _heart(cluster, "h-1", owner, "2019-12-03", 1)
    _sleep(cluster, "fs-1", owner, "2019-12-03", 1)
    _survey(cluster, "sr-1", owner, "2019-12-03", 1)
    _weight(cluster, "w-1", owner, 1575400000, 180.0)
    _fitbit_weight(cluster, "fw-1", owner, "2019-12-03", 1, 80)
    _google(frame_db, owner=owner)

    def snapshot() -> Any:
        mongo = {
            name: sorted(map(repr, frame_db[name].find()))
            for name in sorted(frame_db.list_collection_names())
        }
        views = {v: [(r.key, r.value, r.id) for r in rows] for v, rows in bucket.views.items()}
        return copy.deepcopy((mongo, views, cluster.docs))

    before = snapshot()
    data = _paged(deps, ids["study"])
    data.owner = owner
    for reader in (
        "fetch_participant",
        "fetch_user",
        "fetch_coach",
        "fetch_fitbit",
        "fetch_participants_paged",
        "fetch_sessions",
        "fetch_fitbit_heart_records",
        "fetch_fitbit_sleep",
        "fetch_survey_results",
        "fetch_weights",
    ):
        getattr(data, reader)()
    data.fetch_session_by_type(0)

    assert snapshot() == before
    assert all(statement.lstrip().upper().startswith("SELECT") for statement in _statements(cluster))
