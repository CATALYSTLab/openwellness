"""In-memory fakes + dependency overrides for the API tests.

The aim is to exercise the routers and the factories without hitting
Couchbase or Mongo. Each fake repo implements just enough of the public
methods that the API surface calls into.
"""

from __future__ import annotations

import os
from typing import Any
from uuid import uuid4

# Ensure config loads with safe defaults before the app imports.
os.environ.setdefault("COUCHBASE_URL", "couchbase://stub")
os.environ.setdefault("MONGO_URL", "mongodb://stub")
# Safe ≥32-char auth secrets so any accidental real-lifespan import (boot guard)
# passes; the test app fixture builds its own AuthContainer regardless.
os.environ.setdefault("API_AUTH_JWT_SECRET", "test-secret-" * 4)
os.environ.setdefault("API_AUTH_CODE_PEPPER", "test-pepper-" * 4)

import pytest
from dependency_injector import providers
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openwellness_core.application.repositories import (
    ConditionRepository,
    ConversationRepository,
    GoalRepository,
    MessageRepository,
    ParticipantRepository,
    StudyRepository,
    UserRepository,
    WeightRepository,
)
from openwellness_core.application.repositories.sync_user_repository import (
    SyncUserRepository,
)
from openwellness_core.domain.exceptions.domain_exception import (
    EntityNotFoundException,
)
from openwellness_core.domain.models.conversation import Conversation
from openwellness_core.domain.models.participant import Participant
from openwellness_core.domain.models.user import User


class InMemoryBaseRepo:
    """Dict-backed implementation of ``BaseCrudRepository``.

    ``create``/``save``/``archive`` take the same required keyword-only
    ``actor`` as the real contract, and they RECORD it in ``actor_log``
    rather than dropping it. A fake that accepted the parameter and threw
    it away would type-check and pass every existing test while making
    attribution permanently unassertable at the HTTP boundary — which is
    the one seam the per-layer proofs in 08-06/08-07 do not cover.
    """

    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.archived: dict[str, Any] = {}
        # (operation, entity_id, actor) for every write, in call order.
        self.actor_log: list[tuple[str, str, str]] = []

    @property
    def last_actor(self) -> str | None:
        """The actor named by the most recent write, or ``None``."""
        return self.actor_log[-1][2] if self.actor_log else None

    def create(self, entity: Any, *, actor: str) -> Any:
        if not getattr(entity, "id", None):
            entity.id = str(uuid4())
        self.store[entity.id] = entity
        self.actor_log.append(("create", entity.id, actor))
        return entity

    def get_by_id(self, entity_id: str) -> Any | None:
        return self.store.get(entity_id)

    def get_by_query(self, query: Any) -> list[Any]:
        return list(self.store.values())

    def list_all(self) -> list[Any]:
        return list(self.store.values())

    def execute_query(self, query: Any) -> Any:
        return self.store.values()

    def save(self, entity: Any, *, actor: str) -> Any:
        self.store[entity.id] = entity
        self.actor_log.append(("save", entity.id, actor))
        return entity

    def delete(self, entity_id: str) -> None:
        self.store.pop(entity_id, None)

    def archive(self, entity_id: str, *, actor: str) -> None:
        entity = self.store.get(entity_id)
        if entity is None:
            raise EntityNotFoundException(f"{entity_id} not found")
        self.archived[entity_id] = entity
        self.actor_log.append(("archive", entity_id, actor))

    def unarchive(self, entity_id: str) -> None:
        self.archived.pop(entity_id, None)


class InMemoryOwnerRepo(InMemoryBaseRepo):
    """Adds owner-aware queries on top of the base in-memory repo."""

    def get_for_owner(self, owner_id: str, arg: Any) -> Any | None:
        return next(
            (e for e in self.store.values() if getattr(e, "owner", None) == owner_id),
            None,
        )

    def get_for_owner_between(
        self, owner_id: str, start: Any, end: Any
    ) -> list[Any]:
        return [
            e
            for e in self.store.values()
            if getattr(e, "owner", None) == owner_id
        ]


