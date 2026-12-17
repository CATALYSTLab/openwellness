"""stellar: frame's STELLAR study page controller (D-26 slot 1, 11-14).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/stellar/``:

* ``stellarPageController.js`` (17 lines): namespace ``stellar``, relHref
  ``/rels/stellar/rel``, :class:`StellarPageData` and
  :class:`StellarPageView`;
* ``stellarPageData.js`` (613 lines): the constructor (18-51), the getters
  and helpers (53-276), the per-page fetches (278-507), the reads
  (509-565) and ``fetchInputs``/``_validateInputFor``/``fetchFor``
  (567-609);
* ``stellarPageView.js`` (782 lines): one generator per page id and the
  ``DailyControl`` tabs (Summary, Activity, Nutrition, Smoking).

Page ids (``pageIDs``, in frame's order): ``weekly``, ``dailySummary``,
``dailyActivity``, ``dailyNutrition``, ``dailySmoking``, ``info``,
``participants``.

Dates. ``startDate`` is ``Moment(input.startDate)`` and ``endDate`` is
``Moment(input.endDate).endOf('day')``, aware datetimes on their own wall
clock (:mod:`..moment`). Unlike evo, stellar never moves a read window to
the participant's zone: a truthy ``participant.tz`` only changes how the
views print a time (moment-timezone, :func:`..moment.in_zone`).

frame starts each page's reads together (``Promise.all``) and the rows' reads
alongside the parent's; here they run in code order, so the step a failure
names is the first failing read in that order. Every read only reads.

stellar's own reads, which smarter and wells call too (import them from
here, never redefine them):

* :data:`N1QL_GOALS_BY_TYPE`: ``Goal.fetchGoalByType(owner, start, end,
  kind)`` (``couchbase/goal.js`` 56-77); frame concatenates ``owner``,
  ``kind`` and the unix bounds. :func:`goals_by_type` resolves the raw rows
  (the body, ``id`` and ``_rev``), ``createdAt`` ascending.
* :data:`N1QL_CIGARETTES`: ``Cigarette.fetch(owner, start, end)``
  (``couchbase/stellar/cigarette.js`` 32-35) over ``SurveyResult.query``
  (``couchbase/surveyResult.js`` 114-142) with ``kind = 0``
  (``Kind.CIGARETTE``, ``stellar/surveyKind.js``); frame concatenates
  ``owner`` and the dates and reads through its own ``new
  CouchbaseAdmin()``, the same bucket as ``cbAdmin``.
  :func:`cigarettes_between` resolves the raw rows.

Not ported: ``fetchConversations`` (513-518) and ``fetchPosts`` (531-535).
No stellar page id calls either; ``fetchPosts`` reads an undeclared
``channel`` and calls a ``Post.fetch`` that ``post.js`` does not define.
``Conversation.fetch`` is ported by the slot plan whose page calls it.

A participants row (``_fetchParticipants``, 282-297) is built from ``{}``
plus the dates and owner, so frame's row has no ``cbAdmin``; none of the
row's reads uses it. Here the row carries the parent's ``cb_admin``, which
the ported readers take as their dependencies.

Rows are built as ``type(self)``, so a subclass's rows run its getters:
smarter (:mod:`.smarter`, 11-24) is frame's copy of stellar and subclasses
these classes.
"""

from __future__ import annotations

import math
from typing import Any, ClassVar, Final

from ....shared.deps import CompatDeps
from ....shared.joi import MISSING
from ....shared.sync_rev import without_rev_copies
from ...summary import js_add
from ..components import Paging, Table, TableHeader, TableRow, js_truthy
from ..controller import PageController
from ..couch import calculate_week_number, js_string_key, n1ql_rows, unix_or_nan
from ..link import Link
from ..moment import (
    add_days,
    end_of_day,
    end_of_isoweek,
    format_moment,
    from_unix,
    from_value,
    in_zone,
    start_of_day,
    start_of_isoweek,
    to_utc,
    value_of,
)
from ..page_data import PageData, js_keys, js_parse_int, js_prop, to_fixed
from ..page_view import PageView
from . import (
    PageInputError,
    call_page_method,
    daily_controls,
    js_div,
    js_list,
    js_number,
    js_round,
    js_strict_eq,
    js_sub,
    moment_input,
    page_method,
    participant_tz,
    sum_field,
)

__all__ = [
    "N1QL_CIGARETTES",
    "N1QL_GOALS_BY_TYPE",
    "STELLAR_KEY",
    "StellarPageController",
    "StellarPageData",
    "StellarPageView",
    "cigarettes_between",
    "goals_by_type",
]

STELLAR_KEY: Final = "stellar"

