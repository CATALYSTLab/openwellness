"""wells: frame's WELLS study page controller (D-26 overflow, 11-23).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/wells/``:

* ``wellsPageController.js`` (17 lines): namespace ``wells``, relHref
  ``/rels/wells/rel``, :class:`WellsPageData` and
  :class:`.wells_view.WellsPageView`;
* ``wellsPageData.js`` (1271 lines): the constructor (21-54), the getters and
  helpers (57-842), the page fetches and their rows (848-1131), the reads of
  its own (1160-1222), ``fetchInputs`` (1225-1233),
  ``_validateInputFor``/``fetchFor`` (1235-1267);
* ``wellsPageView.js`` (1235 lines), ported in :mod:`.wells_view`.

Page ids (``pageIDs``, 37-52, in frame's order): ``weekly``,
``dailySummary``, ``dailyActivity``, ``dailyNutrition``, ``dailySleep``,
``info``, ``participants``.

wells is not a copy of a ported study (``diff -w`` against every other
study's files changes 940 to 1,520 lines), so it is ported from its own
files. Only what a page id reaches is ported.

Reads. Every read is a base reader (:class:`..page_data.PageData`) except
three of wells' own, which add no N1QL statement and no view read:

* ``fetchAllWeeklyGoals`` (1160-1166) and ``fetchAllSleepGoals``
  (1203-1208) call ``Goal.fetchGoalByType`` (``couchbase/goal.js`` 56-77),
  which is :func:`.slot1_b.goals_by_type` (``N1QL_GOALS_BY_TYPE``, 11-14);
* ``fetchWeights`` (1214-1222) overrides the base reader with
  ``Participant.fetchAllWeight``, which is
  :func:`..model_queries.all_weights` (11-20).

Dates. ``startDate`` is ``Moment(input.startDate)`` and ``endDate`` is
``Moment(input.endDate).endOf('day')`` (35-36), aware datetimes on their own
wall clock (:mod:`..moment`).

frame starts each page's reads together (``Promise.all``) and the rows' reads
alongside the parent's; here they run in code order, so the step a failure
names is the first failing read in that order. Every read only reads.
"""

from __future__ import annotations

import math
from typing import Any, Final

from ....shared.joi import MISSING
from ...summary import js_add
from ..components import js_truthy
from ..controller import PageController
from ..couch import unix_or_nan
from ..moment import (
    add_days,
    end_of_day,
    end_of_isoweek,
    from_unix,
    from_value,
    js_to_number,
    start_of_isoweek,
    value_of,
)
from ..page_data import PageData, js_parse_int, js_prop
from . import (
    PageInputError,
    call_page_method,
    js_div,
    js_list,
    js_round,
    js_strict_eq,
    moment_input,
    page_method,
    sum_field,
)
from .slot1_b import goals_by_type
from .wells_view import WellsPageView

__all__ = ["WELLS_KEY", "WellsPageController", "WellsPageData"]

WELLS_KEY: Final = "wells"

# wellsPageData.js 65-77: appGroup -> condition label.
_APP_GROUPS: Final[tuple[tuple[int, str], ...]] = (
    (0, "Screening"),
    (1, "Lifestyle"),
    (2, "Lifestyle + Sleep Ex."),
    (3, "Failed/Ineligible"),
)

# wellsPageData.js 204: one week in milliseconds.
_ONE_WEEK_MS: Final = 1000 * 60 * 60 * 24 * 7


# --------------------------------------------------------------------------- #
# JavaScript helpers
# --------------------------------------------------------------------------- #


def _number(value: Any) -> int | float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    return js_to_number(value)


def _js_min(*values: Any) -> int | float:
    """``Math.min(...values)``: ``Infinity`` for none, ``NaN`` if any is ``NaN``."""
    numbers = [_number(value) for value in values]
    if any(isinstance(n, float) and math.isnan(n) for n in numbers):
        return math.nan
    return min(numbers, default=math.inf)


def _js_max(*values: Any) -> int | float:
    """``Math.max(...values)``: ``-Infinity`` for none, ``NaN`` if any is ``NaN``."""
    numbers = [_number(value) for value in values]
    if any(isinstance(n, float) and math.isnan(n) for n in numbers):
        return math.nan
    return max(numbers, default=-math.inf)


# --------------------------------------------------------------------------- #
# wellsPageData (wellsPageData.js)
# --------------------------------------------------------------------------- #