class FakeUserRepo(InMemoryBaseRepo, UserRepository):
    def get_by_query(self, query: Any) -> list[Any]:
        """Honor an ``{"email": ...}`` filter (the auth service relies on it).

        The base in-memory ``get_by_query`` returns ALL users, which would make
        the login-eligibility lookup (``get_by_query({"email": norm})`` must
        return only the matching user) wrong. An empty/falsy query still returns
        everything, preserving the existing CRUD-test behavior.
        """
        if isinstance(query, dict) and "email" in query:
            wanted = query["email"]
            return [
                u
                for u in self.store.values()
                if getattr(u, "email", None) == wanted
            ]
        return list(self.store.values())


class FakeStudyRepo(InMemoryBaseRepo, StudyRepository):
    def get_by_name(self, name: str) -> Any | None:
        return next(
            (s for s in self.store.values() if getattr(s, "name", None) == name),
            None,
        )


class FakeWeightRepo(InMemoryOwnerRepo, WeightRepository):  # type: ignore[misc]
    pass


class FakeGoalRepo(InMemoryOwnerRepo, GoalRepository):  # type: ignore[misc]
    def get_all_for_owner(self, owner_id: str, arg: Any) -> list[Any]:
        return self.get_for_owner_between(owner_id, None, None)

    def get_all_for_owner_by_kind(
        self, owner_id: str, arg: Any, kind: Any | None = None
    ) -> list[Any]:
        items = self.get_for_owner_between(owner_id, None, None)
        if kind is None:
            return items
        return [e for e in items if int(getattr(e, "kind", -1)) == int(kind)]

    def get_all_for_owner_between(
        self, owner_id: str, start: Any, end: Any
    ) -> list[Any]:
        return self.get_for_owner_between(owner_id, start, end)

    def get_all_for_owner_by_kind_between(
        self, owner_id: str, start: Any, end: Any, kind: Any | None = None
    ) -> list[Any]:
        items = self.get_for_owner_between(owner_id, start, end)
        if kind is None:
            return items
        return [e for e in items if int(getattr(e, "kind", -1)) == int(kind)]

    def get_for_owner_by_kind(
        self, owner_id: str, arg: Any, kind: Any | None = None
    ) -> Any | None:
        items = self.get_all_for_owner_by_kind(owner_id, arg, kind)
        return items[0] if items else None

    def get_for_owner_by_kind_between(
        self, owner_id: str, start: Any, end: Any, kind: Any | None = None
    ) -> list[Any]:
        return self.get_all_for_owner_by_kind_between(owner_id, start, end, kind)


class FakeConditionRepo(InMemoryOwnerRepo, ConditionRepository):  # type: ignore[misc]
    pass


class FakeMessageRepo(InMemoryBaseRepo, MessageRepository):
    def get_for_owner_between(
        self,
        owner: str,
        start: Any,
        end: Any,
        subtype: int | None = None,
        condition: int | None = None,
    ) -> list[Any]:
        out = [
            e
            for e in self.store.values()
            if getattr(e, "owner", None) == owner
        ]
        if subtype is not None:
            out = [e for e in out if getattr(e, "subtype", None) == subtype]
        if condition is not None:
            out = [e for e in out if getattr(e, "condition", None) == condition]
        return out


class FakeConversationRepo(InMemoryBaseRepo, ConversationRepository):
    def get_for_filters(self, filters: list[Conversation.Filter]) -> list[Any]:
        out = list(self.store.values())
        for f in filters:
            if f.type is Conversation.Filter.Type.KIND:
                out = [c for c in out if c.kind == int(f.val)]
            # CHANNELS / WEEK aren't on the in-memory shape; ignored.
        return out


class FakeParticipantRepo(InMemoryBaseRepo, ParticipantRepository):
    def get_by_study_id(self, study_id: str) -> list[Any]:
        return [
            p
            for p in self.store.values()
            if str(getattr(p, "study_id", "")) == study_id
        ]

    def get_by_num_study_id(self, num: str, study_id: str) -> Any | None:
        return next(
            (
                p
                for p in self.store.values()
                if str(getattr(p, "study_id", "")) == study_id
                and getattr(p, "participant_number", "") == num
            ),
            None,
        )


@pytest.fixture
def fakes() -> dict[type, Any]:
    """Mapping from interface type to in-memory fake."""
    return {
        UserRepository: FakeUserRepo(),
        StudyRepository: FakeStudyRepo(),
        WeightRepository: FakeWeightRepo(),
        GoalRepository: FakeGoalRepo(),
        ConditionRepository: FakeConditionRepo(),
        MessageRepository: FakeMessageRepo(),
        ConversationRepository: FakeConversationRepo(),
        ParticipantRepository: FakeParticipantRepo(),
    }


