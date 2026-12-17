"""uOfK: frame's University of Kentucky study page controller (D-26 overflow, 11-22).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/uOfK/``:

* ``ukPageController.js`` (17 lines): namespace ``uk``, relHref
  ``/rels/uOfK/rel``, :class:`UOfKPageData` and :class:`UOfKPageView`;
* ``ukPageData.js`` (695 lines): the constructor (11-34), the getters and
  helpers (36-399), ``fetchUserFoods`` (405-420), the per-page fetches and
  their rows (422-643), ``fetchSessions`` (653-658), ``fetchInputs`` (660-668),
  ``_validateInputFor``/``fetchFor`` (670-691);
* ``ukPageView.js`` (756 lines): one generator per page id (27-107), the
  tables (109-623), the buttons (627-649) and the ``DailyControl`` tabs
  (Summary, Nutrition, Activity, Sleep, Stress; 671-754).

Page ids (``pageIDs``, in frame's order): ``weekly``, ``dailySummary``,
``dailyNutrition``, ``dailyActivity``, ``dailySleep``, ``dailyStress``,
``info``.

uOfK is not a copy of evo or prove: it is ported from its own files. Every
read is a base reader (:class:`..page_data.PageData`): ``UserFood.fetchFood``
(418) through :meth:`..page_data.PageData.fetch_user_foods` and
``Session.fetchSessions`` (656) through
:meth:`..page_data.PageData.fetch_sessions`. uOfK adds no N1QL statement and
no view read.

* ``fetchSessions`` (653-658) is the base reader's text (``startDate.unix()``
  to ``endDate.unix()``; its comment about milliseconds is stale), so it is
  inherited.
* ``fetchUserFoods`` (405-420) moves the bounds to the participant's zone
  when ``this.participant.tz`` is set. On every page path it runs before
  the participant is fetched (the weekly, summary and chart rows never fetch
  one; ``_fetchDailyNutrition`` calls it in the same ``Promise.all`` as
  ``fetchParticipant``, and its test runs before its first ``await``), so
  frame always takes the ``unix()`` branch. The port keeps both branches and
  the order that makes it so.

Dates. ``startDate`` is ``Moment(input.startDate)`` and ``endDate`` is
``Moment(input.endDate).endOf('day')``, aware datetimes on their own wall
clock (:mod:`..moment`).

frame starts each page's reads together (``Promise.all``) and the rows' reads
alongside the parent's; here they run in code order, so the step a failure
names is the first failing read in that order. Every read only reads.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar, Final

from .....event_handlers.hapi import js_string
from ....shared.joi import MISSING
from ...summary import js_add
from ..components import Button, Table, TableHeader, TableRow, js_truthy
from ..controller import PageController
from ..couch import js_string_key
from ..link import Link
from ..moment import (
    add_days,
    end_of_day,
    end_of_isoweek,
    format_moment,
    from_unix,
    from_value,
    in_zone,
    js_to_number,
    start_of_day,
    start_of_isoweek,
    tz_parse,
)
from ..page_data import PageData, js_parse_int, js_prop
from ..page_view import PageView
from . import (
    PageInputError,
    call_page_method,
    daily_controls,
    js_div,
    js_list,
    js_round,
    js_strict_eq,
    js_sub,
    moment_input,
    ms_to_seconds,
    page_method,
    participant_tz,
    sum_field,
)

__all__ = ["UOFK_KEY", "UOfKPageController", "UOfKPageData", "UOfKPageView"]

UOFK_KEY: Final = "uOfK"

# ukPageData.js 105-121: appGroup -> condition label.
_CONDITIONS: Final[tuple[tuple[int, str], ...]] = (
    (0, "Assessment"),
    (1, "SS"),
    (2, "CV"),
    (3, "Eligible"),
    (4, "Ineligible"),
)

# ukPageData.js 164-183: fetchGoalFor's metric -> the latest goal's field.
_GOAL_FIELDS: Final[dict[str, str]] = {
    "fv": "fruitVegCredit",
    "sleep": "sleepMinutes",
    "relaxation": "relaxationExercises",
    "inactive": "inactiveMinutes",
    "stress": "stressRating",
}


# ukPageView.js 683-691: DailyControl.types, in orderedTypes' order.
_SUMMARY: Final = "Summary"
_NUTRITION: Final = "Nutrition"
_ACTIVITY: Final = "Activity"
_SLEEP: Final = "Sleep"
_STRESS: Final = "Stress"

# ukPageView.js 597-608: a Session's sessionType -> its name.
_SESSION_TYPES: Final[tuple[tuple[int, str], ...]] = ((0, "Relax"), (1, "Meditate"), (2, "Imagine"))


# --------------------------------------------------------------------------- #
# JavaScript helpers
# --------------------------------------------------------------------------- #


def _number(value: Any) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return js_to_number(value)


def _js_floor(value: Any) -> int | float:
    """``Math.floor``: ``NaN`` and infinities pass through."""
    number = _number(value)
    if math.isnan(number) or math.isinf(number):
        return number
    return math.floor(number)


def _js_mod(left: Any, right: Any) -> float:
    """JavaScript's ``left % right`` (the sign of the dividend)."""
    a, b = _number(left), _number(right)
    if math.isnan(a) or math.isnan(b) or math.isinf(a) or b == 0:
        return math.nan
    if math.isinf(b):
        return a
    result = math.fmod(a, b)
    return int(result) if result.is_integer() and isinstance(left, int) and isinstance(right, int) else result


def _primitive(value: Any) -> Any:
    return js_string_key(value) if isinstance(value, (dict, list)) else value


def _js_compare(left: Any, right: Any) -> int | None:
    """``-1``/``0``/``1`` as JavaScript's relational operators read them, ``None`` when undefined (NaN)."""
    lprim, rprim = _primitive(left), _primitive(right)
    if isinstance(lprim, str) and isinstance(rprim, str):
        a16, b16 = lprim.encode("utf-16-be"), rprim.encode("utf-16-be")
        return (a16 > b16) - (a16 < b16)
    a, b = js_to_number(lprim), js_to_number(rprim)
    if math.isnan(a) or math.isnan(b):
        return None
    return (a > b) - (a < b)


