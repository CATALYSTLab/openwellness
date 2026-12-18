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
import re
from datetime import datetime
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
    format_moment,
    from_unix,
    from_value,
    in_zone,
    js_to_number,
    parse_utc_ymdhms,
    start_of_day,
    start_of_isoweek,
    to_utc,
    value_of,
)
from ..page_data import PageData, js_keys, js_parse_int, js_prop
from . import (
    PageInputError,
    add_minutes,
    call_page_method,
    js_div,
    js_floor,
    js_list,
    js_mod,
    js_round,
    js_strict_eq,
    js_sub,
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


def _js_lt(left: Any, right: Any) -> bool:
    """JavaScript's ``left < right`` for the numbers and strings a getter compares."""
    if isinstance(left, str) and isinstance(right, str):
        return left.encode("utf-16-be") < right.encode("utf-16-be")
    a, b = _number(left), _number(right)
    return not (math.isnan(a) or math.isnan(b)) and a < b


def _js_ge(left: Any, right: Any) -> bool:
    """JavaScript's ``left >= right`` for numbers (``false`` with ``NaN``)."""
    a, b = _number(left), _number(right)
    return not (math.isnan(a) or math.isnan(b)) and a >= b


def _values(obj: Any) -> list[Any]:
    """``Object.values(obj)``: ``TypeError`` on null or undefined."""
    if obj is None or obj is MISSING:
        raise TypeError("Cannot convert undefined or null to object")
    if isinstance(obj, dict):
        return [obj[key] for key in js_keys(obj)]
    if isinstance(obj, list):
        return list(obj)
    if isinstance(obj, str):
        return list(obj)
    return []


def _parse_hh(moment: datetime | None, token: str) -> int | float:
    """``parseInt(m.format(token))``: ``NaN`` for an invalid Moment (``'Invalid date'``)."""
    return js_parse_int(format_moment(moment, token))


_DIGITS_RX: Final = re.compile(r"\d\d?")


def _time_of_day(text: str) -> str:
    """``Moment(text, 'HH:mm').format('h:mm A')`` (forgiving parse, local today).

    Moment's forgiving parse takes the first one or two digits for ``HH``
    and the next for ``mm`` wherever they are; an hour above 24 (24 only on
    the hour), a minute above 59 or no hour at all is ``'Invalid date'``.
    """
    found = _DIGITS_RX.search(text)
    if found is None:
        return "Invalid date"
    hour = int(found.group())
    rest = text[found.end():]
    minute_match = _DIGITS_RX.search(rest)
    minute = int(minute_match.group()) if minute_match is not None else 0
    if minute > 59 or hour > 24 or (hour == 24 and minute != 0):
        return "Invalid date"
    hour %= 24
    shown = 12 if hour % 12 == 0 else hour % 12
    return f"{shown}:{minute:02d} {'PM' if hour >= 12 else 'AM'}"


def _on_epoch_day(moment: datetime | None) -> datetime | None:
    """``moment.set({ year: 1970, month: 0, date: 1 })``: the wall time on 1970-01-01."""
    if moment is None:
        return None
    wall = moment.replace(year=1970, month=1, day=1, tzinfo=None)
    return wall.replace(tzinfo=moment.tzinfo)


def _reduce(items: list[Any], keep_current: Any) -> Any:
    """``items.reduce((acc, cur) => keep_current(acc, cur) ? cur : acc)`` with no initial value."""
    if not items:
        raise TypeError("Reduce of empty array with no initial value")
    held = items[0]
    for current in items[1:]:
        if keep_current(held, current):
            held = current
    return held


# --------------------------------------------------------------------------- #
# wellsPageData (wellsPageData.js)
# --------------------------------------------------------------------------- #


class WellsPageData(PageData):
    """``wellsPageData`` (``wellsPageData.js``)."""

    # Set only by fetchAllSleepGoals (1203-1208).
    sleep_goals: Any
    # Set by _fetchParticipants (848-865).
    items: Any
    pages: Any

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

    @property
    def fat(self) -> int | float:
        """``fat`` (101-107): ``parseInt`` of the foods' fat sum."""
        return js_parse_int(sum_field(self.field("foods"), "fat"))

    @property
    def totalcalories(self) -> int | float:
        """``totalcalories`` (113-119): ``calories`` again."""
        return js_parse_int(sum_field(self.field("foods"), "calories"))

    @property
    def totalfat(self) -> int | float:
        """``totalfat`` (125-131): ``fat`` again."""
        return js_parse_int(sum_field(self.field("foods"), "fat"))

    @property
    def weight(self) -> Any:
        """``weight`` (167-173): the last weight's ``weight``, else 0."""
        weights = self.field("weights")
        if weights is None or weights is MISSING:
            raise TypeError(f"Cannot read properties of {'null' if weights is None else 'undefined'} (reading 'slice')")
        last = weights[-1] if isinstance(weights, list) and weights else MISSING
        if js_truthy(last):
            return js_prop(last, "weight")
        return 0

    @property
    def goal_weight(self) -> Any:
        """``goalWeight`` (183-189): the latest goal's truthy ``weight``, else ``null`` (not the base's 0)."""
        goal = self.latest_goal
        if js_truthy(goal) and js_truthy(js_prop(goal, "weight")):
            return js_prop(goal, "weight")
        return None

    @property
    def formatted_start_date(self) -> str:
        """``formattedStartDate`` (212-214): ``startDate.format('M/D/YYYY')``."""
        return format_moment(self._moment("start_date"), "M/D/YYYY")

    def weight_date(self, ptz: Any = MISSING) -> str:
        """``weightDate(ptz)`` (218-232): the earliest weight's time, ``''`` with none.

        An Aria weight shows its ``time`` in UTC; any other its ``createdAt``
        in ``ptz`` when truthy, else local.
        """
        weights = self.field("weights")
        if weights is None or weights is MISSING:
            raise TypeError(f"Cannot read properties of {'null' if weights is None else 'undefined'} (reading 'length')")
        if isinstance(weights, list) and len(weights) == 0:
            return ""
        doc = self.earliest_weight
        if js_strict_eq(js_prop(doc, "weightType"), "Aria"):
            return format_moment(from_unix(js_prop(doc, "time"), utc=True), "hh:mm A")
        moment = from_unix(js_prop(doc, "createdAt"))
        if js_truthy(ptz):
            moment = in_zone(moment, ptz)
        return format_moment(moment, "hh:mm A")

    def _first_survey(self) -> Any:
        """``Object.values(this.surveyResults)[0]``, ``MISSING`` with none."""
        surveys = _values(self.field("survey_results"))
        return surveys[0] if surveys else MISSING

    def survey_date(self, ptz: Any = MISSING) -> str:
        """``surveyDate(ptz)`` (234-245): the first survey's ``createdAt`` (``ptz`` or local), ``''`` with none."""
        survey = self._first_survey()
        if survey is MISSING:
            return ""
        moment = from_unix(js_prop(survey, "createdAt"))
        if js_truthy(ptz):
            moment = in_zone(moment, ptz)
        return format_moment(moment, "hh:mm A")

    def survey_metric(self, type_: Any) -> Any:
        """``surveyMetric(type)`` (247-264): the first survey's ``full``, ``hungry`` or ``strong``."""
        survey = self._first_survey()
        if survey is MISSING:
            return ""
        for name in ("full", "hungry", "strong"):
            if js_strict_eq(type_, name):
                return js_prop(survey, name)
        return "Err"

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

    def _main_values(self, value_of_session: Any) -> list[Any]:
        """``events.filter(event => event.isMainSleep).map(value_of_session)``."""
        return [value_of_session(s) for s in self._main_sleeps()]

    def _avg_of(self, value_of_session: Any) -> int | float:
        """``parseInt(Math.round(parseInt(sum of main values, 0 for naps) / numSessions))``."""
        total: Any = 0
        for session in self._sleep_sessions():
            value: Any = 0
            if js_truthy(js_prop(session, "isMainSleep")):
                value = value_of_session(session)
            total = js_add(total, value)
        return js_parse_int(js_round(js_div(js_parse_int(total), self.num_sessions)))

    def _stat(self, type_: Any, value_of_session: Any) -> Any:
        """The ``Avg``/``Max``/``Min`` shape shared by 327-485."""
        if len(self._sleep_sessions()) == 0:
            return "No Sessions"
        if js_strict_eq(type_, "Avg"):
            return self._avg_of(value_of_session)
        if js_strict_eq(type_, "Max"):
            return _js_max(*self._main_values(value_of_session))
        if js_strict_eq(type_, "Min"):
            return _js_min(*self._main_values(value_of_session))
        return "Err"

    @staticmethod
    def _efficiency(session: Any) -> Any:
        return js_div(js_prop(session, "minutesAsleep"), js_prop(session, "timeInBed")) * 100

    def efficiency_stat(self, type_: Any) -> Any:
        """``efficiencyStat(type)`` (327-366): asleep over in bed, as a percentage.

        ``Avg`` sums the unrounded percentages; ``Max`` and ``Min`` round
        each (``Min`` through ``toFixed(0)``, which ``Math.min`` reads back
        as the same number).
        """
        if len(self._sleep_sessions()) != 0 and js_strict_eq(type_, "Avg"):
            return self._avg_of(self._efficiency)
        return self._stat(type_, lambda s: js_round(self._efficiency(s)))

    def timeinbed_stat(self, type_: Any) -> Any:
        """``timeinbedStat(type)`` (368-405): the main sleeps' ``timeInBed``."""
        return self._stat(type_, lambda s: js_prop(s, "timeInBed"))

    def timeasleep_stat(self, type_: Any) -> Any:
        """``timeasleepStat(type)`` (407-444): the main sleeps' ``minutesAsleep``."""
        return self._stat(type_, lambda s: js_prop(s, "minutesAsleep"))

    def waso_stat(self, type_: Any) -> Any:
        """``wasoStat(type)`` (446-485): ``timeInBed - minutesAsleep`` of the main sleeps."""
        return self._stat(type_, lambda s: js_sub(js_prop(s, "timeInBed"), js_prop(s, "minutesAsleep")))

    def avg_time(self, type_: Any) -> Any:
        """``avgTime(type)`` (487-554): the main sleeps' mean bed (``start``) or wake (``end``) time.

        Each time is read on UTC's wall clock from ``startTime`` (``end``
        adds ``timeInBed`` minutes); hours before noon count as the next
        day (+1440). An hour that is ``NaN`` (an unparsable ``startTime``)
        adds 0. The floor of the mean, less 1440 when above it, is printed
        through ``Moment('H:m', 'HH:mm').format('h:mm A')``.
        """
        if len(self._sleep_sessions()) == 0:
            return "No Sessions"
        if not (js_strict_eq(type_, "start") or js_strict_eq(type_, "end")):
            return "Err"
        total: Any = 0
        for session in self._sleep_sessions():
            value: Any = 0
            if js_truthy(js_prop(session, "isMainSleep")):
                moment = parse_utc_ymdhms(js_prop(session, "startTime"))
                if js_strict_eq(type_, "end"):
                    moment = add_minutes(moment, js_prop(session, "timeInBed"))
                hours = _parse_hh(moment, "HH")
                mins = _parse_hh(moment, "mm")
                value = 0
                if _js_ge(hours, 12):
                    value = js_add(js_add(value, hours * 60), mins)
                elif _js_lt(hours, 12):
                    value = js_add(js_add(js_add(value, hours * 60), mins), 1440)
            total = js_add(total, value)
        totalmins: Any = js_parse_int(total)
        totalmins = js_parse_int(js_floor(js_div(totalmins, self.num_sessions)))
        if _js_lt(1440, totalmins):
            totalmins = totalmins - 1440
        hours = js_floor(js_div(totalmins, 60))
        mins = js_mod(totalmins, 60)
        return _time_of_day(js_add(js_add(hours, ":"), mins))

    def _wall_times(self, end: bool) -> list[datetime | None]:
        """Each main sleep's ``Moment(startTime)`` (plus ``timeInBed`` minutes for ``end``) on 1970-01-01."""
        times: list[datetime | None] = []
        for session in self._main_sleeps():
            moment = from_value(js_prop(session, "startTime"))
            if end:
                moment = add_minutes(moment, js_prop(session, "timeInBed"))
            times.append(_on_epoch_day(moment))
        return times

    def min_time(self, type_: Any) -> Any:
        """``minTime(type)`` (556-588): the earliest bed time; for ``end``, the LAST main sleep's wake time.

        ``end`` compares each wake time with ``earliest.endTime``, which is
        ``undefined``, so ``isBefore`` compares with now: a valid 1970 time is
        always before it, so each valid time replaces the one held. With no
        main sleep, ``reduce`` throws ``TypeError``.
        """
        if len(self._sleep_sessions()) == 0:
            return "No Sessions"
        if js_strict_eq(type_, "start"):
            held = _reduce(self._wall_times(False), lambda acc, cur: cur is not None and acc is not None and cur < acc)
            return format_moment(held, "h:mm A")
        if js_strict_eq(type_, "end"):
            held = _reduce(self._wall_times(True), lambda acc, cur: cur is not None)
            return format_moment(held, "h:mm A")
        return "Err"

    def max_time(self, type_: Any) -> Any:
        """``maxTime(type)`` (590-622): the latest bed time; for ``end``, the FIRST main sleep's wake time.

        ``end`` compares with ``latest.endTime`` (``undefined``, so now): no
        1970 time is after it, so the first is kept.
        """
        if len(self._sleep_sessions()) == 0:
            return "No Sessions"
        if js_strict_eq(type_, "start"):
            held = _reduce(self._wall_times(False), lambda acc, cur: cur is not None and acc is not None and cur > acc)
            return format_moment(held, "h:mm A")
        if js_strict_eq(type_, "end"):
            held = _reduce(self._wall_times(True), lambda acc, cur: False)
            return format_moment(held, "h:mm A")
        return "Err"

    def gettotaltime(self, doctype: Any) -> Any:
        """``gettotaltime(doctype)`` (644-659): the main sleeps' ``timeInBed`` or ``minutesAsleep`` sum.

        A ``null`` value is skipped; ``undefined`` is added (``NaN``).
        """
        fields = {"inbed": "timeInBed", "usagehours": "cpapUsed", "minutesAsleep": "minutesAsleep"}
        total: Any = 0
        for session in self._main_sleeps():
            name = fields.get(doctype) if isinstance(doctype, str) else None
            if name is None:
                continue
            value = js_prop(session, name)
            if value is not None:
                total = js_add(total, value)
        return total

    @property
    def inbedtimeforday(self) -> Any:
        """``inbedtimeforday`` (684-686)."""
        return self.gettotaltime("inbed")

    @property
    def successforday(self) -> int | float:
        """``successforday`` (688-691): ``Math.min(Math.round(inbed / 510 * 100), 100)``."""
        return _js_min(js_round(js_div(self.gettotaltime("inbed"), 510) * 100), 100)

    @property
    def asleepforday(self) -> Any:
        """``asleepforday`` (693-695)."""
        return self.gettotaltime("minutesAsleep")

    @staticmethod
    def convert_to_hours_and_mins(time: Any) -> str:
        """``convertToHoursandMins(time)`` (719-725): ``hh:mm``, each part zero-padded below 10."""
        hours: Any = js_floor(js_div(time, 60))
        mins: Any = js_mod(time, 60)
        mins = js_add("0" if _js_lt(mins, 10) else "", mins)
        hours = js_add("0" if _js_lt(hours, 10) else "", hours)
        return js_add(js_add(hours, ":"), mins)

    def fetch_goal_for(self, metric: Any) -> Any:
        """``fetchGoalFor(metric)`` (831-842): ``'-'`` whatever the goal."""
        _ = self.latest_goal
        return "-"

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

    def fetch_all_sleep_goals(self) -> Any:
        """``fetchAllSleepGoals`` (1203-1208): ``Goal.fetchGoalByType(owner, 0, end, 1)``.

        ``end`` is ``Moment(endDate).utc().endOf('day').unix()``, the end of
        the UTC day: every sleep goal (``kind`` 1) starting by then,
        ``createdAt`` ascending. Sets ``sleepGoals``.
        """
        end_date = self._moment("end_date")
        end = unix_or_nan(None if end_date is None else end_of_day(to_utc(end_date)))
        self.sleep_goals = goals_by_type(self.cb_admin, self.field("owner"), 0, end, 1)
        return self.sleep_goals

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


    def _fetch_participants(self) -> None:
        """``_fetchParticipants`` (848-865): a row per participant of the page, over now's iso week.

        frame builds each row from ``{startDate, endDate, owner}`` alone (no
        ``studyId``, no ``cbAdmin``: frame's models read through a global
        bucket); here each row carries the parent's ``cbAdmin`` to read with.
        """
        self.fetch_participants_paged()
        self.items = js_prop(self.participants_page, "items")
        self.pages = js_prop(self.participants_page, "pages")
        self.participant_data: list[WellsPageData] = []
        now = moment_input(MISSING, self.cb_admin)
        start = None if now is None else start_of_isoweek(now)
        end = None if now is None else end_of_isoweek(now)
        for participant in js_list(js_prop(self.participants_page, "data")):
            row = self._row(
                {"cbAdmin": self.cb_admin, "startDate": start, "endDate": end, "owner": js_prop(participant, "couchId")}
            )
            row.participant = participant
            row._fetch_participant_row()
            self.participant_data.append(row)

    def _fetch_participant_row(self) -> None:
        """``_fetchParticipantRow`` (867-877): settings, then the row week's reads."""
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_fitbit_records()
        self.fetch_activities()

    def _fetch_info(self) -> None:
        """``_fetchInfo`` (881-890)."""
        self.fetch_participant()
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_user()
        self.fetch_coach()
        self.fetch_fitbit()

    def _day_inputs(self) -> list[dict[str, Any]]:
        """One input per ``datesByDay`` day: ``Moment(day).startOf('day')`` to ``.endOf('day')``."""
        day_input = self.fetch_inputs()
        inputs: list[dict[str, Any]] = []
        for day in self.dates_by_day:
            moment = from_value(day)
            start = None if moment is None else start_of_day(moment)
            end = None if moment is None else end_of_day(moment)
            inputs.append({**day_input, "startDate": start, "endDate": end})
        return inputs

    def _fetch_daily_summary(self) -> None:
        """``_fetchDailySummary`` (952-972): a row per day of ``datesByDay``, then the parent's reads.

        frame starts the rows' reads before awaiting ``fetchUserSettings``,
        so they come first here.
        """
        summary: list[WellsPageData] = []
        for day_input in self._day_inputs():
            row = self._row(day_input)
            summary.append(row)
            row._fetch_daily_summary_row()
        self.data_by_id["dailySummary"] = summary
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_all_weekly_goals()

    def _fetch_daily_summary_row(self) -> None:
        """``_fetchDailySummaryRow`` (980-997); ``fetchActivities`` is listed twice, and so read twice."""
        self.fetch_weights()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_activities()
        self.fetch_user_stress()
        self.fetch_goals()
        self.fetch_fitbit_sleep_sessions()
        self.fetch_sessions()
        self.fetch_user_foods()
        self.fetch_survey_results()

    def _fetch_daily_activity(self) -> None:
        """``_fetchDailyActivity`` (1004-1029): settings, the window's reads, then a chart row per day (never shown).

        ``fetchActivities`` is listed twice, and so read twice.
        """
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_all_weekly_goals()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_activities()
        chart: list[WellsPageData] = []
        for day_input in self._day_inputs():
            row = self._row(day_input)
            chart.append(row)
            row._fetch_daily_activity_charts_data()
        self.data_by_id["dailyActivityChart"] = chart

    def _fetch_daily_activity_charts_data(self) -> None:
        """``_fetchDailyActivityChartsData``: the LATER definition (1113-1118), the one a class keeps.

        frame defines it twice (1031-1037 and 1113-1118); a class body's
        later method of the same name replaces the earlier, so only 1113 is
        ported. The two differ only by a commented-out
        ``fetchFitbitHeartRecords`` line, so both read FitbitRecords and
        PhysicalActivities and nothing else.
        """
        self.fetch_fitbit_records()
        self.fetch_activities()

    def _fetch_daily_nutrition(self) -> None:
        """``_fetchDailyNutrition`` (1044-1068): settings, the window's reads, then a chart row per day.

        The chart rows (``dailyNutritionChart``) feed the three nutrition
        charts, which the view evaluates and drops.
        """
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_all_weekly_goals()
        self.fetch_user_foods()
        self.fetch_weights()
        self.fetch_fitbit()
        self.fetch_coach()
        self.fetch_survey_results()
        chart: list[WellsPageData] = []
        for day_input in self._day_inputs():
            row = self._row(day_input)
            chart.append(row)
            row._fetch_daily_nutrition_charts_daily_data()
        self.data_by_id["dailyNutritionChart"] = chart

    def _fetch_daily_nutrition_charts_daily_data(self) -> None:
        """``_fetchDailyNutritionChartsDailyData``: the LATER definition (1120-1125), the one a class keeps.

        frame defines it twice (1070-1075 and 1120-1125) with the same body;
        only 1120 is ported. Reads UserFoods and the weights
        (:meth:`fetch_weights`, wells' override).
        """
        self.fetch_user_foods()
        self.fetch_weights()

    def _fetch_daily_sleep(self) -> None:
        """``_fetchDailySleep`` (1083-1106): settings, the window's reads, then a chart row per day."""
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_fitbit_sleep_sessions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_all_sleep_goals()
        chart: list[WellsPageData] = []
        for day_input in self._day_inputs():
            row = self._row(day_input)
            chart.append(row)
            row._fetch_daily_sleep_charts_data()
        self.data_by_id["dailySleepChart"] = chart

    def _fetch_daily_sleep_charts_data(self) -> None:
        """``_fetchDailySleepChartsData`` (1127-1131)."""
        self.fetch_fitbit_sleep_sessions()


class WellsPageController(PageController):
    """``wellsPageController`` (``wellsPageController.js``)."""

    namespace = "wells"
    rel_href = "/rels/wells/rel"
    page_data_cls = WellsPageData
    page_view_cls = WellsPageView
