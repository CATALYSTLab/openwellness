"""frame's Fit2ThriveMB (FTMB) page data (R3, 11-13).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/ftmbDatum.js``
(354 lines), ``ftmbDaily.js`` (172), ``ftmbWeekly.js`` (46) and
``ftmbParticipantList.js`` (52); the route helpers ``fetchDayData`` and
``fetchWeeklyFTMB`` are ``api/server/api/pages.js`` 120-159.

``FTMBDatum`` is a standalone class (it is not a ``PageData``): it reads its
own data through the Couchbase models, so nothing here needs the base
PageData readers 11-12 left out. One datum covers ``[startDate, endDate]``:

- ``fetchActivities`` (193-199): ``PhysicalActivity.fetchByDay``
  (``physical-activity.js`` 127-143) over ``fetchAll`` (58-69): view
  ``physicalActivity/allByOwnerAndDateOfActivityAndCreatedAt``, ``[owner,
  start, 0]`` to ``[owner, end, 99999999999]``, summed per **UTC** date of
  ``date`` into ``{steps, mvpa}``. ``doViewQuery`` (81-118) also reads each
  row's document for ``met``, which nothing here uses (its errors are
  swallowed); its ``result.met = ...`` throws on a row value that is not an
  object, which is kept (hapi's 500).
- ``fetchFitbitRecords`` (207-216): ``FitbitRecord.fetchSummariesInRange``
  (``fitbit-record.js`` 171-197): view ``fitbitRecord/
  summariesByOwnerAndFitbitDateAndCreatedAt``, keys on the **local** dates of
  ``start`` and ``end``, ``group_level(2)``; each value filed under the
  **UTC** date of its ``date``.
- ``fetchGoals`` (224-231): ``Goal.fetchObjectForParticipant``
  (``goal.js`` 87-95): :func:`.couch.goals_for_participant`, each filed under
  the **local** date of ``startDate``.
- ``fetchSurveyResults`` (246-255): ``SurveyResult.fetchWithRange(cbAdmin,
  owner, start, end, false)`` (``surveyResult.js`` 55-70): view
  ``surveyResult/byOwnerAndSurveyDateAndCreatedAt``, ``[owner, start, 0]`` to
  ``[owner, end, 99999999999999]``, ``stale(BEFORE)``, ``group_level(2)``,
  ``reduce(true)``; each row's ``value.id`` document, read in order
  (``forObjectResults``, 30-42), filed under ``Moment(surveyDate)``.
- ``fetchParticipantGroup`` (237-240): ``ParticipantGroup.fetchForParticipant``
  (``participantGroup.js`` 77-87): the owner's Mongo participant, its study's
  groups (view ``participantGroup/byStudyAndCreatedAt``), and the group
  document listing the owner.

The getters and per-date accessors follow JavaScript: ``+`` is
:func:`..summary.js_add`, ``toFixed`` is :func:`.page_data.to_fixed`, a
property read on ``null`` raises ``TypeError`` (hapi's 500 in the routes), and
``undefined`` is ``MISSING`` (``null`` in a JSON array). A SurveyResult or
ParticipantGroup is its document's properties: the ``Base`` defaults frame
puts under them (``owner``, ``createdAt``...) are never read here.

Every Moment is in the process zone (``TZ``), as frame's are.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Final

from bson import ObjectId
from bson.errors import InvalidId

from ...shared.deps import CompatDeps
from ...shared.ids import mongoose_object_id
from ...shared.joi import MISSING
from ..summary import js_add
from .components import js_truthy
from .couch import (
    ReadFailed,
    calculate_week_number,
    docs_by_id,
    goals_for_participant,
    js_string_key,
    keyspace_of,
    require_docs,
    settings_start_date,
    view_rows,
)
from .moment import (
    add_days,
    end_of_isoweek,
    format_moment,
    from_unix,
    from_value,
    js_to_number,
    start_of_isoweek,
    unix,
)
from .page_data import js_keys, js_prop, to_fixed

__all__ = [
    "FITBIT_VIEW",
    "PA_VIEW",
    "PG_VIEW",
    "SURVEY_VIEW",
    "FtmbDaily",
    "FtmbDatum",
    "FtmbParticipantList",
    "FtmbWeekly",
    "fetch_day_data",
    "fetch_weekly_ftmb",
    "goal_type_label",
    "iso_week_window",
    "js_ge",
    "participant_group_for",
    "pid_to_pgid",
]

PA_VIEW: Final = ("physicalActivity", "allByOwnerAndDateOfActivityAndCreatedAt")
FITBIT_VIEW: Final = ("fitbitRecord", "summariesByOwnerAndFitbitDateAndCreatedAt")
SURVEY_VIEW: Final = ("surveyResult", "byOwnerAndSurveyDateAndCreatedAt")
PG_VIEW: Final = ("participantGroup", "byStudyAndCreatedAt")

_YMD: Final = "YYYY-MM-DD"


def _values(obj: dict[str, Any]) -> list[Any]:
    """``Object.values``, in JavaScript's key order."""
    return [obj[k] for k in js_keys(obj)]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _strictly(value: Any, number: int) -> bool:
    """``value === number``."""
    return _is_number(value) and value == number


