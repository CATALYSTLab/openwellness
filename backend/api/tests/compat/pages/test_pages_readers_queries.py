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