def _js_lt(left: Any, right: Any) -> bool:
    """JavaScript's ``left < right``."""
    return _js_compare(left, right) == -1


def _js_gt(left: Any, right: Any) -> bool:
    """JavaScript's ``left > right``."""
    return _js_compare(left, right) == 1


def _has_key(value: Any, key: str) -> bool:
    """JavaScript's ``key in value`` (``TypeError`` on a primitive)."""
    if not isinstance(value, dict):
        raise TypeError(f"Cannot use 'in' operator to search for '{key}'")
    return key in value


def _is_member_of(admin: Any, group: str) -> bool:
    """``admin.isMemberOf(group)`` (``admin.js`` 113-117): ``this.groups.hasOwnProperty(group)``.

    ``input.admin`` is ``credentials.roles.admin``; with none, or with no
    ``groups`` object, frame throws ``TypeError``.
    """
    if admin is None or admin is MISSING:
        raise TypeError(f"Cannot read properties of {js_string(admin)} (reading 'isMemberOf')")
    groups = js_prop(admin, "groups")
    if groups is None or groups is MISSING:
        raise TypeError(f"Cannot read properties of {js_string(groups)} (reading 'hasOwnProperty')")
    return isinstance(groups, dict) and group in groups


def _add_minutes(moment: datetime | None, minutes: Any) -> datetime | None:
    """``moment.add(minutes, 'minutes')`` (moment 2.30): an absolute shift on the Moment's zone.

    ``createDuration`` takes ``+minutes`` and the Duration reads
    ``minute || 0``, so a value whose number is ``NaN`` (``undefined``, a
    non-numeric string) adds nothing and ``null`` adds 0; an infinite one
    makes the date invalid (``None``). ``setTime`` truncates the sum.
    """
    if moment is None:
        return None
    number = js_to_number(minutes)
    if math.isnan(number):
        return moment
    if math.isinf(number):
        return None
    instant = moment.astimezone(UTC)
    epoch_ms = (instant - _EPOCH) // timedelta(milliseconds=1)
    total = math.trunc(epoch_ms + number * 60000)
    return (_EPOCH + timedelta(milliseconds=total)).astimezone(moment.tzinfo)


_EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)


# --------------------------------------------------------------------------- #
# UKPageData (ukPageData.js)
# --------------------------------------------------------------------------- #