def js_ge(left: Any, right: Any) -> bool:
    """JavaScript's ``left >= right`` for the values a datum holds."""
    lprim = js_string_key(left) if isinstance(left, (dict, list)) else left
    rprim = js_string_key(right) if isinstance(right, (dict, list)) else right
    if isinstance(lprim, str) and isinstance(rprim, str):
        return lprim.encode("utf-16-be") >= rprim.encode("utf-16-be")
    a, b = js_to_number(lprim), js_to_number(rprim)
    if math.isnan(a) or math.isnan(b):
        return False
    return a >= b


def _ymd_utc(seconds: Any) -> str:
    """``Moment(Moment.utc(Moment.unix(s))).format('YYYY-MM-DD')``."""
    return format_moment(from_unix(seconds, utc=True), _YMD)


def _top_level_properties(doc: Any, keyspace: str) -> dict[str, Any]:
    """``Base.topLevelProperties`` (``base.js`` 81-92) of a document."""
    if not isinstance(doc, dict):
        raise TypeError("not an object")
    if "key" in doc and "value" in doc:
        props = doc["value"]
        if not isinstance(props, dict):
            raise TypeError("Cannot create property 'id' on a primitive")
        props = dict(props)
        props["id"] = doc.get("id", MISSING)
        return props
    if keyspace in doc:
        inner = doc[keyspace]
        if not isinstance(inner, dict):
            raise TypeError("properties are not an object")
        return dict(inner)
    return dict(doc)


# --------------------------------------------------------------------------- #
# Model reads
# --------------------------------------------------------------------------- #


def physical_activity_by_day(deps: CompatDeps, owner: str, start: int, end: int) -> dict[str, Any]:
    """``PhysicalActivity.fetchByDay(owner, start, end)``."""
    step = "/".join(PA_VIEW)
    rows = view_rows(deps, PA_VIEW, [owner, start, 0], [owner, end, 99999999999])
    by_day: dict[str, Any] = {}
    for row in rows:
        activity = row.value
        if not isinstance(activity, (dict, list)):
            # doViewQuery's ``result.met = ...`` on a primitive (strict mode).
            raise ReadFailed(step, TypeError("Cannot create property 'met' on a primitive"))
        date = _ymd_utc(js_prop(activity, "date"))
        if date in by_day:
            day = by_day[date]
            day["steps"] = js_add(day["steps"], js_prop(activity, "steps"))
            day["mvpa"] = js_add(day["mvpa"], js_prop(activity, "mvpa"))
        else:
            by_day[date] = {"steps": js_prop(activity, "steps"), "mvpa": js_prop(activity, "mvpa")}
    return by_day


