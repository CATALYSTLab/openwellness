"""frame's base ``PageData`` (R3, 11-12).

Frame: ``api/server/models/pages/pageData.js`` (890 lines, frame ``api`` @
``59dc146``). A PageData is built from the route's input (constructor
36-47), fetches what one page id needs in ``fetchFor(pageId)``, and offers
the getters and helpers the study PageViews read.

The base class has no page ids (``this.pageIDs = {}``, line 46) and its
``fetchFor`` fetches nothing (402-404), so a study with no controller
renders the base PageView's empty content for every page id.

Ported here (datastore-free, used by the study controllers):

* constructor 42-47; ``fetchFor`` 402-404; ``fetchGoalFor`` 411-427;
  ``fetchInputs`` 433-438; ``_validateInputFor`` 446-447;
* getters 49-394: ``coachLastFirstName``, ``fitbitStatus``,
  ``googleDataReceived``, ``googleFitbitStatus``, ``combinedActivity``,
  ``combinedSleep``, ``datesByDay``, the step and MVPA sums, the goal
  getters, ``isFitbitConnected``/``MissingPermissions``/``Valid``,
  ``latestCondition``, ``latestGoal``, ``latestWeight``,
  ``earliestWeight``, ``participantNum``, ``startWeight``, ``week``;
* helpers 454-500: ``dateRange``, ``formatDate``, ``formatTime``,
  ``militaryToStandardTime``, ``roundIfDecimal``.

The datastore readers (505-888), which only the study controllers call,
are all ported (WINDOWS #13), as ``fetch_actigraph_records`` and so on:

* 11-19, the 13 that read Couchbase views or the UserSettings statement,
  with the model reads in :mod:`.model_views` and :mod:`.couch`:
  ``fetchActigraphRecords``, ``fetchSleepSessions``, ``fetchUserSleep``,
  ``fetchFitbitSleepSessions``, ``fetchProcessedSleep``, ``fetchActivities``,
  ``fetchConditions``, ``fetchDailyStates``, ``fetchFitbitRecords``,
  ``fetchGoals``, ``fetchUserFoods``, ``fetchUserStress`` and
  ``fetchUserSettings``. ``fetchSleepSessions`` and ``fetchProcessedSleep``
  have one caller, ``cpap/cpPageData.js`` (cpap is accept-base under D-26);
  they are ported so a "port cpap" decision needs no reader work.
* 11-20, the 6 that run N1QL statements, with the model reads and their
  ``N1QL_*`` constants in :mod:`.model_queries`: ``fetchSessions``,
  ``fetchSessionByType``, ``fetchFitbitHeartRecords``, ``fetchFitbitSleep``,
  ``fetchSurveyResults`` and ``fetchWeights``; and the 5 that read Mongo,
  with the model reads in :mod:`.model_mongo`: ``fetchParticipant``,
  ``fetchUser``, ``fetchCoach``, ``fetchFitbit`` (the Google Health snapshot
  only: the legacy Fitbit record is never read and Fitbit is never called)
  and ``fetchParticipantsPaged``.

frame starts a study's reads together (``Promise.all``); a study PageData
here calls them in turn. Every reader only reads, so a failed page stores
nothing, and the step a failure names is the first failing read in code
order.

Conventions. frame sets the fetched fields on the instance (``this.fitbit``,
``this.goals``...); here they are snake-case attributes a subclass sets
(``fitbit``, ``goals``, ``fitbit_records``, ``user_sleep``,
``fitbit_sleep_sessions``, ``start_date``...), each absent until fetched.
Documents stay dicts with frame's field names. ``fitbit`` is ``None`` when
frame's is ``undefined`` (frame never stores ``null`` there). A property
JavaScript reads as ``undefined`` is ``MISSING``; reading a property of
``null``/``undefined`` raises ``TypeError``, as JavaScript does (a page error,
D-12). ``start_date``/``end_date`` are aware datetimes standing for frame's
Moments, in their own zone. JavaScript's ``+`` is :func:`..summary.js_add`.
"""

from __future__ import annotations

import functools
import math
import re
from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, ClassVar, Final

from ....event_handlers.hapi import js_length, js_string
from ...shared.joi import MISSING
from ..summary import frame_zone, js_add
from .components import js_truthy
from .moment import (
    add_days,
    format_moment,
    from_unix,
    from_value,
    js_to_number,
    parse_utc_ymdhms,
)

__all__ = ["JsObject", "PageData", "js_keys", "js_parse_int", "js_prop", "to_fixed"]