class UOfKPageData(PageData):
    """``UKPageData`` (``ukPageData.js``)."""

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (11-34)."""
        super().__init__(page_input)
        page_input = page_input if page_input is not None else {}
        deps = page_input.get("cbAdmin", MISSING)
        self.data_by_id: dict[str, Any] = {}
        self.owner = page_input.get("owner", MISSING)
        self.start_date = moment_input(page_input.get("startDate", MISSING), deps)
        end = moment_input(page_input.get("endDate", MISSING), deps)
        self.end_date = None if end is None else end_of_day(end)
        self.weekly_page_id = "weekly"
        self.daily_summary_page_id = "dailySummary"
        self.daily_nutrition_page_id = "dailyNutrition"
        self.daily_activity_page_id = "dailyActivity"
        self.daily_sleep_page_id = "dailySleep"
        self.daily_stress_page_id = "dailyStress"
        self.info_page_id = "info"
        self.page_ids = {
            self.weekly_page_id: "_fetch_weekly",
            self.daily_summary_page_id: "_fetch_daily_summary",
            self.daily_nutrition_page_id: "_fetch_daily_nutrition",
            self.daily_activity_page_id: "_fetch_daily_activity",
            self.daily_sleep_page_id: "_fetch_daily_sleep",
            self.daily_stress_page_id: "_fetch_daily_stress",
            self.info_page_id: "_fetch_info_page",
        }

    # ----------------------------------------------------------------- getters

    def _foods(self) -> list[Any]:
        return js_list(self.field("foods"))

    @property
    def totalcalories(self) -> int | float:
        """``totalcalories`` (40-46): ``parseInt`` of the foods' calorie sum."""
        return js_parse_int(sum_field(self.field("foods"), "calories"))

    @property
    def totalfat(self) -> int | float:
        """``totalfat`` (52-58)."""
        return js_parse_int(sum_field(self.field("foods"), "fat"))

    @property
    def totalsatfat(self) -> int | float:
        """``totalsatfat`` (64-75): only a truthy ``satFat`` is added."""
        return js_parse_int(sum_field(self.field("foods"), "satFat", truthy_only=True))

    @property
    def weight(self) -> Any:
        """``weight`` (81-87): the last weight's ``weight``, else 0."""
        weights = self.field("weights")
        if not isinstance(weights, list):
            raise TypeError("this.weights.slice is not a function")
        last = weights[-1] if weights else MISSING
        if js_truthy(last):
            return js_prop(last, "weight")
        return 0.0

    def _first_condition(self) -> Any:
        """``this.conditions[0]`` (``TypeError`` when unset)."""
        conditions = self.field("conditions")
        if conditions is None or conditions is MISSING:
            raise TypeError(f"Cannot read properties of {js_string(conditions)} (reading '0')")
        if isinstance(conditions, list):
            return conditions[0] if conditions else MISSING
        return js_prop(conditions, "0")

    @property
    def weight_delta(self) -> Any:
        """``weightDelta`` (93-99): the FIRST condition's ``weightDelta``, else 0."""
        first = self._first_condition()
        if js_truthy(first):
            return js_prop(first, "weightDelta")
        return 0.0

    @property
    def condition(self) -> str:
        """``condition`` (105-121): the latest condition's ``appGroup`` label, else ``'Unknown'``."""
        latest = self.latest_condition
        if js_truthy(latest):
            group = js_prop(latest, "appGroup")
            for value, label in _CONDITIONS:
                if js_strict_eq(group, value):
                    return label
        return "Unknown"

    @property
    def group(self) -> Any:
        """``group`` (128-134): the latest condition's ``appGroup``, else 0."""
        latest = self.latest_condition
        if js_truthy(latest):
            return js_prop(latest, "appGroup")
        return 0

    @property
    def formatted_start_date(self) -> str:
        """``formattedStartDate`` (140-142): ``startDate.format('M/D/YYYY')``."""
        return format_moment(self._moment("start_date"), "M/D/YYYY")

    def convert_to_duration(self, time: Any) -> str:
        """``convertToDuration(time)`` (149-153): seconds as ``'<m> mins <s> secs'``."""
        mins = js_round(_js_floor(js_div(time, 60)))
        secs = js_round(_js_mod(time, 60))
        return js_add(js_add(js_add(mins, " mins "), secs), " secs")

    @property
    def days_logged(self) -> int:
        """``daysLogged`` (160-162): ``combinedActivity.length``."""
        return len(self.combined_activity)

    def fetch_goal_for(self, metric: Any) -> Any:
        """``fetchGoalFor(metric)`` (164-183): the latest goal's field, ``'-'`` with no goal.

        ``incentive`` is ``rewardEarned``, ``'-'`` when it is ``null``; any
        other metric is ``'-'``.
        """
        goal = self.latest_goal
        if goal is None:
            return "-"
        if isinstance(metric, str) and metric in _GOAL_FIELDS:
            return js_prop(goal, _GOAL_FIELDS[metric])
        if js_strict_eq(metric, "incentive"):
            earned = js_prop(goal, "rewardEarned")
            return "-" if earned is None else earned
        return "-"

    @property
    def lowfruit(self) -> int | float:
        """``lowfruit`` (186-198): the least ``fvCredit`` (``parseInt``), 0 with no food."""
        foods = self._foods()
        if len(foods) == 0:
            return 0
        low: Any = math.inf
        for food in foods:
            credit = js_prop(food, "fvCredit")
            if credit is not None:
                low = credit if _js_lt(credit, low) else low
        return js_parse_int(low)

    @property
    def highfruit(self) -> int | float:
        """``highfruit`` (200-211): the greatest ``fvCredit`` from 0 (``parseInt``)."""
        foods = self._foods()
        if len(foods) == 0:
            return 0
        high: Any = 0
        for food in foods:
            credit = js_prop(food, "fvCredit")
            if credit is not None:
                high = credit if _js_gt(credit, high) else high
        return js_parse_int(high)

    @property
    def avgfruit(self) -> int | float:
        """``avgfruit`` (213-226): ``Math.floor(parseInt(sum of fvCredit) / 7)``."""
        foods = self._foods()
        if len(foods) == 0:
            return 0
        total: Any = 0
        for food in foods:
            value: Any = 0
            credit = js_prop(food, "fvCredit")
            if credit is not None:
                value = credit
            total = js_add(total, value)
        return _js_floor(js_div(js_parse_int(total), 7))

    @property
    def avg_food_logged(self) -> int | float:
        """``avgFoodLogged`` (228-232): ``Math.floor(foods.length / 7)``."""
        foods = self._foods()
        if len(foods) == 0:
            return 0
        return _js_floor(len(foods) / 7)

    def _records(self) -> list[Any]:
        return js_list(self.field("fitbit_records"))

    @property
    def total_inactive_minutes(self) -> int | float:
        """``totalInactiveMinutes`` (234-241).

        ``reduce`` has no initial value, so the first record (an object) is
        the accumulator: one record is returned as is, and adding to it
        concatenates ``'[object Object]'``. ``parseInt`` of either is ``NaN``
        whenever a record exists.
        """
        records = self._records()
        if len(records) == 0:
            return 0
        total: Any = records[0]
        for record in records[1:]:
            total = js_add(total, js_prop(record, "sedentaryMinutes"))
        return _js_floor(js_parse_int(total))

    @staticmethod
    def _inactive_ratio(record: Any) -> int | float:
        """``Math.floor(sedentaryMinutes / (very + lightly + fairly))``."""
        sedentary = js_prop(record, "sedentaryMinutes")
        active = js_add(
            js_add(js_prop(record, "veryActiveMinutes"), js_prop(record, "lightlyActiveMinutes")),
            js_prop(record, "fairlyActiveMinutes"),
        )
        return _js_floor(js_div(sedentary, active))

    @property
    def inactive_high(self) -> int | float:
        """``inactiveHigh`` (243-252): the greatest sedentary-to-active ratio from 0."""
        records = self._records()
        if len(records) == 0:
            return 0
        high: Any = 0
        for record in records:
            value = self._inactive_ratio(record)
            high = value if _js_gt(value, high) else high
        return _js_floor(js_parse_int(high))

    @property
    def inactive_low(self) -> int | float:
        """``inactiveLow`` (254-263): the least ratio, but from 0 (so 0 unless a ratio is negative)."""
        records = self._records()
        if len(records) == 0:
            return 0
        low: Any = 0
        for record in records:
            value = self._inactive_ratio(record)
            low = value if _js_lt(value, low) else low
        return _js_floor(js_parse_int(low))

    @staticmethod
    def _sleep_minutes(sleep: Any, default: Any) -> Any:
        """A session's minutes: a UserSleep's ``(outOfBedTime - inBedTime) / 60``, a FitbitSleep's ``minutesAsleep``."""
        kind = js_prop(sleep, "type")
        if js_strict_eq(kind, "UserSleep"):
            return js_div(js_sub(js_prop(sleep, "outOfBedTime"), js_prop(sleep, "inBedTime")), 60)
        if js_strict_eq(kind, "FitbitSleep"):
            return js_prop(sleep, "minutesAsleep")
        return default

    @property
    def lowsleep(self) -> Any:
        """``lowsleep`` (266-281): the shortest session (``parseInt``) as ``minsToString``, 0 with none."""
        sleeps = self.combined_sleep
        if len(sleeps) == 0:
            return 0
        low: Any = math.inf
        for sleep in sleeps:
            value = self._sleep_minutes(sleep, low)
            low = value if _js_lt(value, low) else low
        return self.mins_to_string(js_parse_int(low))

    @property
    def highsleep(self) -> Any:
        """``highsleep`` (284-299): the longest session from 0, as ``minsToString``."""
        sleeps = self.combined_sleep
        if len(sleeps) == 0:
            return 0
        high: Any = 0
        for sleep in sleeps:
            value = self._sleep_minutes(sleep, high)
            high = value if _js_gt(value, high) else high
        return self.mins_to_string(js_parse_int(high))

    def mins_to_string(self, totalmins: Any) -> str:
        """``minsToString(totalmins)`` (302-306): ``Math.floor(m / 60) + 'h ' + m % 60 + 'm'``."""
        hours = js_add(_js_floor(js_div(totalmins, 60)), "h ")
        mins = js_add(_js_mod(totalmins, 60), "m")
        return js_add(hours, mins)

    @property
    def avgsleep(self) -> Any:
        """``avgsleep`` (308-314): ``totalsleep / sessions`` as ``'<h>h <m> m'``, 0 with none."""
        sleeps = self.combined_sleep
        if len(sleeps) == 0:
            return 0
        diff = js_div(self.totalsleep, len(sleeps))
        hours = _js_floor(js_div(diff, 60))
        mins = _js_mod(diff, 60)
        return js_add(js_add(js_add(_js_floor(hours), "h "), _js_floor(mins)), " m")

    @property
    def totalsleep(self) -> Any:
        """``totalsleep`` (316-329): the sessions' minutes; another type adds ``undefined`` (``NaN``)."""
        sleeps = self.combined_sleep
        if len(sleeps) == 0:
            return 0
        total: Any = 0
        for sleep in sleeps:
            total = js_add(total, self._sleep_minutes(sleep, MISSING))
        return total

    @property
    def total_manage(self) -> int:
        """``totalManage`` (331-340): the sessions holding a ``sessionType`` key."""
        sessions = js_list(self.field("sessions"))
        if len(sessions) == 0:
            return 0
        return sum(1 for session in sessions if _has_key(session, "sessionType"))

    @property
    def inactive_percent_goals(self) -> str:
        """``inactivePercentGoals`` (342-344): ``'-'``."""
        return "-"

    @property
    def inacvtive_average(self) -> Any:
        """``inacvtiveAverage`` (346-354, frame's spelling): mean ``sedentaryMinutes``, ``'-'`` with none."""
        records = self._records()
        if len(records) == 0:
            return "-"
        total: Any = 0
        for record in records:
            total = js_add(total, js_prop(record, "sedentaryMinutes"))
        return js_div(total, len(records))

    @property
    def totalfv_credit(self) -> Any:
        """``totalfvCredit`` (356-362): the foods' ``fvCredit`` sum."""
        return sum_field(self.field("foods"), "fvCredit")

    def _stress(self) -> list[Any]:
        return js_list(self.field("user_stress"))

    @property
    def avg_stress(self) -> int | float:
        """``avgStress`` (364-372): ``Math.round`` of the mean rating, 0 with none."""
        stress = self._stress()
        if len(stress) == 0:
            return 0
        return js_round(js_div(sum_field(stress, "rating"), len(stress)))

    @property
    def min_stress(self) -> int | float:
        """``minStress`` (374-386): the least non-null rating (``parseInt``)."""
        stress = self._stress()
        if len(stress) == 0:
            return 0
        low: Any = math.inf
        for record in stress:
            rating = js_prop(record, "rating")
            if rating is not None:
                low = rating if _js_lt(rating, low) else low
        return js_parse_int(low)

    @property
    def max_stress(self) -> int | float:
        """``maxStress`` (388-399): the greatest non-null rating from 0 (``parseInt``)."""
        stress = self._stress()
        if len(stress) == 0:
            return 0
        high: Any = 0
        for record in stress:
            rating = js_prop(record, "rating")
            if rating is not None:
                high = rating if _js_gt(rating, high) else high
        return js_parse_int(high)

    # ------------------------------------------------------------------ reads

    def fetch_user_foods(self, start: Any = None, end: Any = None) -> Any:
        """``fetchUserFoods`` (405-420): the participant zone's days, else the unix window.

        With a truthy ``participant.tz``: ``Moment.tz(startDate, tz)
        .startOf('day')`` to ``Moment.tz(endDate, tz).endOf('day')``, each
        ``valueOf() / 1000``. frame never has the participant when this runs
        (see the module docstring); frame's override takes no arguments.
        """
        participant = self.field("participant")
        tz = js_prop(participant, "tz") if js_truthy(participant) else MISSING
        if js_truthy(tz):
            start_moment = tz_parse(self._moment("start_date"), tz)
            end_moment = tz_parse(self._moment("end_date"), tz)
            start = ms_to_seconds(None if start_moment is None else start_of_day(start_moment))
            end = ms_to_seconds(None if end_moment is None else end_of_day(end_moment))
        else:
            start = self._unix("start_date")
            end = self._unix("end_date")
        return super().fetch_user_foods(start, end)

    # ``fetchSessions`` (653-658) is the base reader's text: inherited.

    # ---------------------------------------------------------------- methods

    def fetch_inputs(self) -> dict[str, Any]:
        """``fetchInputs`` (660-668)."""
        inputs = super().fetch_inputs()
        inputs.update({"owner": self.owner, "startDate": self.start_date, "endDate": self.end_date})
        return inputs

    def validate_input_for(self, page_id: str) -> None:
        """``_validateInputFor`` (670-681): ``cbAdmin``, ``owner``, ``startDate``, ``endDate``.

        A Moment is an object, so the dates are never missing (an invalid
        Moment too).
        """
        missing = [
            key
            for key, value in (("cbAdmin", self.cb_admin), ("owner", self.owner))
            if not js_truthy(value)
        ]
        if missing:
            raise PageInputError("Missing " + ", ".join(missing))

    def fetch_for(self, page_id: str) -> None:
        """``fetchFor`` (683-691)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            self.validate_input_for(page_id)
            call_page_method(self, name)

    # ---------------------------------------------------------- page fetches

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (427-447): a row per iso week, then the parent's participant and conditions.

        ``while (curDate < end)``: each row is ``Moment(curDate)`` to its
        ``endOf('isoWeek')``.
        """
        start_date = self._moment("start_date")
        end_date = self._moment("end_date")
        start = None if start_date is None else start_of_isoweek(start_date)
        end = None if end_date is None else end_of_isoweek(end_date)
        week_input = self.fetch_inputs()
        weekly: list[UOfKPageData] = []
        current = start
        while current is not None and end is not None and current < end:
            week_input = {**week_input, "startDate": current, "endDate": end_of_isoweek(current)}
            row = type(self)(week_input)
            weekly.append(row)
            row._fetch_week_row()
            current = add_days(current, 7)
        self.data_by_id["weekly"] = weekly
        self.fetch_participant()
        self.fetch_conditions()

    def _fetch_week_row(self) -> None:
        """``_fetchWeekRow`` (464-478)."""
        self.fetch_user_settings()
        self.fetch_goals()
        self.fetch_conditions()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_user_foods()
        self.fetch_user_stress()
        self.fetch_user_sleep()
        self.fetch_fitbit_sleep_sessions()
        self.fetch_sessions()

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

    def _fetch_info_page(self) -> None:
        """``_fetchInfoPage`` (449-458)."""
        self.fetch_participant()
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_user()
        self.fetch_coach()
        self.fetch_fitbit()

    def _fetch_daily_summary(self) -> None:
        """``_fetchDailySummary`` (485-503): a row per day of ``datesByDay``, then the parent's reads."""
        summary: list[UOfKPageData] = []
        for day_input in self._day_inputs():
            row = type(self)(day_input)
            summary.append(row)
            row._fetch_daily_summary_row()
        self.data_by_id["dailySummary"] = summary
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_goals()

    def _fetch_daily_summary_row(self) -> None:
        """``_fetchDailySummaryRow`` (511-522); the weights are read and never shown."""
        self.fetch_weights()
        self.fetch_user_foods()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_user_stress()
        self.fetch_user_sleep()
        self.fetch_fitbit_sleep_sessions()
        self.fetch_sessions()

    def _fetch_daily_nutrition(self) -> None:
        """``_fetchDailyNutrition`` (529-550): settings, the window's reads, then a chart row per day.

        The chart rows (``dailyNutritionChart``) are read and never shown.
        ``fetchUserFoods`` runs before ``fetchParticipant`` (frame's array
        order), so it takes the ``unix()`` branch.
        """
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_goals()
        self.fetch_user_foods()
        self.fetch_participant()
        self.fetch_weights()
        chart: list[UOfKPageData] = []
        for day_input in self._day_inputs():
            row = type(self)(day_input)
            chart.append(row)
            row._fetch_daily_nutrition_charts_daily_data()
        self.data_by_id["dailyNutritionChart"] = chart

    def _fetch_daily_nutrition_charts_daily_data(self) -> None:
        """``_fetchDailyNutritionChartsDailyData`` (552-557)."""
        self.fetch_user_foods()
        self.fetch_weights()

    def _fetch_daily_activity(self) -> None:
        """``_fetchDailyActivity`` (565-586): settings, the window's reads, then a chart row per day (never shown)."""
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_goals()
        self.fetch_fitbit_records()
        self.fetch_activities()
        chart: list[UOfKPageData] = []
        for day_input in self._day_inputs():
            row = type(self)(day_input)
            chart.append(row)
            row._fetch_daily_activity_charts_data()
        self.data_by_id["dailyActivityChart"] = chart

    def _fetch_daily_activity_charts_data(self) -> None:
        """``_fetchDailyActivityChartsData`` (588-593)."""
        self.fetch_fitbit_records()

    def _fetch_daily_sleep(self) -> None:
        """``_fetchDailySleep`` (595-618); its day loop builds no row (commented out in frame)."""
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_goals()
        self.fetch_fitbit_records()
        self.fetch_user_sleep()
        self.fetch_fitbit_sleep_sessions()

    def _fetch_daily_stress(self) -> None:
        """``_fetchDailyStress`` (628-645); its day loop builds no row."""
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_goals()
        self.fetch_user_stress()
        self.fetch_sessions()