def fitbit_summaries_in_range(deps: CompatDeps, owner: str, start: int, end: int) -> list[Any]:
    """``FitbitRecord.fetchSummariesInRange(owner, start, end)``: the values."""
    start_day = format_moment(from_unix(start), _YMD)
    end_day = format_moment(from_unix(end), _YMD)
    rows = view_rows(deps, FITBIT_VIEW, [owner, start_day, 0], [owner, end_day, 99999999999], group_level=2)
    return [row.value for row in rows]


def survey_results_with_range(deps: CompatDeps, owner: str, start: str, end: str) -> list[dict[str, Any]]:
    """``SurveyResult.fetchWithRange(cbAdmin, owner, start, end, false)``."""
    step = "/".join(SURVEY_VIEW)
    rows = view_rows(
        deps,
        SURVEY_VIEW,
        [owner, start, 0],
        [owner, end, 99999999999999],
        group_level=2,
        reduce=True,
        request_plus=True,
    )
    ids: list[Any] = []
    for row in rows:
        try:
            ids.append(js_prop(row.value, "id"))
        except TypeError as exc:
            raise ReadFailed(step, exc) from exc
    docs = require_docs(deps, [js_string_key(i) for i in ids])
    keyspace = keyspace_of(deps)
    surveys: list[dict[str, Any]] = []
    for ident, doc in zip(ids, docs, strict=True):
        try:
            props = _top_level_properties(doc, keyspace)
        except TypeError as exc:
            raise ReadFailed("N1QL_DOCS_BY_ID", exc) from exc
        props["id"] = ident
        props["type"] = "SurveyResult"
        surveys.append(props)
    return surveys


def _participant_study(deps: CompatDeps, participant_id: str) -> str | None:
    """``Participant.findById(id)`` then ``p.studyId.toString()``; ``None`` if absent."""
    try:
        oid = mongoose_object_id(participant_id)
    except InvalidId as exc:
        raise ReadFailed("participant", exc) from None
    try:
        found: dict[str, Any] | None = deps.db["participants"].find_one({"_id": oid})
    except Exception as exc:
        raise ReadFailed("participant", exc) from exc
    if found is None:
        return None
    value = found.get("studyId")
    if isinstance(value, ObjectId):
        return str(value)
    try:
        return str(mongoose_object_id(value))
    except InvalidId:
        # An unset studyId: ``undefined.toString()``.
        raise ReadFailed("participant", TypeError("studyId is not set")) from None


def _iterate(value: Any) -> list[Any]:
    """``for (const x of value)``: an array's items, a string's characters."""
    if isinstance(value, list):
        return list(value)
    if isinstance(value, str):
        return list(value)
    raise TypeError("value is not iterable")


def participant_group_by_id(deps: CompatDeps, doc_id: Any) -> dict[str, Any] | None:
    """``ParticipantGroup.fetchById(cbAdmin, docId)`` (``participantGroup.js`` 52-67).

    frame catches the failed ``getDoc`` (Wreck's Boom for a 404 or an
    unreachable Sync Gateway) and answers ``null``; so does this for an absent
    document or a failed read.
    """
    key = js_string_key(doc_id)
    try:
        (doc,) = docs_by_id(deps, [key])
    except ReadFailed:
        return None
    if doc is None:
        return None
    props = _top_level_properties(doc, keyspace_of(deps))
    if props.get("type", MISSING) != "ParticipantGroup":
        return None
    props["type"] = "ParticipantGroup"
    props["id"] = doc_id
    return props


