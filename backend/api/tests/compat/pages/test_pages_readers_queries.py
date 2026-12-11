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
        'SELECT {keyspace}.* FROM {keyspace} WHERE type="Session" AND owner=$owner'
        ' AND meta().id NOT LIKE "_sync:rev%" AND sessionType=$sessionType'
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
        ' AND meta().id NOT LIKE "_sync:rev%" ORDER BY fitbitDate, createdAt DESC'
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
        'SELECT {keyspace}.* FROM {keyspace} WHERE type="FitbitSleep" AND owner=$owner'
        ' AND meta().id NOT LIKE "_sync:rev%" AND fitbitDate >= $start AND fitbitDate <= $end'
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
