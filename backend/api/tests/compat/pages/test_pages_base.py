"""frame's base pages, components and PageView/PageData helpers (11-12 Task 2).

Frame: ``api/server/models/pages/`` (frame ``api`` @ ``59dc146``).

The base PageData has no page ids (``pageData.js:46``) and fetches nothing
(402-404); the base PageView renders its empty ``content`` (``pageView.js``
17-28). So for a study with no controller every page id answers ``[]``.
The goldens in ``golden/`` come from frame's own classes run in Node (see
``golden/README.md``): one ``base_<pageId>.json`` per page id coachapp
requested in production (``11-LIVE-EVIDENCE.md`` E3), the base ``pages()``
links, the components and the Moment-free PageView helpers. The helpers
that call Moment, and the PageData getters, are checked against values
derived by hand from the JS, each citing its lines.
"""

from __future__ import annotations

import ast
import inspect
import json
import pkgutil
import re
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from tests.compat.conftest import FrameSeed

GOLDEN = Path(__file__).parent / "golden"
CHICAGO = ZoneInfo("America/Chicago")

# Page ids coachapp requested in production, 18 weeks (11-LIVE-EVIDENCE.md E3).
E3_PAGE_IDS = {
    "participants",
    "weekly",
    "dailySummary",
    "dailyActivity",
    "dailyNutrition",
    "dailySleep",
    "info",
    "dailyStress",
    "ecoach",
    "notifications",
    "dailySmoking",
    "dailyBuddy",
    "dailyMind",
    "dailyPamind",
}


def _golden(name: str) -> Any:
    return json.loads((GOLDEN / name).read_text())


def _base_goldens() -> list[Path]:
    return sorted(GOLDEN.glob("base_*.json"))


@pytest.fixture
def chicago(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "America/Chicago")


# --------------------------------------------------------------------------- #
# Base pages through the route
# --------------------------------------------------------------------------- #


def test_there_is_one_base_golden_per_e3_page_id() -> None:
    page_ids = {p.stem.removeprefix("base_") for p in _base_goldens()}
    assert page_ids == E3_PAGE_IDS