def pid_to_pgid(deps: CompatDeps, study_id: Any) -> dict[str, Any]:
    """``ParticipantGroup.fetchPidToPgid(cbAdmin, studyId)`` (``participantGroup.js`` 95-132).

    The study's groups (view ``participantGroup/byStudyAndCreatedAt``,
    ``[studyId, 0]`` to ``[studyId, 99999999999999]``, ``stale(BEFORE)``),
    each row's value with ``id`` set to the row id; ``{participantId:
    groupId}`` over each group's ``participantIds`` (a later group wins). An
    unset ``studyId`` is ``null`` in the key.
    """
    step = "/".join(PG_VIEW)
    key = None if study_id is MISSING else study_id
    rows = view_rows(deps, PG_VIEW, [key, 0], [key, 99999999999999], request_plus=True)
    mapping: dict[str, Any] = {}
    try:
        for row in rows:
            value = row.value
            if not isinstance(value, dict):
                raise TypeError("Cannot create property 'id' on a primitive")
            group = dict(value)
            group["id"] = row.id
            for pid in _iterate(group.get("participantIds", MISSING)):
                mapping[js_string_key(pid)] = group["id"]
    except TypeError as exc:
        raise ReadFailed(step, exc) from exc
    return mapping


def participant_group_for(deps: CompatDeps, participant_id: str) -> dict[str, Any] | None:
    """``ParticipantGroup.fetchForParticipant(cbAdmin, participantId)``."""
    study_id = _participant_study(deps, participant_id)
    if study_id is None:
        return None
    return participant_group_by_id(deps, pid_to_pgid(deps, study_id).get(participant_id, MISSING))


# --------------------------------------------------------------------------- #
# FTMBDatum
# --------------------------------------------------------------------------- #