_NOT_FOUND: Final = object()
_ARRAY_INDEX: Final = re.compile(r"0|[1-9]\d*")
_JS_WS: Final = " \t\n\v\f\r                 　﻿"


class JsObject(dict[str, Any]):
    """A frame model instance whose class defines getters.

    The dict holds the own properties (what ``JSON.stringify`` and ``{...o}``
    see); :attr:`js_getters` are the class's getters, which :func:`js_prop`
    reads as JavaScript reads ``o.name`` through the prototype.
    """

    js_getters: ClassVar[Mapping[str, Callable[[JsObject], Any]]] = {}


def js_prop(value: Any, key: str) -> Any:
    """``value[key]``: ``TypeError`` on null/undefined, ``MISSING`` when absent."""
    if value is None or value is MISSING:
        raise TypeError(f"Cannot read properties of {js_string(value)} (reading '{key}')")
    if isinstance(value, dict):
        if isinstance(value, JsObject) and key not in value and key in value.js_getters:
            return value.js_getters[key](value)
        return value.get(key, MISSING)
    if key == "length" and isinstance(value, (str, list, tuple)):
        return len(value)
    return MISSING


def js_keys(obj: dict[str, Any]) -> list[str]:
    """``Object.keys``: array-index keys ascending, then the rest in insertion order."""
    keys = [str(k) for k in obj]
    index = sorted(
        (k for k in keys if _ARRAY_INDEX.fullmatch(k) and int(k) < 2**32 - 1), key=int
    )
    return index + [k for k in keys if k not in set(index)]


def js_parse_int(value: Any) -> int | float:
    """``parseInt(value)`` (no radix): leading integer, ``0x`` hex, else NaN."""
    text = js_add("", value).lstrip(_JS_WS)
    sign = 1
    if text[:1] in "+-" and text:
        sign = -1 if text[0] == "-" else 1
        text = text[1:]
    base, digits = 10, "0123456789"
    if text[:2].lower() == "0x":
        base, digits, text = 16, "0123456789abcdef", text[2:]
    run = ""
    for char in text:
        if char.lower() not in digits:
            break
        run += char
    if not run:
        return math.nan
    return sign * int(run, base)


def to_fixed(value: float, digits: int) -> str:
    """``Number.prototype.toFixed(digits)`` on the exact double, ties away from zero."""
    if math.isnan(value):
        return "NaN"
    if abs(value) >= 1e21 or math.isinf(value):
        return js_string(value)
    quantum = Decimal(1).scaleb(-digits)
    rounded = Decimal(value).quantize(quantum, rounding=ROUND_HALF_UP)
    text = f"{abs(rounded):.{digits}f}"
    return ("-" if value < 0 else "") + text


def _js_compare(a: dict[str, Any], b: dict[str, Any]) -> int:
    """``(a, b) => a.sortDate - b.sortDate`` as Array.prototype.sort reads it."""
    diff = a["sortDate"] - b["sortDate"]
    if math.isnan(diff) or diff == 0:
        return 0
    return -1 if diff < 0 else 1


def _date_time_value(value: Any) -> float:
    """``new Date(value).getTime()`` for a number or an ISO 8601 string, else NaN.

    A date-only ISO string is UTC midnight; a date-time without an offset is
    local, as ECMAScript's Date parse reads them. Other strings (V8's
    implementation-specific fallbacks) read as NaN here.
    """
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if not isinstance(value, str):
        return math.nan
    text = value.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            parsed = datetime.fromisoformat(text + "T00:00:00+00:00")
        else:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=frame_zone())
    except ValueError:
        return math.nan
    return float(math.trunc(parsed.timestamp() * 1000))