class WellsPageData(PageData):
    """``wellsPageData`` (``wellsPageData.js``)."""

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (21-54)."""
        super().__init__(page_input)
        page_input = page_input if page_input is not None else {}
        deps = page_input.get("cbAdmin", MISSING)
        self.data_by_id: dict[str, Any] = {}
        self.page = page_input.get("page", MISSING)
        self.sort = page_input.get("sort", MISSING)
        self.order = page_input.get("order", MISSING)
        self.limit = page_input.get("limit", MISSING)
        self.logged_in_coach_id = page_input.get("loggedInCoachId", MISSING)
        self.assigned_coach_id = page_input.get("assignedCoachId", MISSING)
        self.participant_number = page_input.get("participantNumber", MISSING)
        self.exclude_inactive = page_input.get("excludeInactive", MISSING)
        self.owner = page_input.get("owner", MISSING)
        self.start_date = moment_input(page_input.get("startDate", MISSING), deps)
        end = moment_input(page_input.get("endDate", MISSING), deps)
        self.end_date = None if end is None else end_of_day(end)
        self.weekly_page_id = "weekly"
        self.daily_summary_page_id = "dailySummary"
        self.daily_activity_page_id = "dailyActivity"
        self.daily_nutrition_page_id = "dailyNutrition"
        self.daily_sleep_page_id = "dailySleep"
        self.info_page_id = "info"
        self.participants_id = "participants"
        self.page_ids = {
            self.weekly_page_id: "_fetch_weekly",
            self.daily_summary_page_id: "_fetch_daily_summary",
            self.daily_activity_page_id: "_fetch_daily_activity",
            self.daily_nutrition_page_id: "_fetch_daily_nutrition",
            self.daily_sleep_page_id: "_fetch_daily_sleep",
            self.info_page_id: "_fetch_info",
            self.participants_id: "_fetch_participants",
        }

    # ----------------------------------------------------------------- getters

    def app_group(self) -> str:
        """``appGroup()`` (61-83): the latest condition's ``appGroup`` label.

        ``Missing App Group`` when the condition has no ``appGroup`` key,
        ``No Condition`` when there is none (``latestCondition`` is
        ``null``), ``?`` for any other value.
        """
        condition = self.latest_condition
        if js_truthy(condition):
            if not isinstance(condition, dict):
                raise TypeError("Cannot use 'in' operator to search for 'appGroup'")
            if "appGroup" in condition:
                group = condition["appGroup"]
                for value, label in _APP_GROUPS:
                    if js_strict_eq(group, value):
                        return label
                return "?"
            return "Missing App Group"
        if condition is None:
            return "No Condition"
        return "-"

    @property
    def calories(self) -> int | float:
        """``calories`` (89-95): ``parseInt`` of the foods' calorie sum."""
        return js_parse_int(sum_field(self.field("foods"), "calories"))

    def calculate_week_number(self) -> Any:
        """``calculateWeekNumber()`` (199-206).

        ``"error"`` while ``settings`` is ``undefined``; else whole weeks
        from ``Moment.unix(settings.startDate)`` to ``Moment(startDate)``
        (``Math.floor`` of the milliseconds over one week), plus 1. An
        invalid Moment on either side is ``NaN``.
        """
        settings = self.field("settings")
        if settings is MISSING:
            return "error"
        start = from_unix(js_prop(settings, "startDate"), utc=True)
        compare = from_value(self.field("start_date"))
        if start is None or compare is None:
            return math.nan
        return math.floor((value_of(compare) - value_of(start)) / _ONE_WEEK_MS) + 1

    # Sleep (284-325, 628-637): over the FitbitSleep sessions' main sleeps.

    def _sleep_sessions(self) -> list[Any]:
        """``this.fitbitSleepSessions``, an array (``length``, ``reduce``)."""
        return js_list(self.field("fitbit_sleep_sessions"))

    def _main_sleeps(self) -> list[Any]:
        """``events.filter(event => event.isMainSleep)``."""
        return [s for s in self._sleep_sessions() if js_truthy(js_prop(s, "isMainSleep"))]

    @staticmethod
    def _session_success(session: Any) -> int | float:
        """``Math.min(Math.round((timeInBed / 510) * 100), 100)``."""
        return _js_min(js_round(js_div(js_prop(session, "timeInBed"), 510) * 100), 100)

    @property
    def num_sessions(self) -> int | float:
        """``numSessions`` (628-637): the main sleeps (``parseInt`` of their count)."""
        return js_parse_int(len(self._main_sleeps()))

    def success_stat(self, type_: Any) -> Any:
        """``successStat(type)`` (284-325): ``No Sessions`` with none, else ``Avg``, ``Max`` or ``Min``.

        ``Avg`` is ``parseInt(parseInt(sum of each main sleep's success) /
        numSessions)``; ``Max`` starts from 0 and ``Min`` from ``Infinity``.
        """
        if len(self._sleep_sessions()) == 0:
            return "No Sessions"
        if js_strict_eq(type_, "Avg"):
            total: Any = 0
            for session in self._sleep_sessions():
                value: Any = 0
                if js_truthy(js_prop(session, "isMainSleep")):
                    value = self._session_success(session)
                total = js_add(total, value)
            return js_parse_int(js_div(js_parse_int(total), self.num_sessions))
        if js_strict_eq(type_, "Max"):
            high: Any = 0
            for session in self._main_sleeps():
                high = _js_max(high, self._session_success(session))
            return high
        if js_strict_eq(type_, "Min"):
            low: Any = math.inf
            for session in self._main_sleeps():
                low = _js_min(low, self._session_success(session))
            return low
        return "Err"

    # ---------------------------------------------------------------- methods

    def fetch_inputs(self) -> dict[str, Any]:
        """``fetchInputs`` (1225-1233)."""
        inputs = super().fetch_inputs()
        inputs.update({"owner": self.owner, "startDate": self.start_date, "endDate": self.end_date})
        return inputs

    def validate_input_for(self, page_id: str) -> None:
        """``_validateInputFor`` (1235-1257).

        ``participants`` needs a truthy ``cbAdmin``, ``studyId``, ``sort``,
        ``order`` and ``page``; every other page ``cbAdmin``, ``owner`` and
        the dates (always set Moments, an invalid one too, so never missing).
        """
        if page_id == self.participants_id:
            present = (
                ("cbAdmin", js_truthy(self.cb_admin)),
                ("studyId", js_truthy(self.study_id)),
                ("sort", js_truthy(self.field("sort"))),
                ("order", js_truthy(self.field("order"))),
                ("page", js_truthy(self.field("page"))),
            )
        else:
            present = (
                ("cbAdmin", js_truthy(self.cb_admin)),
                ("owner", js_truthy(self.owner)),
                ("startDate", self.field("start_date") is not MISSING),
                ("endDate", self.field("end_date") is not MISSING),
            )
        missing = [key for key, ok in present if not ok]
        if missing:
            raise PageInputError("Missing " + ", ".join(missing))

    def fetch_for(self, page_id: str) -> None:
        """``fetchFor`` (1259-1267)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            self.validate_input_for(page_id)
            call_page_method(self, name)

    # ------------------------------------------------------------------ reads

    def fetch_all_weekly_goals(self) -> Any:
        """``fetchAllWeeklyGoals`` (1160-1166): ``Goal.fetchGoalByType(owner, 0, end, 0)``.

        ``end`` is ``Moment(endDate).endOf('day').unix()``: every weekly goal
        (``kind`` 0) starting by the end of the window, ``createdAt``
        ascending. Sets ``goals``.
        """
        end_date = self._moment("end_date")
        end = unix_or_nan(None if end_date is None else end_of_day(end_date))
        self.goals = goals_by_type(self.cb_admin, self.field("owner"), 0, end, 0)
        return self.goals

    def fetch_weights(self) -> Any:
        """``fetchWeights`` (1214-1222): ``Participant.fetchAllWeight`` over unix bounds, ``[]`` when falsy.

        Overrides the base reader (``pageData.js`` 879-887, the latest weight
        per day): every weight of the window, ascending.
        """
        from .. import model_queries

        start = self._unix("start_date")
        end = self._unix("end_date")
        self.weights = model_queries.all_weights(self.cb_admin, self.field("owner"), start, end)
        if not js_truthy(self.weights):
            self.weights = []
        return self.weights

    # ---------------------------------------------------------- page fetches

    def _row(self, page_input: dict[str, Any]) -> WellsPageData:
        """``new wellsPageData(input)``: ``type(self)``, as frame builds rows of its own class."""
        return type(self)(page_input)

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (897-922): the parent's reads, then a row per iso week.

        The rows start at ``Moment.unix(settings.runInStartDate)
        .startOf('isoWeek')`` (906), not at ``startDate``, and run ``while
        (curDate < end)`` with ``end`` the end of ``endDate``'s iso week; an
        invalid start (no ``runInStartDate``) makes no row.
        """
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_fitbit()
        self.fetch_coach()
        self.fetch_user_settings()
        run_in = from_unix(js_prop(self.field("settings"), "runInStartDate"))
        current = None if run_in is None else start_of_isoweek(run_in)
        end_date = self._moment("end_date")
        end = None if end_date is None else end_of_isoweek(end_date)
        week_input = self.fetch_inputs()
        weekly: list[WellsPageData] = []
        while current is not None and end is not None and current < end:
            row = self._row({**week_input, "startDate": current, "endDate": end_of_isoweek(current)})
            weekly.append(row)
            row._fetch_week_row()
            current = add_days(current, 7)
        self.data_by_id["weekly"] = weekly

    def _fetch_week_row(self) -> None:
        """``_fetchWeekRow`` (928-945); ``fetchActivities`` is listed twice, and so read twice.

        ``fetchAllWeeklyGoals`` and ``fetchGoals`` both set ``goals``; no
        weekly cell reads it.
        """
        self.fetch_all_weekly_goals()
        self.fetch_conditions()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_activities()
        self.fetch_user_stress()
        self.fetch_user_sleep()
        self.fetch_fitbit_sleep_sessions()
        self.fetch_sessions()
        self.fetch_weights()
        self.fetch_goals()
        self.fetch_user_foods()


class WellsPageController(PageController):
    """``wellsPageController`` (``wellsPageController.js``)."""

    namespace = "wells"
    rel_href = "/rels/wells/rel"
    page_data_cls = WellsPageData
    page_view_cls = WellsPageView