class FtmbDatum:
    """``FTMBDatum``: one row of the FTMB daily or weekly page."""

    def __init__(self, owner: str, week: Any, start_date: datetime, end_date: datetime) -> None:
        self.owner = owner
        self.week = week
        self.start_date = start_date
        self.end_date = end_date
        self.goals: dict[str, Any] = {}
        self.activities: dict[str, Any] = {}
        self.fitbit_records: dict[str, Any] = {}
        self.survey_results: dict[str, Any] = {}
        self.participant_group: Any = {}

    # Getters (41-178) --------------------------------------------------- #

    @property
    def date_range(self) -> list[str]:
        """Each day from ``startDate`` while before ``endDate``, ``YYYY-MM-DD``."""
        cur = self.start_date
        dates: list[str] = []
        while cur < self.end_date:
            dates.append(format_moment(cur, _YMD))
            cur = add_days(cur, 1)
        return dates

    @property
    def formatted_date_range(self) -> str:
        dates = self.date_range
        first = dates[0] if dates else MISSING
        last = dates[-1] if dates else MISSING
        start = format_moment(from_value(first), "M/D/YYYY")
        end = format_moment(from_value(last), "M/D/YYYY")
        return f"{start} - {end}"

    @property
    def days_goal_met(self) -> int:
        met = 0
        for day in self.date_range:
            record = self.fitbit_records.get(day, MISSING)
            activity = self.activities.get(day, MISSING)
            goal = self.goals.get(day, MISSING)
            steps = js_add(
                0 if record is MISSING else js_prop(record, "steps"),
                0 if activity is MISSING else js_prop(activity, "steps"),
            )
            steps_goal = 0 if goal is MISSING else js_prop(goal, "steps")
            if js_ge(steps, steps_goal):
                met += 1
        return met

    @property
    def mvpa(self) -> Any:
        minutes: Any = 0
        for activity in _values(self.activities):
            minutes = js_add(minutes, js_prop(activity, "mvpa"))
        for record in _values(self.fitbit_records):
            if record is not None:
                minutes = js_add(minutes, js_prop(record, "mvpa"))
        return minutes

    @property
    def fitbit_steps(self) -> Any:
        steps: Any = 0
        for record in _values(self.fitbit_records):
            if record is not None:
                steps = js_add(steps, js_prop(record, "steps"))
        return steps

    @property
    def manual_steps(self) -> Any:
        steps: Any = 0
        for activity in _values(self.activities):
            if activity is not None:
                steps = js_add(steps, js_prop(activity, "steps"))
        return steps

    @property
    def total_steps(self) -> Any:
        return js_add(self.fitbit_steps, self.manual_steps)

    @property
    def average_daily_steps(self) -> Any:
        divisor = max(len(self.fitbit_records), len(self.activities))
        if divisor == 0:
            return 0
        return to_fixed(js_to_number(self.total_steps) / divisor, 2)

    @property
    def average_symptom_rating(self) -> str:
        rating: Any = 0
        days = 0
        for survey in _values(self.survey_results):
            if survey is not None:
                rating = js_add(rating, js_prop(survey, "symptomRating"))
                days += 1
        if days > 0:
            return to_fixed(js_to_number(rating) / days, 2)
        return "0.0"

    @property
    def num_surveys(self) -> int:
        return len(self.survey_results)

    # Reads (183-255) ---------------------------------------------------- #

    def fetch(self, deps: CompatDeps) -> None:
        return None

    def fetch_activities(self, deps: CompatDeps) -> dict[str, Any]:
        self.activities = physical_activity_by_day(
            deps, self.owner, unix(self.start_date), unix(self.end_date)
        )
        return self.activities

    def fetch_fitbit_records(self, deps: CompatDeps) -> dict[str, Any]:
        values = fitbit_summaries_in_range(deps, self.owner, unix(self.start_date), unix(self.end_date))
        by_day: dict[str, Any] = {}
        try:
            for record in values:
                by_day[_ymd_utc(js_prop(record, "date"))] = record
        except TypeError as exc:
            raise ReadFailed("/".join(FITBIT_VIEW), exc) from exc
        self.fitbit_records = by_day
        return by_day

    def fetch_goals(self, deps: CompatDeps) -> dict[str, Any]:
        by_day: dict[str, Any] = {}
        for goal in goals_for_participant(deps, self.owner, unix(self.start_date), unix(self.end_date)):
            by_day[format_moment(from_unix(goal.get("startDate", MISSING)), _YMD)] = goal
        self.goals = by_day
        return by_day

    def fetch_participant_group(self, deps: CompatDeps) -> Any:
        self.participant_group = participant_group_for(deps, self.owner)
        return self.participant_group

    def fetch_survey_results(self, deps: CompatDeps) -> dict[str, Any]:
        start = format_moment(self.start_date, _YMD)
        end = format_moment(self.end_date, _YMD)
        by_day: dict[str, Any] = {}
        for survey in survey_results_with_range(deps, self.owner, start, end):
            by_day[format_moment(from_value(survey.get("surveyDate", MISSING)), _YMD)] = survey
        self.survey_results = by_day
        return by_day

    # Statics and accessors (261-351) ------------------------------------ #

    @staticmethod
    def generate_header() -> list[str]:
        return []

    @staticmethod
    def moment_arr_difference(dates1: list[datetime], dates2: list[datetime]) -> list[datetime]:
        """The Moments of ``dates1`` that are the same instant as none of ``dates2``."""
        return [d1 for d1 in dates1 if not any(d1 == d2 for d2 in dates2)]

    def generate_displayed(self) -> Any:
        return []

    def is_self_selected(self, date: str) -> bool:
        # typeof a stored SurveyResult is always 'object'.
        return date in self.survey_results

    def total_steps_on(self, date: str) -> Any:
        return js_add(self.fitbit_steps_on(date), self.manual_steps_on(date))

    def fitbit_steps_on(self, date: str) -> Any:
        record = self.fitbit_records.get(date, MISSING)
        return js_prop(record, "steps") if js_truthy(record) else 0

    def manual_steps_on(self, date: str) -> Any:
        activity = self.activities.get(date, MISSING)
        return js_prop(activity, "steps") if js_truthy(activity) else 0

    def steps_based_on(self, date: str) -> Any:
        survey = self.survey_results.get(date, MISSING)
        return js_prop(survey, "calculatedSteps") if js_truthy(survey) else None

    def steps_goal_on(self, date: str) -> Any:
        goal = self.goals.get(date, MISSING)
        return js_prop(goal, "steps") if js_truthy(goal) else None

    def symptom_rating_on(self, date: str) -> Any:
        survey = self.survey_results.get(date, MISSING)
        return js_prop(survey, "symptomRating") if js_truthy(survey) else None