# goal.js Goal.fetchGoalByType (56-77), parameterized; its id filter is applied
# to the rows (compat/shared/sync_rev.py).
N1QL_GOALS_BY_TYPE: Final = (
    "SELECT {keyspace}.*, META().id, META().xattrs._sync.rev AS _rev FROM {keyspace}"
    ' WHERE type="Goal" AND owner=$owner AND kind=$kind'
    " AND startDate >= $start AND startDate <= $end ORDER BY createdAt ASC"
)
# surveyResult.js SurveyResult.query (114-142) with kind Kind.CIGARETTE (0), parameterized.
N1QL_CIGARETTES: Final = (
    "SELECT {keyspace}.*, META().id, META().xattrs._sync.rev AS _rev FROM {keyspace}"
    " USE KEYS (SELECT RAW META().id FROM {keyspace}"
    " WHERE type='SurveyResult' AND owner=$owner AND surveyDate BETWEEN $start AND $end"
    " AND kind = 0 ORDER BY surveyDate, createdAt)"
)

# stellarPageView.js 713-730: DailyControl.types, in orderedTypes order.
_SUMMARY: Final = "Summary"
_ACTIVITY: Final = "Activity"
_NUTRITION: Final = "Nutrition"
_SMOKING: Final = "Smoking"

# stellarPageData.js 157-172: condition(type) -> the latest condition's key.
_CONDITION_KEYS: Final[tuple[tuple[str, str], ...]] = (
    ("PA", "activity"),
    ("OB", "obesity"),
    ("SM", "smoking"),
)
# stellarPageData.js 227-239 and stellarPageView.js 595-631.
_INTENTIONS: Final[tuple[tuple[int, str], ...]] = ((0, "Preparing"), (1, "Reducing"), (2, "Quitting"))
_ONE_WEEK_MS: Final = 1000 * 60 * 60 * 24 * 7
_ONE_DAY_MS: Final = 1000 * 3600 * 24


def goals_by_type(deps: CompatDeps, owner: Any, start: Any, end: Any, kind: Any) -> list[Any]:
    """``Goal.fetchGoalByType(owner, start, end, kind)`` (``goal.js`` 56-77): raw rows."""
    params = {"owner": js_string_key(owner), "kind": kind, "start": start, "end": end}
    return without_rev_copies(n1ql_rows(deps, "N1QL_GOALS_BY_TYPE", N1QL_GOALS_BY_TYPE, params))


def cigarettes_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[Any]:
    """``Cigarette.fetch(owner, start, end)`` (``stellar/cigarette.js`` 32-35): raw rows."""
    params = {"owner": js_string_key(owner), "start": start, "end": end}
    return n1ql_rows(deps, "N1QL_CIGARETTES", N1QL_CIGARETTES, params)


def _js_in(key: str, value: Any) -> bool:
    """JavaScript's ``key in value``: ``TypeError`` unless ``value`` is an object."""
    if isinstance(value, dict):
        return key in value or key in getattr(value, "js_getters", {})
    if isinstance(value, list):
        return key == "length" or (key.isdigit() and int(key) < len(value))
    raise TypeError(f"Cannot use 'in' operator to search for '{key}'")


def _js_values(value: Any) -> list[Any]:
    """``Object.values(value)``: ``TypeError`` on null or undefined."""
    if value is None or value is MISSING:
        raise TypeError("Cannot convert undefined or null to object")
    if isinstance(value, list):
        return list(value)
    if isinstance(value, dict):
        return [value[key] for key in js_keys(value)]
    if isinstance(value, str):
        return list(value)
    return []


def _js_lt_zero(value: Any) -> bool:
    """JavaScript's ``value < 0`` for a number or a string."""
    return js_number(value) < 0


def _fixed(value: Any, digits: int) -> str:
    """``(value).toFixed(digits)`` on the number a JavaScript expression produced."""
    return to_fixed(float(value), digits)