# Interface → ``RepositoryContainer`` provider name. The test fakes are
# keyed by interface; routes resolve through the container, so we need a
# mapping from the test-side interface to the container's provider name.
_IFACE_TO_PROVIDER: dict[type, str] = {
    UserRepository: "user",
    StudyRepository: "study",
    WeightRepository: "weight",
    GoalRepository: "goal",
    ConditionRepository: "condition",
    MessageRepository: "message",
    ConversationRepository: "conversation",
    ParticipantRepository: "participant",
}

from openwellness_api.resources import RESOURCE_MODULES

_WIRED_MODULES = [mod.__name__ for mod in RESOURCE_MODULES]


class FakeEventSettings:
    """``ComponentSettingsReader`` fake keyed like frame's view query."""

    def __init__(self) -> None:
        self.rows: dict[tuple[Any, int], dict[str, Any]] = {}
        self.calls: list[tuple[Any, int]] = []

    def first(self, study_id: object, component_type: int) -> dict[str, Any] | None:
        self.calls.append((study_id, component_type))
        return self.rows.get((study_id, component_type))


class FakeEventStudies:
    """``StudyReader`` fake (frame's ``Study.findById``)."""

    def __init__(self) -> None:
        self.docs: dict[Any, dict[str, Any]] = {}
        self.calls: list[object] = []

    def find_by_id(self, study_id: object) -> dict[str, Any] | None:
        self.calls.append(study_id)
        return self.docs.get(study_id)