# --------------------------------------------------------------------------- #
# FTMBDaily, FTMBWeekly, FTMBParticipantList
# --------------------------------------------------------------------------- #

# ftmbDaily.js goalTypeOn (54-169): per symptom rating, the label per goal type.
_MET: Final[dict[int, dict[int, str]]] = {
    1: {1: "0%", 2: "+10%", 3: "+20%", 4: "Edge Case"},
    2: {1: "0%", 2: "+10%", 3: "+20%", 4: "Edge Case"},
    3: {1: "-10%", 2: "0%", 3: "+10%", 4: "Edge Case"},
    4: {1: "-20%", 2: "-10%", 3: "0%", 4: "Edge Case"},
    5: {1: "-20%", 2: "-10%", 3: "0%", 4: "Edge Case"},
}
_NOT_MET: Final[dict[int, dict[int, str]]] = {
    1: {1: "-10%", 2: "0%", 3: "+10%"},
    2: {1: "-10%", 2: "0%", 3: "+10%"},
    3: {1: "-20%", 2: "-10%", 3: "0%"},
    4: {1: "-20%", 2: "-10%", 3: "0%"},
    5: {1: "-20%", 2: "-10%", 3: "0%"},
}


def goal_type_label(survey: Any) -> Any:
    """``goalTypeOn``'s switches over one survey (``ftmbDaily.js`` 59-168).

    The same text is ``fitForSurgeryPageData.js`` 252-361 and
    ``fitForTreatmentPageData.js`` 318-427: strict-equality switches whose
    cases fall through. No inner case returns, so control falls into the
    next rating's switch, down to rating 5; with no match the result is
    ``undefined`` (``MISSING``). A ``null`` survey throws ``TypeError``.
    """
    rating = js_prop(survey, "symptomRating")
    met = js_prop(survey, "goalWasMet")
    goal_type = js_prop(survey, "goalType")
    table = _MET if js_truthy(met) or _strictly(goal_type, 4) else _NOT_MET
    start = next((k for k in range(1, 6) if _strictly(rating, k)), None)
    if start is None:
        return MISSING
    for k in range(start, 6):
        for kind, label in table[k].items():
            if _strictly(goal_type, kind):
                return label
    return MISSING


class FtmbDaily(FtmbDatum):
    """``FTMBDaily``: the FTMB daily page, one row per day."""

    @staticmethod
    def generate_header() -> list[str]:
        return [
            "Date",
            "Goal",
            "Goal Type",
            "Self Selected?",
            "Fitbit Steps",
            "Manual Steps",
            "Steps Based On",
            "Symptom Rating",
        ]

    def fetch(self, deps: CompatDeps) -> None:
        # Promise.all of the four reads; any rejection fails the page.
        self.fetch_fitbit_records(deps)
        self.fetch_goals(deps)
        self.fetch_survey_results(deps)
        self.fetch_activities(deps)

    def generate_displayed(self) -> list[list[Any]]:
        return [
            [
                format_moment(from_value(date), "M/D/YYYY"),
                self.steps_goal_on(date),
                self.goal_type_on(date),
                self.is_self_selected(date),
                self.fitbit_steps_on(date),
                self.manual_steps_on(date),
                self.steps_based_on(date),
                self.symptom_rating_on(date),
            ]
            for date in self.date_range
        ]

    def goal_type_on(self, date: str) -> Any:
        """``goalTypeOn``: strict-equality switches whose cases fall through.

        No inner case returns, so control falls into the next rating's switch,
        down to rating 5; with no match the result is ``undefined``.
        """
        if date not in self.survey_results:
            return None
        return goal_type_label(self.survey_results[date])