class StellarPageData(PageData):
    """``stellarPageData`` (``stellarPageData.js``)."""

    participant_data: Any
    cigarettes: Any
    daily_goals: Any

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (18-51)."""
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
        self.daily_smoking_page_id = "dailySmoking"
        self.info_page_id = "info"
        self.participants_id = "participants"
        self.page_ids = {
            self.weekly_page_id: "_fetch_weekly",
            self.daily_summary_page_id: "_fetch_daily_summary",
            self.daily_activity_page_id: "_fetch_daily_activity",
            self.daily_nutrition_page_id: "_fetch_daily_nutrition",
            self.daily_smoking_page_id: "_fetch_daily_smoking",
            self.info_page_id: "_fetch_info",
            self.participants_id: "_fetch_participants",
        }

    # ----------------------------------------------------------------- getters

    @property
    def totalcalories(self) -> int | float:
        """``totalcalories`` (58-64): ``parseInt`` of the foods' calorie sum."""
        return js_parse_int(sum_field(self.field("foods"), "calories"))

    @property
    def totalfat(self) -> int | float:
        """``totalfat`` (70-76)."""
        return js_parse_int(sum_field(self.field("foods"), "fat"))

    @property
    def total_protein(self) -> int | float:
        """``totalProtein`` (82-91): only truthy ``protein`` values."""
        return js_parse_int(sum_field(self.field("foods"), "protein", truthy_only=True))

    @property
    def totalsatfat(self) -> int | float:
        """``totalsatfat`` (97-108): only truthy ``satFat`` values."""
        return js_parse_int(sum_field(self.field("foods"), "satFat", truthy_only=True))

    @property
    def avg_activity(self) -> str:
        """``avgActivity`` (114-120): MVPA minutes per week since the intervention start.

        The divisor is ``UserSettings.calculateWeekNumber(start, end) - 1``.
        """
        int_start = js_prop(self.field("settings"), "startDate")
        data_end = self._unix("end_date")
        divisor = js_sub(calculate_week_number(int_start, data_end), 1)
        total = self.total_mvpa_minutes
        text = js_add(_fixed(js_div(total, divisor), 2), " mins/week -  ( ")
        return js_add(js_add(js_add(js_add(text, total), " mins over "), divisor), " weeks )")

    @property
    def avg_cigs(self) -> str:
        """``avgCigs`` (125-131): cigarettes per day since the intervention start.

        frame divides a difference of unix seconds by a day in milliseconds,
        then multiplies by 1000: the day count, rounded, less one.
        """
        int_start = js_prop(self.field("settings"), "startDate")
        data_end = self._unix("end_date")
        difference = js_sub(data_end, int_start)
        divisor = js_sub(js_round(js_div(difference, _ONE_DAY_MS) * 1000), 1)
        count = js_prop(self.field("cigarettes"), "length")
        text = js_add(_fixed(js_div(count, divisor), 2), " cigs/day -  ( ")
        return js_add(js_add(js_add(js_add(text, count), " cigs over "), divisor), " days )")

    @property
    def weight(self) -> Any:
        """``weight`` (137-143): the last weight's ``weight``, else 0."""
        weights = js_list(self.field("weights"))
        last = weights[-1] if weights else MISSING
        if js_truthy(last):
            return js_prop(last, "weight")
        return 0.0

    @property
    def weight_delta(self) -> str:
        """``weightDelta`` (149-151): ``(latestWeight.weight - startWeight).toFixed(4)``.

        With no weight ``latestWeight`` is -1, whose ``weight`` is
        ``undefined``: ``'NaN'``.
        """
        return _fixed(js_sub(js_prop(self.latest_weight, "weight"), self.start_weight), 4)

    def condition(self, type_: Any) -> Any:
        """``condition(type)`` (157-172): the latest condition's activity, obesity or smoking.

        ``'No Condition'`` when the latest condition is ``null``; ``'-'``
        when it lacks the key. ``key in c`` throws on a truthy non-object.
        """
        latest = self.latest_condition
        if js_truthy(latest):
            for wanted, key in _CONDITION_KEYS:
                if js_strict_eq(type_, wanted):
                    if _js_in(key, latest):
                        return js_prop(latest, key)
                    break
        elif latest is None:
            return "No Condition"
        return "-"

    def calculate_week_number(self) -> Any:
        """``calculateWeekNumber()`` (181-188): ``floor((startDate - settings.startDate) / week) + 1``.

        ``'error'`` when ``settings`` is ``undefined``; ``NaN`` with an
        invalid Moment on either side.
        """
        settings = self.field("settings")
        if settings is MISSING:
            return "error"
        start = from_unix(js_prop(settings, "startDate"), utc=True)
        compare = from_value(self.field("start_date"))
        if start is None or compare is None:
            return math.nan
        return math.floor((value_of(compare) - value_of(start)) / _ONE_WEEK_MS) + 1

    @property
    def formatted_start_date(self) -> str:
        """``formattedStartDate`` (194-196)."""
        return format_moment(self.field("start_date"), "M/D/YYYY")

    @property
    def fitbit_status(self) -> Any:
        """``fitbitStatus`` (198-221): the base status for a Google snapshot.

        Otherwise the reason when the record is not valid, else ``''``:
        frame walks ``fitbit.devices`` only when its ``length`` is below 0.
        """
        fitbit = self.field("fitbit")
        if js_truthy(fitbit) and js_prop(fitbit, "provider") == "googleHealth":
            return super().fitbit_status
        valid = self.is_fitbit_valid
        validity = True if valid is None else valid
        if validity is not True:
            return validity
        length = js_prop(js_prop(fitbit, "devices"), "length")
        if isinstance(length, (int, float)) and not isinstance(length, bool) and length < 0:
            raise TypeError("fitbit.devices.forEach is not a function")
        return ""

    def smoking_intention(self, type_: Any) -> str:
        """``smokingIntention(type)`` (227-239)."""
        for value, label in _INTENTIONS:
            if js_strict_eq(type_, value):
                return label
        return "-"

    @property
    def days_logged(self) -> int:
        """``daysLogged`` (247-249)."""
        return len(self.combined_activity)

    def fetch_goal_for(self, metric: Any) -> Any:
        """``fetchGoalFor(metric)`` (258-269): ``'-'`` for every metric."""
        self.latest_goal
        return "-"

    @property
    def percent_goal_complete(self) -> str:
        """``percentGoalComplete`` (271-276)."""
        goal = self.goal_minutes
        actual = self.total_mvpa_minutes
        if js_strict_eq(goal, -1) or _js_lt_zero(actual):
            return "-"
        return _fixed(js_div(actual, goal) * 100, 0) + " %"

    # ------------------------------------------------------------------- reads

    def fetch_cigarettes(self) -> Any:
        """``fetchCigarettes`` (520-526, the later of frame's two definitions): local dates."""
        start = self._ymd("start_date")
        end = self._ymd("end_date")
        self.cigarettes = cigarettes_between(self.cb_admin, self.field("owner"), start, end)
        return self.cigarettes

    def _utc_day_bounds(self) -> tuple[Any, Any]:
        """``startDate.clone().utc().startOf('day').unix()`` and the end's ``endOf('day')``."""
        start = self._moment("start_date")
        end = self._moment("end_date")
        return (
            unix_or_nan(None if start is None else start_of_day(to_utc(start))),
            unix_or_nan(None if end is None else end_of_day(to_utc(end))),
        )

    def fetch_weekly_goals(self) -> Any:
        """``fetchWeeklyGoals`` (545-551): kind 0 over the UTC days."""
        start, end = self._utc_day_bounds()
        self.goals = goals_by_type(self.cb_admin, self.field("owner"), start, end, 0)
        return self.goals

    def fetch_daily_goals(self) -> Any:
        """``fetchDailyGoals`` (559-565): kind 1 over the UTC days."""
        start, end = self._utc_day_bounds()
        self.daily_goals = goals_by_type(self.cb_admin, self.field("owner"), start, end, 1)
        return self.daily_goals

    def fetch_inputs(self) -> dict[str, Any]:
        """``fetchInputs`` (567-575)."""
        inputs = super().fetch_inputs()
        inputs.update({"owner": self.owner, "startDate": self.start_date, "endDate": self.end_date})
        return inputs

    def validate_input_for(self, page_id: str) -> None:
        """``_validateInputFor`` (577-599).

        ``participants`` needs ``cbAdmin``, ``studyId``, ``sort``, ``order``
        and ``page``; every other page ``cbAdmin``, ``owner``, ``startDate``
        and ``endDate``. A Moment is an object, so the dates are never
        missing (an invalid Moment too).
        """
        if page_id == self.participants_id:
            values = (
                ("cbAdmin", self.cb_admin),
                ("studyId", self.study_id),
                ("sort", self.sort),
                ("order", self.order),
                ("page", self.page),
            )
        else:
            values = (("cbAdmin", self.cb_admin), ("owner", self.owner))
        missing = [key for key, value in values if not js_truthy(value)]
        if missing:
            raise PageInputError("Missing " + ", ".join(missing))

    def fetch_for(self, page_id: str) -> None:
        """``fetchFor`` (601-609)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            self.validate_input_for(page_id)
            call_page_method(self, name)

    # ---------------------------------------------------------- page fetches

    def _fetch_participants(self) -> None:
        """``_fetchParticipants`` (282-297): a row per participant of the page, over this iso week.

        Each row is ``Moment().startOf('isoWeek')`` to ``Moment().endOf('isoWeek')``
        (now from the route's clock) with the participant as fetched by
        ``fetchParticipantsPaged``.
        """
        self.fetch_participants_paged()
        self.participant_data = []
        now = moment_input(MISSING, self.cb_admin)
        assert now is not None
        row_input: dict[str, Any] = {
            "cbAdmin": self.cb_admin,
            "startDate": start_of_isoweek(now),
            "endDate": end_of_isoweek(now),
        }
        for participant in js_list(js_prop(self.participants_page, "data")):
            row = type(self)({**row_input, "owner": js_prop(participant, "couchId")})
            row.participant = participant
            self.participant_data.append(row)
        for row in self.participant_data:
            row._fetch_participant_row()

    def _fetch_participant_row(self) -> None:
        """``_fetchParticipantRow`` (299-308)."""
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_coach()
        self.fetch_fitbit()

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (315-341): one row per iso week of the window."""
        start_date = self._moment("start_date")
        end_date = self._moment("end_date")
        start = None if start_date is None else start_of_isoweek(start_date)
        end = None if end_date is None else end_of_isoweek(end_date)
        week_input = self.fetch_inputs()
        weekly: list[StellarPageData] = []
        self.fetch_user_settings()
        current = start
        while current is not None and end is not None and current < end:
            week_input = {**week_input, "startDate": current, "endDate": end_of_isoweek(current)}
            row = type(self)(week_input)
            row.settings = self.field("settings")
            weekly.append(row)
            row._fetch_week_row()
            current = add_days(current, 7)
        self.data_by_id["weekly"] = weekly
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_cigarettes()

    def _fetch_week_row(self) -> None:
        """``_fetchWeekRow`` (358-374)."""
        self.fetch_weekly_goals()
        self.fetch_conditions()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_user_stress()
        self.fetch_user_sleep()
        self.fetch_fitbit_sleep_sessions()
        self.fetch_sessions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_weights()

    def _day_inputs(self) -> list[dict[str, Any]]:
        """``Moment(day).startOf('day')`` to ``endOf('day')`` for each day of ``datesByDay``."""
        base = self.fetch_inputs()
        inputs: list[dict[str, Any]] = []
        for day in self.dates_by_day:
            moment = from_value(day)
            inputs.append(
                {
                    **base,
                    "startDate": None if moment is None else start_of_day(moment),
                    "endDate": None if moment is None else end_of_day(moment),
                }
            )
        return inputs

    def _fetch_daily_summary(self) -> None:
        """``_fetchDailySummary`` (381-401): a row per day."""
        summary: list[StellarPageData] = []
        for day_input in self._day_inputs():
            row = type(self)(day_input)
            summary.append(row)
            row._fetch_daily_summary_row()
        self.data_by_id["dailySummary"] = summary
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_weekly_goals()

    def _fetch_daily_summary_row(self) -> None:
        """``_fetchDailySummaryRow`` (409-421)."""
        self.fetch_weights()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_user_stress()
        self.fetch_user_sleep()
        self.fetch_fitbit_sleep_sessions()
        self.fetch_sessions()
        self.fetch_user_foods()

    def _fetch_daily_activity(self) -> None:
        """``_fetchDailyActivity`` (428-451): the window's activity and a chart row per day.

        The chart rows are fetched but the stellar view never renders them.
        """
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_weekly_goals()
        self.fetch_fitbit_records()
        self.fetch_activities()
        chart: list[StellarPageData] = []
        for day_input in self._day_inputs():
            datum = type(self)(day_input)
            chart.append(datum)
            datum._fetch_daily_activity_charts_data()
        self.data_by_id["dailyActivityChart"] = chart

    def _fetch_daily_activity_charts_data(self) -> None:
        """``_fetchDailyActivityChartsData`` (453-458)."""
        self.fetch_fitbit_records()
        self.fetch_activities()

    def _fetch_daily_nutrition(self) -> None:
        """``_fetchDailyNutrition`` (465-486): the window's foods and weights, and a chart row per day.

        ``fetchCoach`` runs first and reads the participant itself. The chart
        rows are fetched but the stellar view never renders them.
        """
        self.fetch_user_settings()
        self.fetch_coach()
        self.fetch_conditions()
        self.fetch_weekly_goals()
        self.fetch_user_foods()
        self.fetch_participant()
        self.fetch_weights()
        chart: list[StellarPageData] = []
        for day_input in self._day_inputs():
            datum = type(self)(day_input)
            chart.append(datum)
            datum._fetch_daily_nutrition_charts_daily_data()
        self.data_by_id["dailyNutritionChart"] = chart

    def _fetch_daily_nutrition_charts_daily_data(self) -> None:
        """``_fetchDailyNutritionChartsDailyData`` (488-493)."""
        self.fetch_user_foods()
        self.fetch_weights()

    def _fetch_daily_smoking(self) -> None:
        """``_fetchDailySmoking`` (497-507)."""
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_daily_goals()
        self.fetch_cigarettes()

    def _fetch_info(self) -> None:
        """``_fetchInfo`` (343-352)."""
        self.fetch_participant()
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_user()
        self.fetch_coach()
        self.fetch_fitbit()


class StellarPageView(PageView):
    """``stellarPageView`` (``stellarPageView.js``)."""

    data: StellarPageData

    page_ids: ClassVar[dict[str, str]] = {
        "weekly": "_generate_weekly",
        "dailySummary": "_generate_daily_summary",
        "dailyActivity": "_generate_daily_activity",
        "dailyNutrition": "_generate_daily_nutrition",
        "dailySmoking": "_generate_daily_smoking",
        "info": "_generate_participant_info",
        "participants": "_generate_participant_list",
    }

    def generate_content(self, page_id: str) -> Any:
        """``generateContent`` (692-698)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            call_page_method(self, name)
        return self.content

    # ------------------------------------------------------------------ pages

    def _generate_weekly(self) -> list[Any]:
        """``_generateWeekly`` (29-36)."""
        self.content = [
            self.generate_participant_information_table(),
            self.generate_weekly_information_table(),
            self.generate_avgs_table(),
        ]
        return self.content

    def _generate_daily_summary(self) -> list[Any]:
        """``_generateDailySummary`` (38-48)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_SUMMARY))
        content.append(self.generate_daily_summary_table())
        self.content = content
        return self.content

    def _generate_daily_activity(self) -> list[Any]:
        """``_generateDailyActivity`` (50-61)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_ACTIVITY))
        content.append(self.generate_daily_activity_details_table())
        content.append(self.generate_daily_activity_sessions_table())
        self.content = content
        return self.content

    def _generate_daily_nutrition(self) -> list[Any]:
        """``_generateDailyNutrition`` (63-75)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_NUTRITION))
        content.append(self.generate_daily_nutrition_details_table())
        content.append(self.generate_daily_nutrition_meals_table())
        content.append(self.generate_daily_weight_details_table())
        content.append(self.generate_daily_weight_logs_table())
        self.content = content
        return self.content

    def _generate_daily_smoking(self) -> list[Any]:
        """``_generateDailySmoking`` (77-88)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_SMOKING))
        content.append(self._generate_smoking_intentions_table())
        content.append(self._generate_daily_smoking_table())
        self.content = content
        return self.content

    def _generate_participant_info(self) -> list[Any]:
        """``_generateParticipantInfo`` (90-99): the base participant and Fitbit tables around the conditions."""
        self.content = [
            self.generate_participant_info(),
            self.generate_condition_info(),
            self.generate_fitbit_info(),
        ]
        return self.content

    def _generate_participant_list(self) -> list[Any]:
        """``_generateParticipantList`` (101-109)."""
        self.content = [
            self.generate_participants(),
            self.generate_paging_pages(),
            self.generate_paging_items(),
        ]
        return self.content

    # ---------------------------------------------------------------- helpers

    def generate_condition_info(self) -> dict[str, Any]:
        """``generateConditionInfo`` (114-135)."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["Activity", "Obesity", "Smoking"]),
            TableRow([data.condition("PA"), data.condition("OB"), data.condition("SM")]),
        ]
        return Table("Participant Conditions", rows).generate_displayed()

    def generate_participants(self) -> dict[str, Any]:
        """``generateParticipants`` (144-174): one row per participant, linking its goals."""
        rows: list[Any] = [TableHeader(["ID#", "Coach", "Week", "MVPA Mins", "Steps", "Fitbit Status"])]
        for row in self.data.field("participant_data"):
            couch_id = js_prop(row.field("participant"), "couchId")
            href = js_add(js_add("/dashboard/participant/", couch_id), "/goals/list")
            link = Link("participant", "GET", href)
            rows.append(
                TableRow(
                    [
                        row.participant_num,
                        row.coach_last_first_name,
                        row.calculate_week_number(),
                        row.total_mvpa_minutes,
                        row.fitbit_steps,
                        row.fitbit_status,
                    ],
                    [link],
                )
            )
        return Table("Select Participant", rows).generate_displayed()

    def _paging(self, name: str, paging_type: str) -> dict[str, Any]:
        """``new Paging(this._data.<name>, type)``: stellar never sets ``pages``/``items``, so ``null``."""
        content = self.data.field(name)
        return Paging(None if content is MISSING else content, paging_type).generate_displayed()

    def generate_paging_pages(self) -> dict[str, Any]:
        """``generatePagingPages`` (176-179)."""
        return self._paging("pages", Paging.types["pages"])

    def generate_paging_items(self) -> dict[str, Any]:
        """``generatePagingItems`` (181-184)."""
        return self._paging("items", Paging.types["items"])

    def generate_participant_information_table(
        self, has_add_butt: bool = True, has_start_butt: bool = True
    ) -> dict[str, Any]:
        """``generateParticipantInformationTable`` (191-208); frame ignores both flags."""
        data = self.data
        participant = data.field("participant")
        rows: list[Any] = [
            TableHeader(["Participant #", "Coach", "PA", "Obesity", "Smoking", "Fitbit Status", "Timezone"])
        ]
        tz = js_prop(participant, "tz")
        timezone = tz if js_truthy(tz) else "None"
        rows.append(
            TableRow(
                [
                    js_prop(participant, "participantNumber"),
                    data.coach_last_first_name,
                    data.condition("PA"),
                    data.condition("OB"),
                    data.condition("SM"),
                    data.fitbit_status,
                    timezone,
                ]
            )
        )
        return Table("Participant Information", rows).generate_displayed()

    def generate_weekly_information_table(self) -> dict[str, Any]:
        """``generateWeeklyInformationTable`` (215-236)."""
        rows: list[Any] = [
            TableHeader(["Week #", "Dates", "Total Weight Delta", "MVPA Total", "Goal", "% Goal Met", "Steps"])
        ]
        for datum in self.data.data_by_id["weekly"]:
            rows.append(self.generate_week_row_from(datum))
        return Table("Weekly Breakdown", rows).generate_displayed()

    def generate_week_row_from(self, data: StellarPageData) -> TableRow:
        """``generateWeekRowFrom`` (243-264): the week's row, linking its daily summary."""
        pid = js_prop(self.data.field("participant"), "couchId")
        start = format_moment(from_value(data.start_date), "YYYY-MM-DD")
        end = format_moment(from_value(data.end_date), "YYYY-MM-DD")
        page_id = self.data.daily_summary_page_id
        href = js_add(f"/pages/{page_id}?owner=", pid) + f"&startDate={start}&endDate={end}"
        link = Link("dailySummary", "GET", href)
        displayed = [
            data.calculate_week_number(),
            data.date_range(),
            data.weight_delta,
            data.total_mvpa_minutes,
            data.goal_minutes,
            data.percent_goal_complete,
            data.fitbit_steps,
        ]
        return TableRow(displayed, [link])

    def generate_avgs_table(self) -> dict[str, Any]:
        """``generateAvgsTable`` (266-282)."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["Average cigarettes smoked a day", "Average physical actvity a week"]),
            TableRow([data.avg_cigs, data.avg_activity]),
        ]
        return Table("Averages", rows).generate_displayed()

    def generate_daily_summary_table(self) -> dict[str, Any]:
        """``generateDailySummaryTable`` (286-316): one row per day.

        ``latestWeight`` is -1 on a day with no weight, so its ``weight`` is
        ``undefined`` (``null`` in the array).
        """
        rows: list[Any] = [
            TableHeader(
                ["Date", "Weight", "Calories", "Sat Fat Grams", "Fat Grams", "Protein Grams", "MVPA", "Steps"]
            )
        ]
        for datum in self.data.data_by_id["dailySummary"]:
            rows.append(
                TableRow(
                    [
                        datum.formatted_start_date,
                        js_prop(datum.latest_weight, "weight"),
                        datum.totalcalories,
                        js_add(datum.totalsatfat, " g"),
                        js_add(datum.totalfat, " g"),
                        js_add(datum.total_protein, " g"),
                        datum.total_mvpa_minutes,
                        datum.fitbit_steps,
                    ]
                )
            )
        title = js_add(js_add("Week ", self.data.calculate_week_number()), " - Day by Day Summary")
        return Table(title, rows).generate_displayed()

    def _week_title(self, middle: str) -> Any:
        """``Week ${calculateWeekNumber()}<middle> (${dateRange()})``."""
        data = self.data
        return js_add(js_add(js_add(js_add("Week ", data.calculate_week_number()), middle), data.date_range()), ")")

    def generate_daily_activity_details_table(self) -> dict[str, Any]:
        """``generateDailyActivityDetailsTable`` (320-340), stellar's own."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["Fitbit Mins", "Manual Mins", "MVPA Total", "Activity Goal", "% Goal Met"]),
            TableRow(
                [
                    data.fitbit_mvpa_minutes,
                    data.manual_mvpa_minutes,
                    data.total_mvpa_minutes,
                    data.goal_minutes,
                    data.percent_goal_complete,
                ]
            ),
        ]
        return Table(self._week_title(" Activity Summary ("), rows).generate_displayed()

    def generate_daily_activity_sessions_table(self) -> dict[str, Any]:
        """``generateDailyActivitySessionsTable`` (345-384): ``combinedActivity``, by date.

        ``combinedActivity`` spreads each record into a plain object, which
        drops the FitbitRecord class getter ``mvpaMinutes``: a Fitbit row's
        MVPA is ``undefined`` (``null``).
        """
        data = self.data
        rows: list[Any] = [TableHeader(["Type", "Date", "Steps", "MVPA", "Actvity Name"])]
        combined = data.combined_activity
        if len(combined) == 0:
            rows.append(TableRow(["No Activity Data", "", "", ""]))
        else:
            for pad in combined:
                if js_strict_eq(js_prop(pad, "type"), "FitbitRecord"):
                    rows.append(
                        TableRow(
                            [
                                "Fitbit",
                                js_prop(pad, "fitbitDate"),
                                js_prop(pad, "steps"),
                                js_prop(pad, "mvpaMinutes"),
                                "-",
                            ]
                        )
                    )
                else:
                    rows.append(
                        TableRow(
                            [
                                "Manual",
                                format_moment(from_unix(js_prop(pad, "date")), "YYYY-MM-DD"),
                                js_prop(pad, "steps"),
                                js_prop(pad, "mvpa"),
                                js_prop(pad, "paName"),
                            ]
                        )
                    )
        return Table(self._week_title(" Activity Details ("), rows).generate_displayed()

    def _week_label(self) -> Any:
        """The week stellar's nutrition and weight titles print: ``data.week``, the first condition's.

        smarter's copy prints ``data.calculateWeekNumber()`` there instead.
        """
        return self.data.week

    def _details_title(self) -> Any:
        """``Week ${data.week} Details (${data.dateRange()})``: ``week`` is the first condition's."""
        data = self.data
        return js_add(js_add(js_add(js_add("Week ", self._week_label()), " Details ("), data.date_range()), ")")

    def _in_participant_zone(self, seconds: Any) -> Any:
        """``Moment.unix(seconds).tz(participant.tz)`` when ``tz`` is truthy, else ``Moment.unix(seconds)``."""
        tz = participant_tz(self.data)
        moment = from_unix(seconds)
        return in_zone(moment, tz) if js_truthy(tz) else moment

    def generate_daily_nutrition_details_table(self) -> dict[str, Any]:
        """``generateDailyNutritionDetailsTable`` (391-406)."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["Cal Goal", "Fat Goal", "Protein Goal"]),
            TableRow(
                [
                    js_add(data.goal_calories, " cals"),
                    js_add(data.goal_fat, " g"),
                    js_add(data.goal_protein, " g"),
                ]
            ),
        ]
        return Table(self._details_title(), rows).generate_displayed()

    def generate_daily_nutrition_meals_table(self) -> dict[str, Any]:
        """``generateDailyNutritionMealsTable`` (411-450): ``No Food``, or one row per food."""
        data = self.data
        foods = js_list(data.field("foods"))
        rows: list[Any] = []
        if len(foods) == 0:
            rows.append(TableRow(["No Food", "", "", "", "", ""]))
        else:
            rows.append(TableHeader(["Day & Date", "Time", "Food", "Calories", "Fat Grams", "Protein"]))
            for food in foods:
                eaten = self._in_participant_zone(js_prop(food, "eatenAt"))
                rows.append(
                    TableRow(
                        [
                            format_moment(eaten, "dddd L"),
                            format_moment(eaten, "hh:mm a"),
                            js_prop(food, "name"),
                            js_add(js_parse_int(js_prop(food, "calories")), " cal"),
                            js_add(js_parse_int(js_prop(food, "fat")), " g"),
                            js_add(js_parse_int(js_prop(food, "protein")), " g"),
                        ]
                    )
                )
        title = js_add(js_add("Week ", self._week_label()), " Meals by Day")
        return Table(title, rows).generate_displayed()

    def generate_daily_weight_details_table(self) -> dict[str, Any]:
        """``generateDailyWeightDetailsTable`` (454-488)."""
        data = self.data
        latest = js_prop(data.latest_weight, "weight")
        if js_truthy(latest):
            lost = js_add(js_sub(latest, data.start_weight), " lbs")
            to_go = js_add(js_sub(latest, data.goal_weight), " lbs")
            shown: Any = js_add(latest, " lbs")
        else:
            shown, lost, to_go = "No weights this week", "", ""
        rows: list[Any] = [
            TableHeader(["Starting Weight", "Latest Weight", "Total Wt Change", "Wt Goal", "Wt Loss To Go"]),
            TableRow([js_add(data.start_weight, " lbs"), shown, lost, js_add(data.goal_weight, " lbs"), to_go]),
        ]
        return Table(self._details_title(), rows).generate_displayed()

    def generate_daily_weight_logs_table(self) -> dict[str, Any]:
        """``generateDailyWeightLogsTable`` (490-528): one row per weight, in the participant's zone."""
        data = self.data
        rows: list[Any] = [TableHeader(["Type", "Weight", "Logged at Time"])]
        weights = _js_values(data.field("weights"))
        if len(weights) == 0:
            rows.append(TableRow(["No weights Logged this week"]))
        else:
            for weight in weights:
                logged = self._in_participant_zone(js_prop(weight, "createdAt"))
                rows.append(
                    TableRow(
                        [
                            js_prop(weight, "weightType"),
                            js_add(js_prop(weight, "weight"), " lbs"),
                            format_moment(logged, "dddd L hh:mm a"),
                        ]
                    )
                )
        title = js_add(
            js_add(js_add(js_add("Week ", self._week_label()), " Weights Logged - "), len(weights)),
            " weights logged this week",
        )
        return Table(title, rows).generate_displayed()

    def _generate_daily_smoking_table(self) -> dict[str, Any]:
        """``_generateDailySmokingTable`` (532-566): one row per cigarette, in the participant's zone."""
        rows: list[Any] = [TableHeader(["Smoked at Time"])]
        cigarettes = _js_values(self.data.field("cigarettes"))
        if len(cigarettes) == 0:
            rows.append(TableRow(["No Cigarettes Logged"]))
        else:
            for cigarette in cigarettes:
                smoked = self._in_participant_zone(js_prop(cigarette, "smokedAt"))
                rows.append(TableRow([format_moment(smoked, "dddd L hh:mm a")]))
        title = js_add(js_add("Cigarettes Logged - ", len(cigarettes)), " total logged this week")
        return Table(title, rows).generate_displayed()

    def _generate_smoking_intentions_table(self) -> Any:
        """``_generateSmokingIntentionsTable`` (568-639): one row per daily goal.

        An intention other than 0, 1 or 2 hits ``default: return '-'``,
        which returns from the generator: the whole table is ``'-'``.
        """
        rows: list[Any] = [TableHeader(["Start Date", "Intention", "Max", "Quit Date", "Max Streak"])]
        goals = self.data.field("daily_goals")
        if js_prop(goals, "length") == 0:
            rows.append(TableRow(["No Goals Created"]))
        else:
            for goal in js_list(goals):
                start = format_moment(self._in_participant_zone(js_prop(goal, "startDate")), "dddd L")
                intention = js_prop(goal, "intention")
                streak = js_prop(goal, "streakMax")
                if js_strict_eq(intention, 0):
                    rows.append(TableRow([start, "Preparing", "-", "-", streak]))
                elif js_strict_eq(intention, 1):
                    rows.append(TableRow([start, "Reducing", js_prop(goal, "max"), "-", streak]))
                elif js_strict_eq(intention, 2):
                    quit_date = format_moment(self._in_participant_zone(js_prop(goal, "quitDate")), "dddd L")
                    rows.append(TableRow([start, "Quitting", "0", quit_date, streak]))
                else:
                    return "-"
        return Table("Smoking Intentions", rows).generate_displayed()

    def generate_tabbed_controls(self, current: str) -> list[dict[str, Any]]:
        """``generateTabbedControls`` (687-690) over stellar's ``DailyControl`` (706-780)."""
        data = self.data
        tabs = (
            (_SUMMARY, data.daily_summary_page_id),
            (_ACTIVITY, data.daily_activity_page_id),
            (_NUTRITION, data.daily_nutrition_page_id),
            (_SMOKING, data.daily_smoking_page_id),
        )
        return daily_controls(data, current, tabs)


class StellarPageController(PageController):
    """``stellarPageController`` (``stellarPageController.js``)."""

    namespace = "stellar"
    rel_href = "/rels/stellar/rel"
    page_data_cls = StellarPageData
    page_view_cls = StellarPageView