@pytest.mark.parametrize("golden", _base_goldens(), ids=lambda p: p.stem)
def test_each_base_page_id_answers_frames_golden(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str, golden: Path
) -> None:
    page_id = golden.stem.removeprefix("base_")

    resp = compat_client.get(
        f"/api/pages/{page_id}?studyId={pages_study}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 200
    assert resp.json() == json.loads(golden.read_text())
    assert resp.content == json.dumps(resp.json(), separators=(",", ":")).encode()


@pytest.mark.parametrize(
    "query",
    [
        "sort=participantNumber&order=-1&limit=5&page=2",
        "limit=0&page=1",
        "page=999",
        "excludeInactive=true&participantNumber=P1&assignedCoachId=x",
    ],
)
def test_paging_and_sorting_leave_the_base_participants_page_empty(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str, query: str
) -> None:
    resp = compat_client.get(
        f"/api/pages/participants?studyId={pages_study}&{query}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 200
    assert resp.json() == _golden("base_participants.json") == []


def test_an_unknown_page_id_is_the_base_empty_page_too(
    compat_client: TestClient, frame_seed: FrameSeed, pages_study: str
) -> None:
    resp = compat_client.get(
        f"/api/pages/noSuchPage?studyId={pages_study}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 200
    assert resp.content == b"[]"


def test_a_rendered_page_is_written_as_json_stringify_writes_it(
    compat_client: TestClient,
    frame_seed: FrameSeed,
    pages_study: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from openwellness_api.compat.coachapp.pages.components import Table, TableRow
    from openwellness_api.compat.coachapp.pages.controller import PageController
    from openwellness_api.compat.coachapp.pages.link import Link
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    oid = ObjectId("5f0000000000000000000abc")
    when = datetime(2026, 12, 1, 3, 4, 5, 678000, tzinfo=UTC)

    class _View(PageView):
        def generate_content(self, page_id: str) -> Any:
            row = TableRow([oid, when, 0, None], [Link("r")])
            return [Table("T", [row]).generate_displayed(), TableRow(["raw"])]

    monkeypatch.setattr(PageController, "page_view_cls", _View)

    resp = compat_client.get(
        f"/api/pages/info?studyId={pages_study}",
        headers={"Authorization": frame_seed.root_session()},
    )

    assert resp.status_code == 200
    assert resp.json() == [
        {
            "type": "Table",
            "title": "T",
            "content": [
                {
                    "type": "TableRow",
                    "content": [str(oid), "2026-12-01T03:04:05.678Z", 0, None],
                    "_links": [{"rel": "r", "action": "GET", "href": "/", "types": []}],
                }
            ],
        },
        # A component returned without generateDisplayed: all its own fields.
        {"type": "TableRow", "title": None, "content": ["raw"], "_links": None},
    ]


def test_base_pages_links_are_frames_golden() -> None:
    from openwellness_api.compat.coachapp.pages.controller import PageController

    assert PageController("5f0000000000000000000001").pages() == _golden("pages_links_base.json")


def test_pages_links_list_each_page_id_in_page_ids_order() -> None:
    from openwellness_api.compat.coachapp.pages.controller import PageController
    from openwellness_api.compat.coachapp.pages.page_data import PageData

    class _Data(PageData):
        def __init__(self, page_input: dict[str, Any] | None = None) -> None:
            super().__init__(page_input)
            self.page_ids = {"weekly": None, "info": None}

    class _Controller(PageController):
        namespace = "ev"
        page_data_cls = _Data

    links = _Controller("s").pages()["_links"]

    assert list(links) == ["self", "curies", "ev:weekly", "ev:info"]
    assert links["curies"] == [{"name": "ev", "href": "", "templated": True}]
    assert links["ev:info"] == {"href": "/api/studies/{studyId}/pages/info"}


# --------------------------------------------------------------------------- #
# Components and Link (golden/components.json, frame's own classes)
# --------------------------------------------------------------------------- #


def test_components_display_as_frames_golden() -> None:
    from openwellness_api.compat.coachapp.pages import components as c
    from openwellness_api.compat.coachapp.pages.link import Link

    link = Link("participant", "GET", "/api/pages/info?owner=abc", ["application/json"])
    built = {
        "table": c.Table(
            "Participants",
            [
                c.TableHeader(["Name", "Steps", "Zero", "Empty"]),
                c.TableRow(["P1", 0, "", None], [link]),
                c.TableRow([], None),
            ],
            [link],
        ).generate_displayed(),
        "tableNoTitle": c.Table("", None, None).generate_displayed(),
        "button": c.Button("Open", [link]).generate_displayed(),
        "chart": c.Chart(
            "Steps",
            [
                c.ChartData("Mon", [1, 2]),
                c.ChartGoalLine("Goal", [10000]),
                c.ChartOptions("axis", {"min": 0, "max": 10}),
                c.ChartSubtitle("Weekly"),
                0,
                None,
            ],
            c.Chart.types["bar"],
        ).generate_displayed(),
        "chartEmpty": c.Chart().generate_displayed(),
        "goalLineDefault": c.ChartGoalLine().generate_displayed(),
        "tabbedControl": c.TabbedControl("Week", [link]).generate_displayed(),
        "paging": c.Paging({"current": 1, "total": 3}, c.Paging.types["pages"]).generate_displayed(),
        "pagingItems": c.Paging([1, 2], c.Paging.types["items"]).generate_displayed(),
        "linkDefault": Link().generate_displayed(),
        "types": {
            "component": c.Component.types,
            "chart": c.Chart.types,
            "paging": c.Paging.types,
        },
    }

    assert c.js_plain(built) == _golden("components.json")


def test_js_truthiness_keeps_empty_arrays_and_objects() -> None:
    from openwellness_api.compat.coachapp.pages.components import Component, js_truthy

    assert [js_truthy(v) for v in (0, 0.0, float("nan"), "", None, False)] == [False] * 6
    assert [js_truthy(v) for v in ([], {}, "0", -1, True)] == [True] * 5

    comp = Component("X")
    comp.content = []
    comp.set("extra", {})
    assert comp.generate_displayed() == {"type": "X", "content": [], "extra": {}}


# --------------------------------------------------------------------------- #
# PageView helpers
# --------------------------------------------------------------------------- #


def _fitbit_case(name: str) -> Any:
    """The Node golden inputs (generate_goldens.js), as PageData attributes."""
    google = {"provider": "googleHealth", "devices": [], "googleHealthReason": None}
    cases: dict[str, dict[str, Any]] = {
        "noCredentials": {"is_fitbit_valid": "No Fitbit credentials", "fitbit": None},
        "googleValid": {
            "is_fitbit_valid": None,
            "fitbit": google,
            "google_data_received": "Dec 1st 3:04 PM",
        },
        "googleNeverReceived": {
            "is_fitbit_valid": None,
            "fitbit": google,
            "google_data_received": None,
        },
        "googleStale": {
            "is_fitbit_valid": "Google Health sync stale",
            "fitbit": {**google, "googleHealthReason": "Google Health sync stale"},
            "google_data_received": "Nov 2nd 9:00 AM",
        },
        "unavailable": {
            "is_fitbit_valid": "Fitbit status unavailable (read error)",
            "fitbit": {
                "devices": [],
                "missingScopes": "",
                "googleHealthReason": "Fitbit status unavailable (read error)",
            },
        },
        "legacyWithDevice": {
            "is_fitbit_valid": None,
            "fitbit": {
                "subscriptionId": "sub-1",
                "devices": [
                    {
                        "deviceVersion": "Inspire HR",
                        "type": "TRACKER",
                        "lastSyncTime": "2022-02-13T23:40:47.000",
                        "battery": "Empty",
                        "batteryLevel": 6,
                    }
                ],
            },
        },
        "legacyMissingScopes": {
            "is_fitbit_valid": "Missing Fitbit scopes: SLEEP=READ",
            "fitbit": {"devices": {"error": {"status": 401}}},
        },
    }
    return cast(Any, SimpleNamespace(**cases[name]))


@pytest.mark.parametrize("case", sorted(_golden("page_view_fitbit_info.json")))
def test_generate_fitbit_info_is_frames_golden(case: str) -> None:
    from openwellness_api.compat.coachapp.pages.components import js_plain
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    got = PageView(_fitbit_case(case)).generate_fitbit_info()

    assert js_plain(got) == _golden("page_view_fitbit_info.json")[case]


def test_generate_device_details_is_frames_golden() -> None:
    from openwellness_api.compat.coachapp.pages.components import js_plain
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    got = PageView(cast(Any, SimpleNamespace())).generate_device_details()

    assert js_plain(got) == _golden("page_view_device_details.json")


def test_generate_participant_info_by_hand() -> None:
    """pageView.js 128-170: ``Moment.unix(s.startDate).utc().format('L')``."""
    from openwellness_api.compat.coachapp.pages.components import js_plain
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    pid = ObjectId("5f0000000000000000000def")
    data = SimpleNamespace(
        participant={"_id": pid, "participantNumber": "P7", "googleId": "g1"},
        user={"location": "Chicago", "timeCreated": datetime(2026, 1, 2, 3, 4, 5, 678000)},
        coach={"name": {"first": "Ada", "last": "Lovelace"}},
        settings={"startDate": 1767225600},
    )

    got = js_plain(PageView(cast(Any, data)).generate_participant_info())

    assert got == {
        "type": "Table",
        "title": "Participant Info",
        "content": [
            {
                "type": "TableHeader",
                "content": [
                    "Participant Number",
                    "Participant Id",
                    "Location",
                    "Assigned Coach",
                    "Start Date",
                    "Time Created",
                    "Google Id",
                    "Device Id",
                    "Participant Timezone",
                ],
            },
            {
                "type": "TableRow",
                "content": [
                    "P7",
                    str(pid),
                    "Chicago",
                    "Ada Lovelace",
                    "01/01/2026",
                    "2026-01-02T03:04:05.678Z",
                    "g1",
                    None,
                    "None",
                ],
            },
        ],
    }


def test_generate_participant_info_keeps_a_set_timezone() -> None:
    from openwellness_api.compat.coachapp.pages.components import js_plain
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    data = SimpleNamespace(
        participant={"_id": "x", "tz": "America/Chicago"},
        user={},
        coach={"name": {"first": "A"}},
        settings={},
    )

    row = js_plain(PageView(cast(Any, data)).generate_participant_info())["content"][1]["content"]

    # c.name.first + " " + undefined; Moment.unix(undefined) is invalid.
    assert row[3] == "A undefined"
    assert row[4] == "Invalid date"
    assert row[8] == "America/Chicago"


def test_generate_daily_activity_details_table_by_hand(chicago: None) -> None:
    """pageView.js 34-63 with ``data.dateRange()`` (pageData.js 454-461)."""
    from openwellness_api.compat.coachapp.pages.components import js_plain
    from openwellness_api.compat.coachapp.pages.page_data import PageData
    from openwellness_api.compat.coachapp.pages.page_view import PageView

    data = PageData({})
    data.conditions = [{"week": 3}]
    data.start_date = datetime(2026, 12, 1, tzinfo=CHICAGO)
    data.end_date = datetime(2026, 12, 7, 23, 59, 59, tzinfo=CHICAGO)
    data.fitbit_records = [
        {"fitbitDate": "2026-12-01", "steps": 4000, "mvpaMinutes": 12},
        {"fitbitDate": "2026-12-02", "steps": 0},
    ]

    got = js_plain(PageView(data).generate_daily_activity_details_table())

    assert got == {
        "type": "Table",
        "title": "Week 3 Details (12/1/2026 - 12/7/2026)",
        "content": [
            {
                "type": "TableHeader",
                "content": ["Date", "Time", "Steps", "MVPA Mins", "MVPA Type"],
            },
            {"type": "TableRow", "content": ["2026-12-01", "12:00 AM", 4000, 12, "Fitbit"]},
            {"type": "TableRow", "content": ["2026-12-02", "12:00 AM", 0, None, "Fitbit"]},
        ],
    }

    data.fitbit_records = []
    data.conditions = []
    empty = js_plain(PageView(data).generate_daily_activity_details_table())
    assert empty["title"] == "Week no condition Details (12/1/2026 - 12/7/2026)"
    assert empty["content"][1]["content"] == ["No Activity Data", "", "", ""]


# --------------------------------------------------------------------------- #
# PageData getters and helpers (pageData.js 49-500), by hand
# --------------------------------------------------------------------------- #


def _data(**attrs: Any) -> Any:
    from openwellness_api.compat.coachapp.pages.page_data import PageData

    data = PageData({"studyId": "s1", "cbAdmin": "deps", "admin": {"name": "A"}})
    for key, value in attrs.items():
        setattr(data, key, value)
    return data


def test_page_data_constructor_and_inputs() -> None:
    data = _data()

    assert (data.study_id, data.cb_admin, data.admin) == ("s1", "deps", {"name": "A"})
    assert data.page_ids == {}
    assert data.fetch_for("anything") is None
    assert data.fetch_inputs() == {"studyId": "s1", "cbAdmin": "deps"}
    assert data.validate_input_for("anything") is None


def test_coach_last_first_name() -> None:
    assert _data(coach={"name": {"first": "Ada", "last": "Lovelace"}}).coach_last_first_name == (
        "Lovelace, Ada"
    )
    assert _data().coach_last_first_name == "Unknown"


@pytest.mark.parametrize(
    ("fitbit", "valid", "missing"),
    [
        (None, "No Fitbit credentials", "No Fitbit credentials"),
        (
            {"provider": "googleHealth", "missingScopes": "", "googleHealthReason": "Google Health sync stale"},
            "Google Health sync stale",
            None,
        ),
        (
            {"provider": "googleHealth", "missingScopes": "sleep.readonly", "googleHealthReason": None},
            "Missing Google Health scopes: sleep.readonly",
            "Missing Google Health scopes: sleep.readonly",
        ),
        ({"provider": "googleHealth", "missingScopes": "", "googleHealthReason": None}, None, None),
        ({"missingScopes": "SLEEP=READ"}, "Missing Fitbit scopes: SLEEP=READ", "Missing Fitbit scopes: SLEEP=READ"),
        ({"missingScopes": ""}, None, None),
        (
            {"devices": [], "missingScopes": "", "googleHealthReason": "Fitbit status unavailable (read error)"},
            "Fitbit status unavailable (read error)",
            None,
        ),
    ],
    ids=["none", "google-reason", "google-scopes", "google-ok", "legacy-scopes", "legacy-ok", "unavailable"],
)
def test_fitbit_validity(fitbit: Any, valid: Any, missing: Any) -> None:
    data = _data(fitbit=fitbit)

    assert data.is_fitbit_connected is (fitbit is not None)
    assert data.is_fitbit_missing_permissions == missing
    assert data.is_fitbit_valid == valid


@pytest.mark.parametrize(
    ("fitbit", "status"),
    [
        (
            {"provider": "googleHealth", "missingScopes": "", "googleHealthReason": None, "lastSyncAt": 1796159040},
            "Data received Dec 1st 3:04 PM (Google Health)",
        ),
        (
            {"provider": "googleHealth", "missingScopes": "", "googleHealthReason": None, "lastSyncAt": None},
            "Google Health",
        ),
        (None, "No Fitbit credentials"),
        ({"missingScopes": "", "devices": []}, "Invalid Sub. Id"),
        ({"missingScopes": "", "subscriptionId": "s", "devices": [{}, {}]}, "More than one device connected"),
        ({"missingScopes": "", "subscriptionId": "s", "devices": {"error": {"status": 401}}}, 401),
        (
            {
                "missingScopes": "",
                "subscriptionId": "s",
                "devices": [{"deviceVersion": "Inspire HR", "lastSyncTime": "2022-02-13T23:40:47.000"}],
            },
            "Inspire HR synced Feb 13th 11:40 PM",
        ),
        ({"missingScopes": "", "subscriptionId": "s", "devices": []}, ""),
    ],
    ids=["google-received", "google-never", "none", "no-sub", "two-devices", "devices-error", "device", "no-device"],
)
def test_fitbit_status(chicago: None, fitbit: Any, status: Any) -> None:
    assert _data(fitbit=fitbit).fitbit_status == status


def test_google_data_received_is_local_time(chicago: None) -> None:
    data = _data(fitbit={"lastSyncAt": 1796159040})
    assert data.google_data_received == "Dec 1st 3:04 PM"
    assert _data(fitbit={}).google_data_received is None


def test_combined_activity_sorts_by_date_and_adds_sort_date() -> None:
    data = _data(
        fitbit_records=[{"fitbitDate": "2026-12-02", "steps": 1}],
        activities=[{"date": 1796256000, "steps": 3}, {"date": 1796126400, "steps": 2}],
    )

    assert data.combined_activity == [
        {"date": 1796126400, "steps": 2, "sortDate": 1796126400000},
        {"fitbitDate": "2026-12-02", "steps": 1, "sortDate": 1796169600000},
        {"date": 1796256000, "steps": 3, "sortDate": 1796256000000},
    ]


def test_combined_sleep_groups_by_date_in_string_order() -> None:
    us = {"sleepDate": "2026-12-02", "a": 1}
    fs1 = {"dateOfSleep": "2026-12-01", "b": 1}
    fs2 = {"dateOfSleep": "2026-12-02", "b": 2}
    data = _data(user_sleep=[us], fitbit_sleep_sessions=[fs1, fs2])

    assert data.combined_sleep == [fs1, us, fs2]


def test_dates_by_day_cross_the_dst_change(chicago: None) -> None:
    data = _data(
        start_date=datetime(2026, 10, 31, tzinfo=CHICAGO),
        end_date=datetime(2026, 11, 2, 23, 59, 59, tzinfo=CHICAGO),
    )

    assert data.dates_by_day == ["2026-10-31", "2026-11-01", "2026-11-02"]
    assert data.date_range() == "10/31/2026 - 11/2/2026"
    assert data.date_range("YYYY-MM-DD") == "2026-10-31 - 2026-11-02"


def test_step_and_mvpa_sums_use_javascript_plus() -> None:
    data = _data(
        fitbit_records=[
            {"steps": 5, "fairlyActiveMinutes": 1, "veryActiveMinutes": 2},
            {"steps": 7, "fairlyActiveMinutes": 3, "veryActiveMinutes": 4},
        ],
        activities=[{"steps": 2, "met": 3, "mvpa": 10}, {"steps": 3, "met": 2.9, "mvpa": 5}, {"steps": 1, "mvpa": 7}],
    )

    assert data.fitbit_steps == 12
    assert data.manual_steps == 6
    assert data.total_steps == 18
    assert data.fitbit_mvpa_minutes == 10
    assert data.manual_mvpa_minutes == 10
    assert data.total_mvpa_minutes == 20

    # A string step count concatenates, as in frame.
    assert _data(fitbit_records=[{"steps": 5}, {"steps": "3"}]).fitbit_steps == "53"


def test_goal_getters() -> None:
    data = _data(goals=[{"calories": 1}, {"calories": 1800, "fat": 0, "activity": "150 min", "steps": 7000}])

    assert data.latest_goal == {"calories": 1800, "fat": 0, "activity": "150 min", "steps": 7000}
    assert (data.goal_calories, data.goal_fat, data.goal_protein, data.goal_weight) == (1800, 0, 0, 0)
    assert data.goal_minutes == 150
    assert data.goal_steps == 7000
    assert data.fetch_goal_for("steps") == 7000
    assert data.fetch_goal_for("calories") == 1800
    assert data.fetch_goal_for("sleep") is None
    assert _data().goal_minutes == -1
    assert _data(goals=[]).latest_goal is None


def test_latest_goal_of_an_object_follows_javascript_key_order() -> None:
    g1, g2 = {"steps": 1}, {"steps": 2}

    assert _data(goals={"b": g1, "a": g2}).latest_goal == g2
    # Integer-like keys come first, ascending: "20" is the last key.
    assert _data(goals={"20": g1, "10": g2}).latest_goal == g1
    assert _data(goals={}).latest_goal is None


def test_condition_weight_and_participant_getters() -> None:
    data = _data(
        conditions=[{"week": 2}, {"week": 3}],
        weights=[{"weight": 180}, {"weight": 175}],
        participant={"participantNumber": "P9", "startWeight": 190},
    )

    assert data.latest_condition == {"week": 3}
    assert data.week == 2
    assert data.latest_weight == {"weight": 175}
    assert data.earliest_weight == {"weight": 180}
    assert data.participant_num == "P9"
    assert data.start_weight == 190

    empty = _data(conditions=[], weights=[])
    assert empty.latest_condition is None
    assert empty.week == "no condition"
    assert empty.latest_weight == -1
    assert empty.earliest_weight is None
    assert empty.participant_num == ""
    assert empty.start_weight == -1
    assert _data(conditions=[{}]).week == "no condition"


@pytest.mark.parametrize(
    ("num", "out"),
    [(2, 2), (2.5, "2.50"), (1.005, "1.00"), (2.675, "2.67"), (-1.5, "-1.50"), (0.125, "0.13")],
)
def test_round_if_decimal_matches_to_fixed(num: float, out: Any) -> None:
    assert _data().round_if_decimal(num) == out


@pytest.mark.parametrize(
    ("military", "standard"),
    [("13:05", "01:05 PM"), ("00:30", "12:30 AM"), ("12:00", "12:00 PM"), ("7:5", "07:05 AM")],
)
def test_military_to_standard_time(military: str, standard: str) -> None:
    assert _data().military_to_standard_time(military) == standard


def test_format_date_and_time_are_local(chicago: None) -> None:
    data = _data()

    assert data.format_date("YYYY-MM-DD h:mm A", 1796159040) == "2026-12-01 3:04 PM"
    assert data.format_time("MMM Do", 1796159040000) == "Dec 1st"


# --------------------------------------------------------------------------- #
# Moment formats
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("day", "ordinal"),
    [(1, "1st"), (2, "2nd"), (3, "3rd"), (4, "4th"), (11, "11th"), (12, "12th"), (13, "13th"),
     (21, "21st"), (22, "22nd"), (23, "23rd"), (31, "31st")],
)
def test_moment_ordinal_day(day: int, ordinal: str) -> None:
    from openwellness_api.compat.coachapp.pages.moment import format_moment

    assert format_moment(datetime(2026, 12, day, 9, 5, tzinfo=UTC), "Do") == ordinal


@pytest.mark.parametrize(
    ("fmt", "out"),
    [
        ("MMM Do LT", "Dec 1st 3:04 PM"),
        ("L", "12/01/2026"),
        ("M/D/YYYY", "12/1/2026"),
        ("YYYY-MM-DD", "2026-12-01"),
        ("dddd, MMMM D, YYYY h:mm:ss a", "Tuesday, December 1, 2026 3:04:00 pm"),
        ("ddd YY HH:mm", "Tue 26 15:04"),
        ("[at] h A", "at 3 PM"),
    ],
)
def test_moment_format_tokens(fmt: str, out: str) -> None:
    from openwellness_api.compat.coachapp.pages.moment import format_moment

    assert format_moment(datetime(2026, 12, 1, 15, 4, tzinfo=CHICAGO), fmt) == out


# --------------------------------------------------------------------------- #
# D-11: N1QL only as module-level N1QL_* constants
# --------------------------------------------------------------------------- #

# A statement: SELECT ... FROM. A page title such as stellar's 'Select
# Participant' (stellarPageView.js 171) starts with the word but is no statement.
_SELECT = re.compile(r"\bSELECT\b.*\bFROM\b", re.IGNORECASE | re.DOTALL)


def _pages_modules() -> list[Any]:
    import importlib

    from openwellness_api.compat.coachapp import pages

    found = [pages]
    for info in pkgutil.walk_packages(pages.__path__, pages.__name__ + "."):
        found.append(importlib.import_module(info.name))
    return found


def test_every_pages_n1ql_statement_is_a_collected_constant() -> None:
    from openwellness_api.compat.shared import n1ql_explain

    collected = {
        (module, name) for module, name, _ in n1ql_explain.collect() if ".coachapp.pages" in module
    }
    declared: set[tuple[str, str]] = set()
    for module in _pages_modules():
        tree = ast.parse(inspect.getsource(module))
        constants: set[int] = set()
        for node in tree.body:
            target = node.targets[0] if isinstance(node, ast.Assign) else getattr(node, "target", None)
            value = getattr(node, "value", None)
            if isinstance(target, ast.Name) and target.id.startswith("N1QL_"):
                declared.add((module.__name__, target.id))
                if value is not None:
                    constants.update(id(n) for n in ast.walk(value))
        # A docstring may mention SELECT in prose; a string that starts with
        # SELECT is a statement and must be an N1QL_* constant's value.
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and _SELECT.match(node.value.lstrip())
                and id(node) not in constants
            ):
                raise AssertionError(f"{module.__name__}: N1QL outside an N1QL_* constant")

    assert collected == declared