class FtmbWeekly(FtmbDatum):
    """``FTMBWeekly``: one week's row of the FTMB weekly breakdown."""

    @staticmethod
    def generate_header() -> list[str]:
        return ["Week", "Date", "Days Goal Met", "MVPA", "Avg. Daily Steps", "Avg. Symptom Rating"]

    def fetch(self, deps: CompatDeps) -> None:
        self.fetch_activities(deps)
        self.fetch_fitbit_records(deps)
        self.fetch_goals(deps)
        self.fetch_survey_results(deps)

    def generate_displayed(self) -> list[Any]:
        return [
            self.week,
            self.formatted_date_range,
            self.days_goal_met,
            self.mvpa,
            self.average_daily_steps,
            self.average_symptom_rating,
        ]


class FtmbParticipantList(FtmbDatum):
    """``FTMBParticipantList``: the FTMB columns of ``GET /api/participants``."""

    def __init__(self, owner: str, start_date: datetime, end_date: datetime) -> None:
        super().__init__(owner, -1, start_date, end_date)

    @staticmethod
    def generate_header() -> list[str]:
        return ["avgSymptom", "numSurveys", "steps", "mvpa", "socialGroup"]

    def fetch(self, deps: CompatDeps) -> None:
        self.fetch_fitbit_records(deps)
        self.fetch_activities(deps)
        self.fetch_goals(deps)
        self.fetch_survey_results(deps)
        self.fetch_participant_group(deps)

    def generate_displayed(self) -> dict[str, Any]:
        keys = FtmbParticipantList.generate_header()
        out: dict[str, Any] = {
            keys[0]: self.average_symptom_rating,
            keys[1]: self.num_surveys,
            keys[2]: self.total_steps,
            keys[3]: self.mvpa,
        }
        group = self.participant_group
        social: Any = None
        if group is not None:
            info = js_prop(group, "info")
            # typeof info === 'object' holds for null too; null.groupname throws.
            if info is None or isinstance(info, (dict, list)):
                name = js_prop(info, "groupname")
                if isinstance(name, str):
                    social = name
        out[keys[4]] = social
        return out


# --------------------------------------------------------------------------- #
# The route helpers (pages.js 120-159)
# --------------------------------------------------------------------------- #


def iso_week_window(start: Any, end: Any) -> tuple[datetime, datetime]:
    """``Moment.unix(start).startOf('isoweek')``, ``Moment.unix(end).endOf('isoweek')``."""
    first, last = from_unix(start), from_unix(end)
    if first is None or last is None:
        raise ReadFailed("window", ValueError("invalid date"))
    return start_of_isoweek(first), end_of_isoweek(last)


def fetch_day_data(deps: CompatDeps, owner: str, start: Any, end: Any) -> list[list[Any]]:
    """``fetchDayData(owner, startWeek, endWeek)`` (``pages.js`` 153-159)."""
    first, last = iso_week_window(start, end)
    datum = FtmbDaily(owner, -1, first, last)
    datum.fetch(deps)
    return datum.generate_displayed()


def fetch_weekly_ftmb(deps: CompatDeps, owner: str, start: Any, end: Any) -> list[list[Any]]:
    """``fetchWeeklyFTMB(owner, start, end)`` (``pages.js`` 120-151).

    One row per week from the start week while ``week < endWeekNum``. A
    start week after the end week throws (a ``ReferenceError`` in frame: the
    message reads ``startWeek`` before its ``let``): hapi's 500.
    """
    first, last = iso_week_window(start, end)
    start_date = settings_start_date(deps, owner)
    start_num = calculate_week_number(start_date, unix(first))
    end_num = calculate_week_number(start_date, unix(last))
    if start_num > end_num:
        raise ReadFailed("week_range", ValueError("start week after end week"))
    rows: list[list[Any]] = []
    week_start = first
    week_end = end_of_isoweek(first)
    week = start_num
    while week < end_num:
        datum = FtmbWeekly(owner, week, week_start, week_end)
        datum.fetch(deps)
        rows.append(datum.generate_displayed())
        week_start = add_days(week_start, 7)
        week_end = add_days(week_end, 7)
        week += 1
    return rows