class PageData:
    """``PageData``: what a page needs, fetched for one page id."""

    # The fields frame's readers set (505-888), declared only: each stays
    # unset (``field()`` reads ``MISSING``) until a fetch assigns it.
    owner: Any
    start_date: Any
    end_date: Any
    participant: Any
    user: Any
    coach: Any
    settings: Any
    fitbit: Any
    fitbit_records: Any
    fitbit_heart_records: Any
    fitbit_sleep: Any
    fitbit_sleep_sessions: Any
    activities: Any
    user_sleep: Any
    user_stress: Any
    foods: Any
    goals: Any
    conditions: Any
    weights: Any
    sessions: Any
    sessions_by_type: Any
    survey_results: Any
    daily_states: Any
    a_records: Any
    participants_page: Any
    # Set only by the CPAP readers (cpap/cpPageData.js is their one caller).
    s_sessions: Any
    processed_sleep_docs: Any
    # The inputs ``fetchParticipantsPaged`` reads (``this.limit``...), set by
    # the study PageData that calls it; each reads ``MISSING`` when unset.
    limit: Any
    page: Any
    sort: Any
    order: Any
    assigned_coach_id: Any
    participant_number: Any
    exclude_inactive: Any
    in_participant_group: Any

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        page_input = page_input if page_input is not None else {}
        self.study_id = page_input.get("studyId", MISSING)
        self.cb_admin = page_input.get("cbAdmin", MISSING)
        self.admin = page_input.get("admin", MISSING)
        self.page_ids: dict[str, Any] = {}

    def field(self, name: str) -> Any:
        """``this.<field>``: ``MISSING`` until a fetch sets it."""
        return getattr(self, name, MISSING)

    # ----------------------------------------------------------------- getters

    @property
    def coach_last_first_name(self) -> Any:
        """``coachLastFirstName`` (49-55)."""
        coach = self.field("coach")
        if js_truthy(coach):
            name = js_prop(coach, "name")
            return js_add(js_add(js_add("", js_prop(name, "last")), ", "), js_prop(name, "first"))
        return "Unknown"

    @property
    def fitbit_status(self) -> Any:
        """``fitbitStatus`` (57-83)."""
        status: Any = ""
        valid = self.is_fitbit_valid
        validity = True if valid is None else valid
        if validity is True:
            fitbit = self.field("fitbit")
            if js_prop(fitbit, "provider") == "googleHealth":
                return self.google_fitbit_status
            subscription = js_prop(fitbit, "subscriptionId")
            if not js_truthy(subscription) or subscription is None:
                return "Invalid Sub. Id"
            devices = js_prop(fitbit, "devices")
            count = js_prop(devices, "length")
            if isinstance(count, int) and count > 1:
                return "More than one device connected"
            else:
                error = js_prop(devices, "error")
                if js_truthy(error):
                    status = js_prop(error, "status")
                else:
                    if not isinstance(devices, list):
                        raise TypeError("fitbit.devices.forEach is not a function")
                    for device in devices:
                        synced = format_moment(
                            parse_utc_ymdhms(js_prop(device, "lastSyncTime")), "MMM Do LT"
                        )
                        status = js_add(js_add(js_prop(device, "deviceVersion"), " synced "), synced)
        else:
            status = validity
        return status

    @property
    def google_data_received(self) -> str | None:
        """``googleDataReceived`` (89-92): ``lastSyncAt`` as local ``MMM Do LT``."""
        last = js_prop(self.field("fitbit"), "lastSyncAt")
        if last is None or last is MISSING:
            return None
        return format_moment(from_unix(last), "MMM Do LT")

    @property
    def google_fitbit_status(self) -> str:
        """``googleFitbitStatus`` (99-103)."""
        received = self.google_data_received
        if received is None:
            return "Google Health"
        return "Data received " + received + " (Google Health)"

    @property
    def combined_activity(self) -> list[dict[str, Any]]:
        """``combinedActivity`` (109-131): records and activities by ``sortDate``."""
        combined: list[dict[str, Any]] = []
        for record in self.field("fitbit_records"):
            combined.append(
                {**record, "sortDate": _date_time_value(js_prop(record, "fitbitDate"))}
            )
        for activity in self.field("activities"):
            combined.append(
                {**activity, "sortDate": js_to_number(js_prop(activity, "date")) * 1000}
            )
        combined.sort(key=functools.cmp_to_key(_js_compare))
        return combined

    @property
    def combined_sleep(self) -> list[Any]:
        """``combinedSleep`` (137-166): grouped by date key, keys in string order."""
        by_date: dict[str, list[Any]] = {}
        for sleep in self.field("user_sleep"):
            by_date.setdefault(js_add("", js_prop(sleep, "sleepDate")), []).append(sleep)
        for session in self.field("fitbit_sleep_sessions"):
            by_date.setdefault(js_add("", js_prop(session, "dateOfSleep")), []).append(session)
        combined: list[Any] = []
        for key in sorted(by_date, key=lambda k: k.encode("utf-16-be", "surrogatepass")):
            combined.extend(by_date[key])
        return combined

    @property
    def dates_by_day(self) -> list[str]:
        """``datesByDay`` (172-181): each ``YYYY-MM-DD`` from start to end."""
        current = from_value(self.field("start_date"))
        end = from_value(self.field("end_date"))
        dates: list[str] = []
        if current is None or end is None:
            return dates
        while current <= end:
            dates.append(format_moment(current, "YYYY-MM-DD"))
            current = add_days(current, 1)
        return dates

    @property
    def fitbit_steps(self) -> Any:
        """``fitbitSteps`` (183-189)."""
        total: Any = 0
        for record in self.field("fitbit_records"):
            total = js_add(total, js_prop(record, "steps"))
        return total

    @property
    def manual_steps(self) -> Any:
        """``manualSteps`` (191-200)."""
        steps: Any = 0
        activities = self.field("activities")
        values = list(activities.values()) if isinstance(activities, dict) else list(activities)
        for record in values:
            if record is not None:
                steps = js_add(steps, js_prop(record, "steps"))
        return steps

    @property
    def total_steps(self) -> Any:
        """``totalSteps`` (202-204)."""
        return js_add(self.fitbit_steps, self.manual_steps)

    @property
    def fitbit_mvpa_minutes(self) -> Any:
        """``fitbitMVPAMinutes`` (206-210)."""
        total: Any = 0
        for record in self.field("fitbit_records"):
            minutes = js_add(js_prop(record, "fairlyActiveMinutes"), js_prop(record, "veryActiveMinutes"))
            total = js_add(total, minutes)
        return total

    @property
    def manual_mvpa_minutes(self) -> Any:
        """``manualMVPAMinutes`` (212-216): MET of 3 or more."""
        total: Any = 0
        for record in self.field("activities"):
            met = js_prop(record, "met")
            if met is not None and met is not MISSING and js_to_number(met) >= 3:
                total = js_add(total, js_prop(record, "mvpa"))
        return total

    @property
    def total_mvpa_minutes(self) -> Any:
        """``totalMVPAMinutes`` (221-223)."""
        return js_add(self.fitbit_mvpa_minutes, self.manual_mvpa_minutes)

    def _goal_field(self, field: str) -> Any:
        goal = self.latest_goal
        if js_truthy(goal) and js_truthy(js_prop(goal, field)):
            return js_prop(goal, field)
        return 0

    @property
    def goal_calories(self) -> Any:
        """``goalCalories`` (225-231)."""
        return self._goal_field("calories")

    @property
    def goal_fat(self) -> Any:
        """``goalFat`` (233-239)."""
        return self._goal_field("fat")

    @property
    def goal_minutes(self) -> int | float:
        """``goalMinutes`` (241-247): ``parseInt(goal.activity)``, else -1."""
        goal = self.latest_goal
        if js_truthy(goal):
            return js_parse_int(js_prop(goal, "activity"))
        return -1

    @property
    def goal_protein(self) -> Any:
        """``goalProtein`` (249-255)."""
        return self._goal_field("protein")

    @property
    def goal_weight(self) -> Any:
        """``goalWeight`` (257-263)."""
        return self._goal_field("weight")

    @property
    def goal_steps(self) -> Any:
        """``goalSteps`` (265-271)."""
        return self._goal_field("steps")

    @property
    def is_fitbit_connected(self) -> bool:
        """``isFitbitConnected`` (277-279): a ``fitbit`` was found."""
        fitbit = self.field("fitbit")
        return fitbit is not None and fitbit is not MISSING

    @property
    def is_fitbit_missing_permissions(self) -> Any:
        """``isFitbitMissingPermissions`` (286-298)."""
        if not self.is_fitbit_connected:
            return "No Fitbit credentials"
        fitbit = self.field("fitbit")
        scopes = js_prop(fitbit, "missingScopes")
        if js_prop(fitbit, "provider") == "googleHealth":
            return js_add("Missing Google Health scopes: ", scopes) if js_truthy(scopes) else None
        if scopes is not None:
            length = js_length(scopes) if scopes is not MISSING else js_prop(scopes, "length")
            if isinstance(length, int) and not isinstance(length, bool) and length > 0:
                return js_add("Missing Fitbit scopes: ", scopes)
        return None

    @property
    def is_fitbit_valid(self) -> Any:
        """``isFitbitValid`` (305-317): ``None`` when valid, else the reason."""
        if not self.is_fitbit_connected:
            return "No Fitbit credentials"
        reason = js_prop(self.field("fitbit"), "googleHealthReason")
        if js_truthy(reason):
            return reason
        missing = self.is_fitbit_missing_permissions
        if js_truthy(missing):
            return missing
        return None

    @property
    def latest_condition(self) -> Any:
        """``latestCondition`` (319-324)."""
        conditions = self.field("conditions")
        if js_truthy(conditions) and len(conditions) > 0:
            return conditions[-1]
        return None

    @property
    def latest_goal(self) -> Any:
        """``latestGoal`` (335-352): last of an array, last key of an object."""
        goals = self.field("goals")
        if not js_truthy(goals):
            return None
        if isinstance(goals, list):
            return goals[-1] if goals else None
        if isinstance(goals, dict):
            keys = js_keys(goals)
            return goals[keys[-1]] if keys else None
        return None

    @property
    def latest_weight(self) -> Any:
        """``latestWeight`` (354-359)."""
        weights = self.field("weights")
        if js_truthy(weights) and len(weights) > 0:
            return weights[-1]
        return -1

    @property
    def earliest_weight(self) -> Any:
        """``earliestWeight`` (361-366): ``undefined`` when there is none."""
        weights = self.field("weights")
        if js_truthy(weights) and len(weights) > 0:
            return weights[0]
        return None

    @property
    def participant_num(self) -> Any:
        """``participantNum`` (368-373)."""
        participant = self.field("participant")
        if js_truthy(participant):
            return js_prop(participant, "participantNumber")
        return ""

    @property
    def start_weight(self) -> Any:
        """``startWeight`` (375-380)."""
        participant = self.field("participant")
        if js_truthy(participant) and js_truthy(js_prop(participant, "startWeight")):
            return js_prop(participant, "startWeight")
        return -1

    @property
    def week(self) -> Any:
        """``week`` (386-394): the first condition's week, else ``'no condition'``."""
        conditions = self.field("conditions")
        first = conditions[0] if isinstance(conditions, list) and conditions else MISSING
        if first is not MISSING:
            if not isinstance(first, dict):
                raise TypeError("Cannot use 'in' operator to search for 'week'")
            if "week" in first:
                return first["week"]
        return "no condition"

    # ---------------------------------------------------------------- methods

    def fetch_for(self, page_id: str) -> None:
        """``fetchFor``: the base fetches nothing (402-404)."""

    def fetch_goal_for(self, metric: Any) -> Any:
        """``fetchGoalFor`` (411-427)."""
        getters = {
            "calories": "goal_calories",
            "fat": "goal_fat",
            "protein": "goal_protein",
            "weight": "goal_weight",
            "steps": "goal_steps",
        }
        name = getters.get(metric) if isinstance(metric, str) else None
        return getattr(self, name) if name is not None else None

    def fetch_inputs(self) -> dict[str, Any]:
        """``fetchInputs`` (433-438): the inputs a child PageData is built from."""
        return {"studyId": self.study_id, "cbAdmin": self.cb_admin}

    def validate_input_for(self, page_id: str) -> None:
        """``_validateInputFor``: the base accepts any input (446-447)."""

    def date_range(self, fmt: str = "M/D/YYYY") -> str:
        """``dateRange`` (454-461): first and last of ``datesByDay``, local."""
        dates = self.dates_by_day
        first = from_value(dates[0] if dates else MISSING)
        last = from_value(dates[-1] if dates else MISSING)
        return f"{format_moment(first, fmt)} - {format_moment(last, fmt)}"

    def format_date(self, fmt: str, date: Any) -> str:
        """``formatDate`` (463-465): ``Moment.unix(date).format(fmt)``."""
        return format_moment(from_unix(date), fmt)

    def format_time(self, fmt: str, time: Any) -> str:
        """``formatTime`` (467-469): ``Moment(time).format(fmt)``."""
        return format_moment(from_value(time), fmt)

    def military_to_standard_time(self, military_time: str) -> str:
        """``militaryToStandardTime`` (471-490): ``'13:05'`` to ``'01:05 PM'``."""
        parts = military_time.split(":")
        if len(parts) < 2:
            raise TypeError("Cannot read properties of undefined (reading 'padStart')")
        hour = js_parse_int(parts[0])
        ampm = "PM" if not math.isnan(hour) and hour >= 12 else "AM"
        shown = 12 if math.isnan(hour) or hour % 12 == 0 else int(math.fmod(hour, 12))
        return f"{js_string(shown).rjust(2, '0')}:{parts[1].rjust(2, '0')} {ampm}"

    def round_if_decimal(self, num: Any) -> Any:
        """``roundIfDecimal`` (492-500): ``toFixed(2)`` when ``num % 1 !== 0``."""
        number = js_to_number(num)
        if math.isnan(number) or math.isinf(number) or math.fmod(number, 1) != 0:
            if isinstance(num, str) or not isinstance(num, (int, float)):
                raise TypeError("num.toFixed is not a function")
            return to_fixed(float(num), 2)
        return num

    # ----------------------------------------------------------------- readers
    #
    # frame's readers are async and a study PageData awaits them; here they
    # are plain methods (the route runs the page in a worker thread). Each
    # reads ``self.cb_admin`` (the route's CompatDeps) and imports
    # ``model_views``, ``model_queries``, ``model_mongo`` or ``couch`` inside
    # the method: each imports ``js_prop`` from this module, so a
    # module-level import is a cycle.

    def _moment(self, name: str) -> datetime | None:
        """``this.<name>`` as a Moment: ``TypeError`` when it was never set.

        ``None`` is an invalid Moment (``.unix()`` is NaN, ``.format()`` is
        ``'Invalid date'``).
        """
        value = self.field(name)
        if value is MISSING:
            raise TypeError(f"Cannot read properties of undefined (reading '{name}')")
        if value is not None and not isinstance(value, datetime):
            raise TypeError(f"this.{name} is not a Moment")
        return value

    def _unix(self, name: str) -> int | float:
        """``this.<name>.unix()``."""
        from .couch import unix_or_nan

        return unix_or_nan(self._moment(name))

    def _ymd(self, name: str) -> str:
        """``this.<name>.format('YYYY-MM-DD')``."""
        return format_moment(self._moment(name), "YYYY-MM-DD")

    def fetch_actigraph_records(self) -> Any:
        """``fetchActigraphRecords`` (505-512): ``ActigraphRecord.fetchBetween`` over unix bounds."""
        from . import model_views

        start = self._unix("start_date")
        end = self._unix("end_date")
        self.a_records = model_views.actigraph_between(self.cb_admin, self.field("owner"), start, end)
        return self.a_records

    def fetch_sleep_sessions(self) -> Any:
        """``fetchSleepSessions`` (519-526): ``CpapSession.doViewQuery`` over unix bounds.

        Only ``cpap/cpPageData.js`` calls it (cpap is accept-base, D-26).
        """
        from . import model_views

        start = self._unix("start_date")
        end = self._unix("end_date")
        self.s_sessions = model_views.cpap_sessions_between(self.cb_admin, self.field("owner"), start, end)
        return self.s_sessions

    def fetch_fitbit_sleep_sessions(self) -> Any:
        """``fetchFitbitSleepSessions`` (587-592): ``FitbitSleep.fetchFitbitSleepSessions`` over local dates."""
        from . import model_views

        start = self._ymd("start_date")
        end = self._ymd("end_date")
        self.fitbit_sleep_sessions = model_views.fitbit_sleep_sessions_between(
            self.cb_admin, self.field("owner"), start, end
        )
        return self.fitbit_sleep_sessions

    def fetch_processed_sleep(self) -> Any:
        """``fetchProcessedSleep`` (599-606): ``processedSleep.doViewQuery`` over unix bounds.

        Only ``cpap/cpPageData.js`` calls it (cpap is accept-base, D-26).
        """
        from . import model_views

        start = self._unix("start_date")
        end = self._unix("end_date")
        self.processed_sleep_docs = model_views.processed_sleep_between(
            self.cb_admin, self.field("owner"), start, end
        )
        return self.processed_sleep_docs

    def fetch_activities(self, start: Any = None, end: Any = None) -> Any:
        """``fetchActivities`` (614-618): ``PhysicalActivity.fetchAll``; bounds default to the unix window.

        ``None`` stands for an omitted (``undefined``) argument.
        """
        from . import model_views

        if start is None:
            start = self._unix("start_date")
        if end is None:
            end = self._unix("end_date")
        self.activities = model_views.physical_activities_all(self.cb_admin, self.field("owner"), start, end)
        return self.activities

    def fetch_daily_states(self) -> Any:
        """``fetchDailyStates`` (654-661): ``DailyState.fetchBetween`` over local dates."""
        from . import model_views

        start = self._ymd("start_date")
        end = self._ymd("end_date")
        self.daily_states = model_views.daily_states_between(self.cb_admin, self.field("owner"), start, end)
        return self.daily_states

    def fetch_fitbit_records(self, start: Any = None, end: Any = None) -> Any:
        """``fetchFitbitRecords`` (668-671): ``FitbitRecord.fetchBetween``; dates default to the window's.

        ``None`` stands for an omitted (``undefined``) argument.
        """
        from . import model_views

        if start is None:
            start = self._ymd("start_date")
        if end is None:
            end = self._ymd("end_date")
        self.fitbit_records = model_views.fitbit_records_between(self.cb_admin, self.field("owner"), start, end)
        return self.fitbit_records

    def fetch_user_sleep(self) -> Any:
        """``fetchUserSleep`` (532-538): ``UserSleep.fetchSleep`` over local dates."""
        from . import model_views

        start = self._ymd("start_date")
        end = self._ymd("end_date")
        self.user_sleep = model_views.user_sleep_between(self.cb_admin, self.field("owner"), start, end)
        return self.user_sleep

    def fetch_conditions(self) -> Any:
        """``fetchConditions`` (637-648): the weekly conditions of the window.

        Reads the settings first only when ``this.settings`` is falsy; with no
        UserSettings, ``this.settings.startDate`` throws ``TypeError``.
        """
        from . import couch

        if not js_truthy(self.field("settings")):
            self.fetch_user_settings()
        int_start = js_prop(self.field("settings"), "startDate")
        data_start = self._unix("start_date")
        data_end = self._unix("end_date")
        start_week = couch.calculate_week_number(int_start, data_start)
        end_week = couch.calculate_week_number(int_start, data_end)
        self.conditions = couch.conditions_by_week(
            self.cb_admin, self.field("owner"), start_week, end_week
        )
        return self.conditions

    def fetch_goals(self) -> Any:
        """``fetchGoals`` (691-698): ``Goal.fetchObjectForParticipant`` over unix bounds."""
        from . import model_views

        start = self._unix("start_date")
        end = self._unix("end_date")
        self.goals = model_views.goals_by_start_date(self.cb_admin, self.field("owner"), start, end)
        return self.goals

    def fetch_user_foods(self, start: Any = None, end: Any = None) -> Any:
        """``fetchUserFoods`` (819-823): ``UserFood.fetchFood``; bounds default to the unix window.

        ``None`` stands for an omitted (``undefined``) argument, which takes
        frame's default.
        """
        from . import model_views

        if start is None:
            start = self._unix("start_date")
        if end is None:
            end = self._unix("end_date")
        self.foods = model_views.user_foods_between(self.cb_admin, self.field("owner"), start, end)
        return self.foods

    def fetch_user_stress(self) -> Any:
        """``fetchUserStress`` (829-835): ``UserStress.fetchStress`` over local dates."""
        from . import model_views

        start = self._ymd("start_date")
        end = self._ymd("end_date")
        self.user_stress = model_views.user_stress_between(self.cb_admin, self.field("owner"), start, end)
        return self.user_stress

    def fetch_user_settings(self) -> Any:
        """``fetchUserSettings`` (841-847): ``UserSettings.fetchLatest(owner)[bucket]``.

        ``fetchLatest`` (``user-settings.js`` 126-141) resolves the newest row,
        or ``{}`` when there is none, whose ``[bucket]`` is ``undefined``.
        frame concatenates ``owner`` into the statement, so an unset owner
        reads as the string ``'undefined'``; here it is bound as that string.
        """
        from . import couch

        deps = self.cb_admin
        rows = couch.user_settings(deps, couch.js_string_key(self.field("owner")))
        latest = rows[0] if rows and js_truthy(rows[0]) else {}
        self.settings = js_prop(latest, couch.keyspace_of(deps))
        return self.settings

    def fetch_participant(self) -> Any:
        """``fetchParticipant`` (703-706): ``Participant.findById(new ObjectID(owner))``.

        The mongoose document with its schema defaults, or ``None`` when no
        participant matches; an owner the cast refuses raises.
        """
        from . import model_mongo

        self.participant = model_mongo.participant_by_id(self.cb_admin, self.field("owner"))
        return self.participant

    def fetch_sessions(self) -> Any:
        """``fetchSessions`` (853-858): ``Session.fetchSessions`` over unix bounds."""
        from . import model_queries

        start = self._unix("start_date")
        end = self._unix("end_date")
        self.sessions = model_queries.sessions_between(self.cb_admin, self.field("owner"), start, end)
        return self.sessions

    def fetch_session_by_type(self, session_type: Any) -> Any:
        """``fetchSessionByType`` (864-874): the raw rows of one session type, kept in one map.

        frame's ``Map`` is a dict here, created on the first call and keyed
        by the type as given (the callers pass the numbers 0 to 3); each call
        sets its type's rows and returns the map.
        """
        from . import model_queries

        start = self._unix("start_date")
        end = self._unix("end_date")
        if not js_truthy(self.field("sessions_by_type")):
            self.sessions_by_type = {}
        sessions = model_queries.sessions_by_type(self.cb_admin, self.field("owner"), start, end, session_type)
        self.sessions_by_type[session_type] = sessions
        return self.sessions_by_type

    def fetch_fitbit_heart_records(self) -> Any:
        """``fetchFitbitHeartRecords`` (678-683): ``FitbitHeartRecord.fetchBetween`` over local dates, raw rows."""
        from . import model_queries

        start = self._ymd("start_date")
        end = self._ymd("end_date")
        self.fitbit_heart_records = model_queries.fitbit_heart_records_between(
            self.cb_admin, self.field("owner"), start, end
        )
        return self.fitbit_heart_records

    def fetch_fitbit_sleep(self) -> Any:
        """``fetchFitbitSleep`` (576-581): ``FitbitSleep.fetchFitbitSleep`` over local dates."""
        from . import model_queries

        start = self._ymd("start_date")
        end = self._ymd("end_date")
        self.fitbit_sleep = model_queries.fitbit_sleep_between(self.cb_admin, self.field("owner"), start, end)
        return self.fitbit_sleep

    def fetch_survey_results(self) -> Any:
        """``fetchSurveyResults`` (791-801): the window's SurveyResults keyed by local date.

        A later row on the same date replaces the earlier one (rows come in
        ``surveyDate, createdAt`` order). frame reads through its own ``new
        CouchbaseAdmin()``, the same bucket as ``cbAdmin``.
        """
        from . import model_queries

        start = self._ymd("start_date")
        end = self._ymd("end_date")
        rows = model_queries.survey_results_between(self.cb_admin, self.field("owner"), start, end)
        self.survey_results = model_queries.survey_results_by_date(rows)
        return self.survey_results

    def fetch_weights(self) -> Any:
        """``fetchWeights`` (879-887): ``Participant.fetchWeightByDay`` over unix bounds, ``[]`` when falsy."""
        from . import model_queries

        start = self._unix("start_date")
        end = self._unix("end_date")
        self.weights = model_queries.weights_by_day(self.cb_admin, self.field("owner"), start, end)
        if not js_truthy(self.weights):
            self.weights = []
        return self.weights

    def fetch_user(self) -> Any:
        """``fetchUser`` (807-813): ``User.findById(participant.userId)``.

        Reads the participant first when ``this.participant`` is falsy; with
        no participant, ``this.participant.userId`` throws ``TypeError``. The
        user is validated against frame's Joi schema with its defaults (a
        refused document raises), or ``None`` when none matches.
        """
        from . import model_mongo

        if not js_truthy(self.field("participant")):
            self.fetch_participant()
        user_id = js_prop(self.field("participant"), "userId")
        self.user = model_mongo.user_by_id(self.cb_admin, user_id)
        return self.user

    def fetch_coach(self) -> Any:
        """``fetchCoach`` (620-629): ``Admin.findById(participant.assignedCoachId)``.

        As :meth:`fetch_user`, over ``admins`` and frame's Admin schema.
        """
        from . import model_mongo

        if not js_truthy(self.field("participant")):
            self.fetch_participant()
        coach_id = js_prop(self.field("participant"), "assignedCoachId")
        self.coach = model_mongo.admin_by_id(self.cb_admin, coach_id)
        return self.coach

    def fetch_fitbit(self) -> Any:
        """``fetchFitbit`` (544-570): the participant's Google Health snapshot.

        The active Google record becomes frame's ``googleSnapshot``. With
        none, frame's legacy branch refreshes the legacy token against Fitbit,
        which always fails since legacy Fitbit was decommissioned, leaving
        ``this.fitbit`` unset: here ``None``, without reading the legacy
        record or calling Fitbit. A failed Google read answers
        ``unavailableSnapshot`` with one warning line (the class, never the
        text).
        """
        from . import model_mongo

        owner = self.field("owner")
        try:
            google = model_mongo.active_google_snapshot(self.cb_admin, owner)
        except Exception as exc:
            model_mongo.google_snapshot_warning(exc, owner)
            self.fitbit = model_mongo.unavailable_snapshot()
            return self.fitbit
        self.fitbit = google
        return self.fitbit

    def fetch_participants_paged(self) -> Any:
        """``fetchParticipantsPaged`` (712-785): the study's participants, joined and paged.

        Reads ``this.studyId`` and the paging inputs (``limit``, ``page``,
        ``sort``, ``order``, ``assignedCoachId``, ``participantNumber``,
        ``excludeInactive``, ``inParticipantGroup``) a study PageData sets.
        """
        from . import model_mongo

        self.participants_page = model_mongo.participants_paged(
            self.cb_admin,
            study_id=self.study_id,
            limit=self.field("limit"),
            page=self.field("page"),
            sort=self.field("sort"),
            order=self.field("order"),
            assigned_coach_id=self.field("assigned_coach_id"),
            participant_number=self.field("participant_number"),
            exclude_inactive=self.field("exclude_inactive"),
            in_participant_group=self.field("in_participant_group"),
        )
        return self.participants_page