# --------------------------------------------------------------------------- #
# UKPageView (ukPageView.js)
# --------------------------------------------------------------------------- #


class UOfKPageView(PageView):
    """``UKPageView`` (``ukPageView.js``)."""

    data: UOfKPageData

    page_ids: ClassVar[dict[str, str]] = {
        "weekly": "_generate_weekly",
        "dailySummary": "_generate_daily_summary",
        "dailyNutrition": "_generate_daily_nutrition",
        "dailyActivity": "_generate_daily_activity",
        "dailySleep": "_generate_daily_sleep",
        "dailyStress": "_generate_daily_stress",
        "info": "_generate_participant_info",
    }

    def generate_content(self, page_id: str) -> Any:
        """``generateContent`` (662-668)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            call_page_method(self, name)
        return self.content

    def _generate_weekly(self) -> list[Any]:
        """``_generateWeekly`` (27-33)."""
        self.content = [
            self.generate_participant_information_table(),
            self.generate_weekly_information_table(),
        ]
        return self.content

    def generate_participant_information_table(
        self, has_add_butt: bool = True, has_start_butt: bool = True
    ) -> dict[str, Any]:
        """``generateParticipantInformationTable`` (115-132).

        The Start Intervention button for group 0 (Assessment) or 3
        (Eligible); the Add Goal button is commented out in frame, so
        ``has_add_butt`` is unused.
        """
        data = self.data
        rows: list[Any] = []
        if has_start_butt and (js_strict_eq(data.group, 0) or js_strict_eq(data.group, 3)):
            rows.append(self.generate_start_intervention_button())
        rows.append(TableHeader(["Participant #", "Condition", "Incentive Earned"]))
        participant = data.field("participant")
        condition = data.condition
        earned = data.fetch_goal_for("incentive")
        rows.append(TableRow([js_prop(participant, "participantNumber"), condition, earned]))
        return Table("Participant Information", rows).generate_displayed()

    def generate_weekly_information_table(self) -> dict[str, Any]:
        """``generateWeeklyInformationTable`` (139-184): the columns follow the parent's group."""
        weekly = self.data.data_by_id["weekly"]
        appgroup = self.data.group
        if js_truthy(appgroup) and js_strict_eq(appgroup, 2):
            header = [
                "Week #",
                "Date Range",
                "Days Logged",
                "Low F&V",
                "High F&V",
                "MVPA",
                "MVPA Goal",
                "Inactive High %",
                "Inactive Low %",
            ]
        elif js_truthy(appgroup) and js_strict_eq(appgroup, 1):
            header = [
                "Week #",
                "Date Range",
                "Days Logged",
                "Shortest Sleep",
                "Longest Sleep",
                "Sleep Goal",
                "Total Relax. Ex.",
                "Avg Stress",
            ]
        else:
            header = ["Week #", "Date Range", "Days Logged"]
        rows: list[Any] = [TableHeader(header)]
        for datum in weekly:
            rows.append(self.generate_week_row_from(datum, appgroup))
        return Table("Weekly Breakdown", rows).generate_displayed()

    def generate_week_row_from(self, data: UOfKPageData, appgroup: Any) -> TableRow:
        """``generateWeekRowFrom`` (191-226): the week's row, linking its daily summary."""
        pid = js_prop(self.data.field("participant"), "couchId")
        start = format_moment(from_value(data.start_date), "YYYY-MM-DD")
        end = format_moment(from_value(data.end_date), "YYYY-MM-DD")
        page_id = self.data.daily_summary_page_id
        href = f"/pages/{page_id}?owner={js_string(pid)}&startDate={start}&endDate={end}"
        link = Link("dailySummary", "GET", href)
        displayed: list[Any] = [data.week, data.date_range(), data.days_logged]
        if appgroup is not MISSING:
            if js_strict_eq(appgroup, 2):
                displayed.extend(
                    [
                        data.lowfruit,
                        data.highfruit,
                        data.total_mvpa_minutes,
                        data.goal_minutes,
                        data.inactive_high,
                        data.inactive_low,
                    ]
                )
            elif js_strict_eq(appgroup, 1):
                displayed.extend(
                    [
                        data.lowsleep,
                        data.highsleep,
                        data.fetch_goal_for("sleep"),
                        data.total_manage,
                        data.avg_stress,
                    ]
                )
        return TableRow(displayed, [link])

    # ------------------------------------------------------------ daily pages

    def _generate_daily_summary(self) -> list[Any]:
        """``_generateDailySummary`` (35-45)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_SUMMARY))
        content.append(self.generate_daily_summary_table())
        self.content = content
        return self.content

    def _generate_daily_nutrition(self) -> list[Any]:
        """``_generateDailyNutrition`` (47-57)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_NUTRITION))
        content.append(self.generate_daily_nutrition_details_table())
        content.append(self.generate_daily_nutrition_meals_table())
        self.content = content
        return self.content

    def _generate_daily_activity(self) -> list[Any]:
        """``_generateDailyActivity`` (59-70)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_ACTIVITY))
        content.append(self.generate_daily_activity_details_table())
        content.append(self.generate_daily_activity_sessions_table())
        self.content = content
        return self.content

    def _generate_daily_sleep(self) -> list[Any]:
        """``_generateDailySleep`` (72-82)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_SLEEP))
        content.append(self.generate_daily_sleep_details_table())
        content.append(self.generate_daily_sleep_sessions_table())
        self.content = content
        return self.content

    def _generate_daily_stress(self) -> list[Any]:
        """``_generateDailyStress`` (85-97)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_STRESS))
        content.append(self.generate_daily_stress_details_table())
        content.append(self.generate_daily_stress_sessions_table())
        content.append(self.generate_daily_relax_ex_sessions_table())
        self.content = content
        return self.content

    def _generate_participant_info(self) -> list[Any]:
        """``_generateParticipantInfo`` (99-107): the base participant and Fitbit tables."""
        self.content = [self.generate_participant_info(), self.generate_fitbit_info()]
        return self.content

    def _titled(self, middle: str) -> str:
        """```Week ${week} <middle> (${dateRange()})```."""
        data = self.data
        return js_add(js_add(js_add(js_add(js_add("Week ", data.week), " "), middle), " ("), js_add(data.date_range(), ")"))

    # SUMMARY

    def generate_daily_summary_table(self) -> dict[str, Any]:
        """``generateDailySummaryTable`` (230-322): the columns follow the group, then the admin's groups.

        Neither CV (2) nor SS (1): an ``mbcAssessor`` admin also sees
        saturated fat; ``admin.isMemberOf`` throws with no admin.
        """
        data = self.data
        days = data.data_by_id["dailySummary"]
        rows: list[Any] = []
        group = data.group
        if js_strict_eq(group, 2):
            rows.append(TableHeader(["Date", "F&V", "MVPA", "Inactive Mins", "Inactive %"]))
            for datum in days:
                rows.append(
                    TableRow(
                        [
                            datum.formatted_start_date,
                            datum.totalfv_credit,
                            datum.total_mvpa_minutes,
                            datum.total_inactive_minutes,
                            "-",
                        ]
                    )
                )
        elif js_strict_eq(group, 1):
            rows.append(TableHeader(["Date", "Avg Sleep", "Sleep Goal", "Relax. Ex.", "Avg Stress Rating"]))
            for datum in days:
                rows.append(
                    TableRow(
                        [
                            datum.formatted_start_date,
                            datum.avgsleep,
                            datum.fetch_goal_for("sleep"),
                            datum.total_manage,
                            datum.avg_stress,
                        ]
                    )
                )
        elif _is_member_of(data.admin, "mbcAssessor"):
            rows.append(
                TableHeader(
                    ["Date", "F&V", "Calories", "Sat Fat Grams", "Fat Grams", "MVPA", "Avg Sleep", "Avg Stress Rating"]
                )
            )
            for datum in days:
                rows.append(
                    TableRow(
                        [
                            datum.formatted_start_date,
                            datum.totalfv_credit,
                            datum.totalcalories,
                            js_add(datum.totalsatfat, " g"),
                            js_add(datum.totalfat, " g"),
                            datum.total_mvpa_minutes,
                            datum.avgsleep,
                            datum.avg_stress,
                        ]
                    )
                )
        else:
            rows.append(TableHeader(["Date", "F&V", "Calories", "Fat Grams", "MVPA", "Avg Sleep", "Avg Stress Rating"]))
            for datum in days:
                rows.append(
                    TableRow(
                        [
                            datum.formatted_start_date,
                            datum.totalfv_credit,
                            datum.totalcalories,
                            js_add(datum.totalfat, " g"),
                            datum.total_mvpa_minutes,
                            datum.avgsleep,
                            datum.avg_stress,
                        ]
                    )
                )
        title = js_add(js_add("Week ", data.week), " - Day by Day Summary")
        return Table(title, rows).generate_displayed()

    # NUTRITION

    def generate_daily_nutrition_details_table(self) -> dict[str, Any]:
        """``generateDailyNutritionDetailsTable`` (329-345)."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["F&V Goal", "F&V Avg", "Log Avg"]),
            TableRow([data.fetch_goal_for("fv"), data.avgfruit, data.avg_food_logged]),
        ]
        return Table(self._titled("Details"), rows).generate_displayed()

    def generate_daily_nutrition_meals_table(self) -> dict[str, Any]:
        """``generateDailyNutritionMealsTable`` (350-387): ``No Food``, or a row per food.

        With a truthy ``participant.tz`` the day and time are
        ``Moment.unix(eatenAt).tz(tz)``; otherwise ``formatDate`` (local).
        """
        data = self.data
        foods = data.field("foods")
        rows: list[Any] = []
        if js_strict_eq(js_prop(foods, "length"), 0):
            rows.append(TableRow(["No Food", "", "", "", "", ""]))
        else:
            rows.append(TableHeader(["Day & Date", "Time", "Food", "Calories", "Fat Grams", "F&V"]))
            for food in js_list(foods):
                eaten_at = js_prop(food, "eatenAt")
                tz = participant_tz(data)
                if js_truthy(tz):
                    moment = in_zone(from_unix(eaten_at), tz)
                    eaten_date = format_moment(moment, "dddd L")
                    eaten_time = format_moment(moment, "hh:mm a")
                else:
                    eaten_date = data.format_date("dddd L", eaten_at)
                    eaten_time = data.format_date("hh:mm a", eaten_at)
                rows.append(
                    TableRow(
                        [
                            eaten_date,
                            eaten_time,
                            js_prop(food, "name"),
                            js_add(js_string(js_parse_int(js_prop(food, "calories"))), " cal"),
                            js_add(js_string(js_parse_int(js_prop(food, "fat"))), " g"),
                            js_prop(food, "fvCredit"),
                        ]
                    )
                )
        title = js_add(js_add("Week ", data.week), " Meals by Day")
        return Table(title, rows).generate_displayed()

    # ACTIVITY

    def generate_daily_activity_details_table(self) -> dict[str, Any]:
        """``generateDailyActivityDetailsTable`` (391-409)."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["MVPA Goal", "MVPA Total", "Inactive % Goals", "Inactive Avg"]),
            TableRow([data.goal_minutes, data.total_mvpa_minutes, data.inactive_percent_goals, data.inacvtive_average]),
        ]
        return Table(self._titled("Details"), rows).generate_displayed()

    def generate_daily_activity_sessions_table(self) -> dict[str, Any]:
        """``generateDailyActivitySessionsTable`` (414-458): the Fitbit rows, then the manual rows."""
        data = self.data
        rows: list[Any] = [TableHeader(["Date", "Inactive Mins", "MVPA Mins", "Active Mins", "Type"])]
        records = data.field("fitbit_records")
        activities = data.field("activities")
        if js_strict_eq(js_prop(records, "length"), 0):
            rows.append(TableRow(["No Fitbit Activity Data", "", "", "", ""]))
        else:
            for record in js_list(records):
                fairly = js_prop(record, "fairlyActiveMinutes")
                very = js_prop(record, "veryActiveMinutes")
                rows.append(
                    TableRow(
                        [
                            js_prop(record, "fitbitDate"),
                            js_prop(record, "sedentaryMinutes"),
                            js_add(fairly, very),
                            js_add(js_add(js_prop(record, "lightlyActiveMinutes"), fairly), very),
                            "Fitbit",
                        ]
                    )
                )
        if js_strict_eq(js_prop(activities, "length"), 0):
            rows.append(TableRow(["No Manual Activity Data", "", "", "", ""]))
        else:
            for activity in js_list(activities):
                rows.append(
                    TableRow(
                        [
                            data.format_date("YYYY-MM-DD", js_prop(activity, "date")),
                            "-",
                            js_prop(activity, "mvpa"),
                            "-",
                            "Manual",
                        ]
                    )
                )
        return Table(self._titled("Details"), rows).generate_displayed()

    # SLEEP

    def generate_daily_sleep_details_table(self) -> dict[str, Any]:
        """``generateDailySleepDetailsTable`` (462-479)."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["Sleep Goal", "Sleep Average"]),
            TableRow([data.fetch_goal_for("sleep"), data.avgsleep]),
        ]
        return Table(self._titled("Details"), rows).generate_displayed()

    def generate_daily_sleep_sessions_table(self) -> dict[str, Any]:
        """``generateDailySleepSessionsTable`` (481-532): manual rows in the participant's zone (UTC if none).

        A FitbitSleep's end is ``Moment(startTime).add(timeInBed,
        'minutes')``; any other type has no row. ``No Sleep Data`` has four
        cells under six headers.
        """
        data = self.data
        rows: list[Any] = [TableHeader(["Date", "Time", "Duration", "Mins Awake", "Mins To Sleep", "Type"])]
        sleeps = data.combined_sleep
        if len(sleeps) == 0:
            rows.append(TableRow(["No Sleep Data", "", "", ""]))
        else:
            for sleep in sleeps:
                kind = js_prop(sleep, "type")
                if js_strict_eq(kind, "UserSleep"):
                    tz = participant_tz(data)
                    zone = tz if js_truthy(tz) else "UTC"
                    in_bed = js_prop(sleep, "inBedTime")
                    out_of_bed = js_prop(sleep, "outOfBedTime")
                    start = js_add(format_moment(in_zone(from_unix(in_bed, utc=True), zone), "hh:mm a"), " - ")
                    end = format_moment(in_zone(from_unix(out_of_bed, utc=True), zone), "hh:mm a")
                    diff = js_div(js_sub(out_of_bed, in_bed), 60)
                    rows.append(
                        TableRow(
                            [
                                js_prop(sleep, "sleepDate"),
                                js_add(start, end),
                                data.mins_to_string(diff),
                                data.mins_to_string(js_prop(sleep, "minutesAwoken")),
                                data.mins_to_string(js_prop(sleep, "minutesToSleep")),
                                "Manual",
                            ]
                        )
                    )
                elif js_strict_eq(kind, "FitbitSleep"):
                    start_time = js_prop(sleep, "startTime")
                    start = js_add(data.format_time("hh:mm a", start_time), " - ")
                    end = format_moment(
                        _add_minutes(from_value(start_time), js_prop(sleep, "timeInBed")), "hh:mm a"
                    )
                    rows.append(
                        TableRow(
                            [
                                js_prop(sleep, "dateOfSleep"),
                                js_add(start, end),
                                data.mins_to_string(js_prop(sleep, "minutesAsleep")),
                                data.mins_to_string(js_prop(sleep, "minutesAwake")),
                                data.mins_to_string(js_prop(sleep, "minutesToFallAsleep")),
                                "Fitbit",
                            ]
                        )
                    )
        return Table(self._titled("Sessions"), rows).generate_displayed()

    # STRESS

    def generate_daily_stress_details_table(self) -> dict[str, Any]:
        """``generateDailyStressDetailsTable`` (535-554)."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["Relax. Ex. Goal", "Stress Goal", "Min Stress", "Max Stress", "Avg Stress"]),
            TableRow(
                [
                    data.fetch_goal_for("relaxation"),
                    data.fetch_goal_for("stress"),
                    data.min_stress,
                    data.max_stress,
                    data.avg_stress,
                ]
            ),
        ]
        return Table(self._titled("Details"), rows).generate_displayed()

    def generate_daily_stress_sessions_table(self) -> dict[str, Any]:
        """``generateDailyStressSessionsTable`` (556-578): a row per rating, ``LT`` of ``createdAt`` (local)."""
        data = self.data
        rows: list[Any] = [TableHeader(["Date", "Time", "Rating"])]
        stress = data.field("user_stress")
        if js_strict_eq(js_prop(stress, "length"), 0):
            rows.append(TableRow(["No Stress Data", "", "", ""]))
        else:
            for record in js_list(stress):
                rows.append(
                    TableRow(
                        [
                            js_prop(record, "stressDate"),
                            data.format_date("LT", js_prop(record, "createdAt")),
                            js_prop(record, "rating"),
                        ]
                    )
                )
        return Table(self._titled("Session Ratings"), rows).generate_displayed()

    def generate_daily_relax_ex_sessions_table(self) -> dict[str, Any]:
        """``generateDailyRelaxExSessionsTable`` (580-619): the sessions holding a ``sessionType`` key.

        Types 0, 1 and 2 are Relax, Meditate and Imagine; any other is ``-``.
        With sessions but none typed, the table has its header only.
        """
        data = self.data
        rows: list[Any] = [TableHeader(["Date & Time", "Name", "Duration"])]
        sessions = data.field("sessions")
        if js_strict_eq(js_prop(sessions, "length"), 0):
            rows.append(TableRow(["No Stress Managment Data", "", "", ""]))
        else:
            for session in js_list(sessions):
                if _has_key(session, "sessionType"):
                    kind = js_prop(session, "sessionType")
                    name = next((label for value, label in _SESSION_TYPES if js_strict_eq(kind, value)), "-")
                    rows.append(
                        TableRow(
                            [
                                data.format_date("LT", js_div(js_prop(session, "timeStartInMS"), 1000)),
                                name,
                                data.convert_to_duration(js_div(js_prop(session, "durationInMS"), 1000)),
                            ]
                        )
                    )
        return Table(self._titled("All Sessions"), rows).generate_displayed()

    def generate_tabbed_controls(self, current: str) -> list[dict[str, Any]]:
        """``generateTabbedControls`` (656-659) over uOfK's ``DailyControl`` (676-754)."""
        data = self.data
        tabs = (
            (_SUMMARY, data.daily_summary_page_id),
            (_NUTRITION, data.daily_nutrition_page_id),
            (_ACTIVITY, data.daily_activity_page_id),
            (_SLEEP, data.daily_sleep_page_id),
            (_STRESS, data.daily_stress_page_id),
        )
        return daily_controls(data, current, tabs)

    def generate_start_intervention_button(self) -> Button:
        """``generateStartInterventionButton`` (633-637): links ``startIntervention``."""
        return Button("Start Intervention", [Link("startIntervention", "GET", "startIntervention")])


class UOfKPageController(PageController):
    """``UKPageController`` (``ukPageController.js``)."""

    namespace = "uk"
    rel_href = "/rels/uOfK/rel"
    page_data_cls = UOfKPageData
    page_view_cls = UOfKPageView