class RecordingEventPublisher:
    """``TaskPublisher`` fake that records ``(task_name, args)``."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[Any]]] = []

    def publish(self, task_name: str, args: list[Any]) -> None:
        self.calls.append((task_name, args))


@pytest.fixture
def event_fakes():
    """Read-only fakes plus a recording publisher for the event-handler routes.

    The ``app`` fixture installs them as ``app.state.event_handler_deps``; a
    test seeds ``event_fakes.settings.rows`` / ``event_fakes.studies.docs``
    and reads ``event_fakes.publisher.calls``.
    """
    from openwellness_api.event_handlers.ports import EventHandlerDeps

    return EventHandlerDeps(
        settings=FakeEventSettings(),
        studies=FakeEventStudies(),
        publisher=RecordingEventPublisher(),
    )


class _RecordingCollection:
    """A mongomock collection that records each write, in call order, into
    a log shared with the SG fake, and can be told to fail one operation."""

    def __init__(self, name: str, inner: Any, owner: "ParticipantFakes") -> None:
        self._name = name
        self._inner = inner
        self._owner = owner

    def __getattr__(self, attr: str) -> Any:
        return getattr(self._inner, attr)

    def _record(self, op: str, detail: Any) -> None:
        self._owner.calls.append((f"{self._name}.{op}", detail))
        failure = self._owner.fail_on.get((self._name, op))
        if failure is not None:
            raise failure

    def insert_one(self, document: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        self._record("insert_one", document.get("_id"))
        return self._inner.insert_one(document, *args, **kwargs)

    def update_one(self, filter: dict[str, Any], update: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        self._record("update_one", (filter, update))
        return self._inner.update_one(filter, update, *args, **kwargs)

    def delete_one(self, filter: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        self._record("delete_one", filter)
        return self._inner.delete_one(filter, *args, **kwargs)


class _RecordingDb:
    def __init__(self, inner: Any, owner: "ParticipantFakes") -> None:
        self._inner = inner
        self._owner = owner

    def __getitem__(self, name: str) -> _RecordingCollection:
        return _RecordingCollection(name, self._inner[name], self._owner)


class RecordingSyncUsers(SyncUserRepository[Any]):
    """``SyncUserRepository`` fake: records provision/delete into the shared
    call log and keeps the users it holds, like SG would."""

    def __init__(self, owner: "ParticipantFakes") -> None:
        self._owner = owner
        self.users: dict[str, dict[str, Any]] = {}
        self.fail_provision: Exception | None = None

    def provision(self, name: str, password: str, admin_channels: list[str]) -> bool:
        self._owner.calls.append(("sg.provision", (name, password, list(admin_channels))))
        if self.fail_provision is not None:
            raise self.fail_provision
        created = name not in self.users  # SG: 201 create, 200 update
        self.users[name] = {"password": password, "admin_channels": list(admin_channels)}
        return created

    def delete(self, name: str) -> None:
        self._owner.calls.append(("sg.delete", name))
        self.users.pop(name, None)

    def get_by_id(self, entity_id: str) -> Any:
        return self.users.get(entity_id)

    def save(self, user: Any) -> Any:
        return user


class ParticipantFakes:
    """Deps for ``POST /api/participants``: a mongomock db behind a recording
    wrapper, a recording SG fake, one shared call log, and seed helpers."""

    def __init__(self) -> None:
        import mongomock

        self.raw = mongomock.MongoClient()["frame"]
        self.calls: list[tuple[str, Any]] = []
        self.fail_on: dict[tuple[str, str], Exception] = {}
        self.db = _RecordingDb(self.raw, self)
        self.sync_users = RecordingSyncUsers(self)

    def seed_admin(self, groups: dict[str, str] | None) -> str:
        """An admin user whose ``admins`` document has ``groups``; returns the
        users ``_id`` hex (the JWT subject)."""
        from bson import ObjectId

        admin_id = ObjectId()
        user_id = ObjectId()
        self.raw["admins"].insert_one({"_id": admin_id, "groups": groups or {}})
        self.raw["users"].insert_one(
            {
                "_id": user_id,
                "username": f"admin{user_id}",
                "email": f"admin{user_id}@example.org",
                "roles": {"admin": {"id": str(admin_id), "name": "Admin"}},
            }
        )
        return str(user_id)

    def seed_root_admin(self) -> str:
        return self.seed_admin({"root": "Root"})

    def seed_study(self) -> str:
        from bson import ObjectId

        study_id = ObjectId()
        self.raw["studies"].insert_one({"_id": study_id, "name": "Study"})
        return str(study_id)

    def seed_user(self, username: str, email: str) -> None:
        self.raw["users"].insert_one({"username": username, "email": email})

    def seed_participant(self, pid: str) -> None:
        from bson import ObjectId

        self.raw["participants"].insert_one({"_id": ObjectId(pid)})

    def writes(self) -> list[str]:
        return [name for name, _ in self.calls]


@pytest.fixture
def participant_fakes() -> ParticipantFakes:
    """Recording fakes for ``POST /api/participants``; the ``app`` fixture
    installs them as ``app.state.frame_participant_deps``."""
    return ParticipantFakes()


@pytest.fixture
def fake_email_sender():
    """Function-scoped in-memory OTP email recorder.

    The same instance is attached to the ``app`` fixture's auth container, so a
    test can read ``fake_email_sender.sent`` / ``last_code(...)`` to recover a
    code that the send path delivered.
    """
    from openwellness_api.auth.email_sender import FakeEmailSender

    return FakeEmailSender()


@pytest.fixture
def app(fakes: dict[type, Any], fake_email_sender, event_fakes, participant_fakes):
    """App with fakes wired through an ``ApplicationContainer`` instance.

    We bypass the real lifespan (no Couchbase/Mongo connection), build a
    container, override each fake's provider with ``providers.Object(fake)``,
    and wire the resource modules so ``@inject`` markers see the overrides. An
    ``AuthContainer`` is also built and attached with real collaborators backed
    by fakeredis/mongomock + a real clock, so the auth router works end-to-end.
    The event-handler router is included as ``create_app()`` includes it, with
    ``event_fakes`` as its deps, and so is the frame participants router,
    with ``participant_fakes`` as its deps.
    """
    import fakeredis
    import mongomock

    from openwellness_api.auth.otp_store import RedisOtpStore
    from openwellness_api.auth.session_store import RefreshSessionStore
    from openwellness_api.auth.token_service import JwtTokenService
    from openwellness_api.config import AuthSettings
    from openwellness_api.container import ApplicationContainer
    from openwellness_api.deps.auth_container import AuthContainer, default_clock
    from openwellness_api.errors.handlers import register_exception_handlers
    from openwellness_api.event_handlers import build_event_handlers_router
    from openwellness_api.compat.coachapp.participants import (
        FrameParticipantDeps,
        build_frame_participants_router,
    )
    from openwellness_api.v1 import build_v1_router

    instance = FastAPI(title="OpenWellness API (test)")
    register_exception_handlers(instance)
    instance.include_router(build_v1_router())
    instance.include_router(build_event_handlers_router())
    instance.state.event_handler_deps = event_fakes
    instance.include_router(build_frame_participants_router())
    instance.state.frame_participant_deps = FrameParticipantDeps(
        db=participant_fakes.db,
        sync_users=lambda: participant_fakes.sync_users,
    )

    container = ApplicationContainer()
    for iface, fake in fakes.items():
        provider_name = _IFACE_TO_PROVIDER[iface]
        getattr(container.repositories, provider_name).override(
            providers.Object(fake)
        )
    container.wire(modules=_WIRED_MODULES)
    instance.state.container = container

    # --- Auth container with test fakes (function-scoped → isolated). --- #
    # One shared AuthSettings instance so token_service/otp_store agree on the
    # secrets/TTLs. The real clock keeps issued access tokens valid (PyJWT
    # validates ``exp`` against wall-clock time).
    auth_settings = AuthSettings()
    auth_container = AuthContainer()
    auth_container.auth_settings.override(providers.Object(auth_settings))
    auth_container.token_service.override(
        providers.Object(
            JwtTokenService(settings=auth_settings, clock=default_clock)
        )
    )
    auth_container.otp_store.override(
        providers.Object(
            RedisOtpStore(
                redis=fakeredis.FakeRedis(decode_responses=True),
                settings=auth_settings,
                clock=default_clock,
            )
        )
    )
    session_store = RefreshSessionStore(
        collection=mongomock.MongoClient()["testdb"]["auth_refresh_sessions"],
        clock=default_clock,
    )
    session_store.ensure_indexes()
    auth_container.session_store.override(providers.Object(session_store))
    auth_container.email_sender.override(providers.Object(fake_email_sender))
    instance.state.auth_container = auth_container

    yield instance

    container.unwire()


@pytest.fixture
def seed_accounts(fakes: dict[type, Any]) -> dict[str, Any]:
    """Opt-in seed of pre-provisioned auth accounts into the fake repos.

    NOT applied by default — only tests that request this fixture get the seeded
    accounts, so existing CRUD tests (which assert on user lists) are unaffected.

    Seeds:
      * a VERIFIED, login-ready user (alice) + matching participant, and
      * an UNVERIFIED registration target (bob) + matching participant.
    """
    user_repo = fakes[UserRepository]
    participant_repo = fakes[ParticipantRepository]

    login_user_id = str(uuid4())
    pid_a = str(uuid4())
    alice = User(
        id=login_user_id,
        email="alice@example.com",
        is_active=True,
        username="alice",
        verified_id="marker",
        roles={"participant": {"pid": pid_a}},
    )
    participant_a = Participant(
        id=pid_a,
        user_id=login_user_id,  # type: ignore[arg-type]  # fake repos key by str id; runtime user_id is a stringified ObjectId
        is_active=True,
        participant_number="A-1",
    )

    reg_user_id = str(uuid4())
    pid_b = str(uuid4())
    bob = User(
        id=reg_user_id,
        email="bob@example.com",
        is_active=True,
        username="bob",
        verified_id=None,
        roles={"participant": {"pid": pid_b}},
    )
    participant_b = Participant(
        id=pid_b,
        user_id=reg_user_id,  # type: ignore[arg-type]  # fake repos key by str id; runtime user_id is a stringified ObjectId
        is_active=False,
        participant_number="B-1",
    )

    user_repo.store[alice.id] = alice
    user_repo.store[bob.id] = bob
    participant_repo.store[participant_a.id] = participant_a
    participant_repo.store[participant_b.id] = participant_b

    return {
        "login_email": "alice@example.com",
        "login_user_id": login_user_id,
        "login_pid": pid_a,
        "reg_email": "bob@example.com",
        "reg_user_id": reg_user_id,
        "reg_pid": pid_b,
    }


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app)


@pytest.fixture
def auth_headers(app: FastAPI):
    """Return ``auth_headers(subject)`` -> an ``Authorization: Bearer`` mapping.

    The token is minted by the same ``JwtTokenService`` the app verifies with,
    so every write route's ``require_write_principal`` guard accepts it. Mint,
    never fabricate: a hand-built token would only prove the test agrees with
    itself.
    """

    def _headers(subject: str = "test-principal") -> dict[str, str]:
        token = app.state.auth_container.token_service().mint_access(
            user_id=subject
        )
        return {"Authorization": f"Bearer {token}"}

    return _headers
