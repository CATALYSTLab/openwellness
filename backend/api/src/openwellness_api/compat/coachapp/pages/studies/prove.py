"""prove: frame's PROVE study page controller (D-26 overflow, 11-21).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/prove/``:

* ``paPageController.js`` (17 lines): namespace ``pa``, relHref
  ``/rels/prove/rel``, :class:`ProvePageData` and :class:`ProvePageView`;
* ``paPageData.js`` (500 lines): the constructor (11-26), the getters
  (28-280), ``fetchInputs`` (282-290), ``fetchSessionSurveys`` (297-304),
  ``_validateInputFor``/``fetchFor`` (306-327), the per-page fetches and
  their helpers (334-497);
* ``paPageView.js`` (575 lines): one generator per page id and the
  ``DailyControl`` tabs (Summary, Nutrition, Activity).

Page ids (``pageIDs``, in frame's order): ``weekly``, ``dailySummary``,
``dailyNutrition``, ``dailyActivity``.

Model read prove adds: ``PASessionSurvey.fetchByConfirmedEndAndMinutes``
(``couchbase/prove/paSessionSurvey.js`` 14-53), :func:`session_surveys_between`,
a view read (no N1QL statement of its own). Everything else is a base reader
(:class:`..page_data.PageData`).

``fetchDailyStates`` (475-482) reads ``PADailyState.fetchBetween``, which is
``DailyState.fetchBetween`` inherited (``couchbase/prove/paDailyState.js``
adds only a ``shouldCall`` getter) and builds plain ``DailyState`` objects,
so it is the base reader :meth:`..page_data.PageData.fetch_daily_states`, and
``PADailyState``'s getter never runs on a page. The page's ``Call?`` column
is ``PAPageData``'s own ``shouldCall`` (174-188), ported here.

Dates. ``startDate`` is ``Moment(input.startDate)`` and ``endDate`` is
``Moment(input.endDate).endOf('day')``, aware datetimes on their own wall
clock (:mod:`..moment`).

frame starts each page's reads together (``Promise.all``) and the rows' reads
alongside the parent's; here they run in code order, so the step a failure
names is the first failing read in that order. Every read only reads.
"""

from __future__ import annotations

import math
from typing import Any, ClassVar, Final

from ....shared.deps import CompatDeps
from ....shared.joi import MISSING
from ...summary import js_add
from ..components import (
    Button,
    Chart,
    ChartData,
    ChartGoalLine,
    ChartSubtitle,
    Table,
    TableHeader,
    TableRow,
    js_truthy,
)
from ..controller import PageController
from ..couch import ReadFailed, js_string_key, keyspace_of, require_docs, view_rows
from ..ftmb import _top_level_properties as top_level_properties
from ..ftmb import js_ge
from ..link import Link
from ..model_views import model_object
from ..moment import (
    add_days,
    end_of_day,
    end_of_isoweek,
    format_moment,
    from_unix,
    from_value,
    js_to_number,
    start_of_day,
    start_of_isoweek,
)
from ..page_data import JsObject, PageData, js_parse_int, js_prop
from ..page_view import PageView
from . import (
    PageInputError,
    call_page_method,
    daily_controls,
    js_div,
    js_list,
    js_strict_eq,
    js_sub,
    moment_input,
    page_method,
    sum_field,
)

__all__ = [
    "PROVE_KEY",
    "SESSION_SURVEY_VIEW",
    "PASessionSurveyObject",
    "ProvePageController",
    "ProvePageData",
    "ProvePageView",
    "session_surveys_between",
]

PROVE_KEY: Final = "prove"

# paSessionSurvey.js 29-30.
SESSION_SURVEY_VIEW: Final = ("surveyResult", "byOwnerAndConfirmedEndAndMinutesAndCreatedAt")
# paSessionSurvey.js 31-32: the last two key parts' upper bound.
_KEY_MAX: Final = 99999999999999

# paPageView.js 510-525: DailyControl.types, in orderedTypes order.
_SUMMARY: Final = "Summary"
_NUTRITION: Final = "Nutrition"
_ACTIVITY: Final = "Activity"

# paPageData.js 44-57: appGroup -> condition label.
_CONDITIONS: Final[tuple[tuple[int, str], ...]] = (
    (1, "Exercise"),
    (2, "Exercise + Nutrition"),
    (3, "Ineligible"),
)

# paPageData.js 177-181: the DailyState flags that call for a call.
_CALL_FLAGS: Final = (
    "inadequateMinutes",
    "excessiveWeightLoss",
    "inadequateWeightLoss",
    "noSessions",
    "noMinutes",
)


# --------------------------------------------------------------------------- #
# PASessionSurvey (couchbase/prove/paSessionSurvey.js)
# --------------------------------------------------------------------------- #


def _intensity_mins(field: str) -> Any:
    def getter(survey: JsObject) -> Any:
        mins = survey.get(field, MISSING)
        return mins if isinstance(mins, (int, float)) and not isinstance(mins, bool) else 0

    return getter


class PASessionSurveyObject(JsObject):
    """A ``PASessionSurvey``: own properties, plus its two getters (45-53).

    ``highIntensityMins``/``lowIntensityMins`` are the document's
    ``highIntensityMinutes``/``lowIntensityMinutes`` when a number
    (``typeof === 'number'``, NaN too), else 0.
    """

    js_getters = {
        "highIntensityMins": _intensity_mins("highIntensityMinutes"),
        "lowIntensityMins": _intensity_mins("lowIntensityMinutes"),
    }


def _session_survey(deps: CompatDeps, doc: Any, ident: Any) -> PASessionSurveyObject:
    """``new PASessionSurvey(props.owner, props.studyId, props)`` (``forObjectResults`` 17-22).

    ``props`` is ``Base.topLevelProperties(doc)`` with ``id`` the row's
    ``value.id``; ``SurveyResult``'s constructor sets ``type``. A document
    holding an own ``highIntensityMins`` or ``lowIntensityMins`` cannot be
    assigned onto the getter-only property: ``Object.assign`` throws
    ``TypeError``.
    """
    props = top_level_properties(doc, keyspace_of(deps))
    props["id"] = ident
    for name in PASessionSurveyObject.js_getters:
        if name in props:
            raise TypeError(f"Cannot set property {name} which has only a getter")
    owner = js_prop(props, "owner")
    study_id = js_prop(props, "studyId")
    return PASessionSurveyObject(model_object(deps, owner, study_id, props, "SurveyResult"))


def session_surveys_between(deps: CompatDeps, owner: Any, start: Any, end: Any) -> list[PASessionSurveyObject]:
    """``PASessionSurvey.fetchByConfirmedEndAndMinutes(cbAdmin, owner, start, end)`` (``paSessionSurvey.js`` 28-43).

    ``surveyResult/byOwnerAndConfirmedEndAndMinutesAndCreatedAt``, ``[owner,
    start, 0, 0]`` to ``[owner, end, 99999999999999, 99999999999999]``
    inclusive (unix seconds), ``stale(BEFORE)``, ``reduce(false)``; then
    each row's ``value.id`` document, in view order (``forObjectResults``
    14-26). Nothing is caught: a row value with no ``id`` property (``null``
    is a ``TypeError``), an absent document or a failed read raises
    :class:`..couch.ReadFailed`. A view read, so frame's N1QL ``_sync:rev``
    filter has no counterpart here; each document is read by key.
    """
    step = "/".join(SESSION_SURVEY_VIEW)
    key_owner = None if owner is MISSING else owner
    rows = view_rows(
        deps,
        SESSION_SURVEY_VIEW,
        [key_owner, start, 0, 0],
        [key_owner, end, _KEY_MAX, _KEY_MAX],
        reduce=False,
        request_plus=True,
    )
    ids: list[Any] = []
    for row in rows:
        try:
            ids.append(js_prop(row.value, "id"))
        except TypeError as exc:
            raise ReadFailed(step, exc) from exc
    docs = require_docs(deps, [js_string_key(ident) for ident in ids])
    surveys: list[PASessionSurveyObject] = []
    for ident, doc in zip(ids, docs, strict=True):
        try:
            surveys.append(_session_survey(deps, doc, ident))
        except TypeError as exc:
            raise ReadFailed(step, exc) from exc
    return surveys


# --------------------------------------------------------------------------- #
# JavaScript helpers
# --------------------------------------------------------------------------- #


def _js_lt_zero(value: Any) -> bool:
    """JavaScript's ``value < 0`` (an object compares through its string)."""
    primitive = js_string_key(value) if isinstance(value, (dict, list)) else value
    number = js_to_number(primitive)
    return not math.isnan(number) and number < 0


# --------------------------------------------------------------------------- #
# PAPageData (paPageData.js)
# --------------------------------------------------------------------------- #


class ProvePageData(PageData):
    """``PAPageData`` (``paPageData.js``)."""

    # Set by fetchSessionSurveys (297-304).
    surveys: Any

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (11-26)."""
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
        self.page_ids = {
            self.weekly_page_id: "_fetch_weekly",
            self.daily_summary_page_id: "_fetch_daily_summary",
            self.daily_nutrition_page_id: "_fetch_daily_nutrition",
            self.daily_activity_page_id: "_fetch_daily_activity",
        }

    # ----------------------------------------------------------------- getters

    @property
    def calories(self) -> int | float:
        """``calories`` (32-38): ``parseInt`` of the foods' calorie sum."""
        return js_parse_int(sum_field(self.field("foods"), "calories"))

    @property
    def condition(self) -> str:
        """``condition`` (44-57): the latest condition's ``appGroup`` label, else ``'Unknown'``."""
        latest = self.latest_condition
        if js_truthy(latest):
            group = js_prop(latest, "appGroup")
            for value, label in _CONDITIONS:
                if js_strict_eq(group, value):
                    return label
        return "Unknown"

    @property
    def fat(self) -> int | float:
        """``fat`` (63-69)."""
        return js_parse_int(sum_field(self.field("foods"), "fat"))

    @property
    def formatted_start_date(self) -> str:
        """``formattedStartDate`` (75-77): ``startDate.format('M/D/YYYY')``."""
        return format_moment(self._moment("start_date"), "M/D/YYYY")

    def _goal_intensity(self, name: str) -> int | float:
        goal = self.latest_goal
        if js_truthy(goal):
            return js_parse_int(js_prop(goal, name))
        return 0

    @property
    def goal_high_intensity(self) -> int | float:
        """``goalHighIntensity`` (83-89): ``parseInt`` of the latest goal's ``highIntensity``, else 0."""
        return self._goal_intensity("highIntensity")

    @property
    def goal_low_intensity(self) -> int | float:
        """``goalLowIntensity`` (95-101): ``parseInt`` of the latest goal's ``lowIntensity``, else 0."""
        return self._goal_intensity("lowIntensity")

    @property
    def group(self) -> Any:
        """``group`` (106-112): the latest condition's ``appGroup``, else 0."""
        latest = self.latest_condition
        if js_truthy(latest):
            return js_prop(latest, "appGroup")
        return 0

    def _surveys(self) -> Any:
        return self.field("surveys")

    @property
    def high_intensity_minutes(self) -> Any:
        """``highIntensityMinutes`` (118-129): each survey's ``highIntensityMins`` getter when ``>= 0``."""
        surveys = self._surveys()
        if not js_truthy(surveys):
            return 0
        total: Any = 0
        for survey in js_list(surveys):
            to_add: Any = 0
            value = js_prop(survey, "highIntensityMins")
            if js_ge(value, 0):
                to_add = value
            total = js_add(total, to_add)
        return total

    @property
    def low_intensity_minutes(self) -> Any:
        """``lowIntensityMinutes`` (135-146).

        Frame tests and adds each survey's own ``lowIntensityMinutes`` (the
        document field, not the ``lowIntensityMins`` getter the high total
        reads), so a numeric string concatenates.
        """
        surveys = self._surveys()
        if not js_truthy(surveys):
            return 0
        total: Any = 0
        for survey in js_list(surveys):
            to_add: Any = 0
            value = js_prop(survey, "lowIntensityMinutes")
            if js_ge(value, 0):
                to_add = value
            total = js_add(total, to_add)
        return total

    @property
    def num_sessions(self) -> Any:
        """``numSessions`` (152-154): ``surveys.length``."""
        return js_prop(self._surveys(), "length")

    @property
    def protein(self) -> int | float:
        """``protein`` (160-166)."""
        return js_parse_int(sum_field(self.field("foods"), "protein"))

    @property
    def should_call(self) -> str:
        """``shouldCall`` (174-188): the last DailyState's flags, ``'ERROR'`` with none."""
        states = js_list(self.field("daily_states"))
        state = states[-1] if states else MISSING
        if js_truthy(state):
            for flag in _CALL_FLAGS:
                if js_truthy(js_prop(state, flag)):
                    return "Yes"
            return "No"
        return "ERROR"

    @property
    def total_confirmed_minutes(self) -> Any:
        """``totalConfirmedMinutes`` (194-205): each survey's ``minutesWalkingSession``, a negative one as 0."""
        surveys = self._surveys()
        if not js_truthy(surveys):
            return 0
        total: Any = 0
        for survey in js_list(surveys):
            minutes = js_prop(survey, "minutesWalkingSession")
            if _js_lt_zero(minutes):
                minutes = 0
            total = js_add(total, minutes)
        return total

    @property
    def total_confirmed_steps(self) -> Any:
        """``totalConfirmedSteps`` (211-214): the surveys' ``steps || 0`` (no guard: unfetched throws)."""
        total: Any = 0
        for survey in js_list(self._surveys()):
            steps = js_prop(survey, "steps")
            total = js_add(total, steps if js_truthy(steps) else 0)
        return total

    @property
    def total_minutes(self) -> Any:
        """``totalMinutes`` (220-222): the number of Actigraph records."""
        return js_prop(self.field("a_records"), "length")

    @property
    def total_steps(self) -> Any:
        """``totalSteps`` (228-231): the Actigraph records' ``steps || 0`` (overrides the base's)."""
        total: Any = 0
        for record in js_list(self.field("a_records")):
            steps = js_prop(record, "steps")
            total = js_add(total, steps if js_truthy(steps) else 0)
        return total

    @property
    def wave(self) -> Any:
        """``wave`` (233-239): the latest condition's ``wave``, else -1."""
        latest = self.latest_condition
        if js_truthy(latest):
            return js_prop(latest, "wave")
        return -1

    def _last_weight(self) -> Any:
        """``this.weights.slice(-1)[0]``."""
        weights = self.field("weights")
        if not isinstance(weights, list):
            raise TypeError("this.weights.slice is not a function")
        return weights[-1] if weights else MISSING

    @property
    def weight(self) -> Any:
        """``weight`` (245-251): the last weight's ``weight``, else 0."""
        last = self._last_weight()
        if js_truthy(last):
            return js_prop(last, "weight")
        return 0.0

    @property
    def weight_type(self) -> str:
        """``weightType`` (257-267): `` (Aria)`` for a FitbitWeight, `` (Manual)`` for any other, ``''`` with none."""
        last = self._last_weight()
        if js_truthy(last):
            if js_strict_eq(js_prop(last, "type"), "FitbitWeight"):
                return " (Aria)"
            return " (Manual)"
        return ""

    @property
    def weight_delta(self) -> Any:
        """``weightDelta`` (273-280): the latest condition's ``weightDelta``, else 0."""
        latest = self.latest_condition
        if js_truthy(latest):
            return js_prop(latest, "weightDelta")
        return 0.0

    # ----------------------------------------------------------------- helpers

    def fetch_inputs(self) -> dict[str, Any]:
        """``fetchInputs`` (282-290)."""
        inputs = super().fetch_inputs()
        inputs.update({"owner": self.owner, "startDate": self.start_date, "endDate": self.end_date})
        return inputs

    def fetch_session_surveys(self) -> Any:
        """``fetchSessionSurveys`` (297-304): the window's PASessionSurveys over unix bounds."""
        start = self._unix("start_date")
        end = self._unix("end_date")
        self.surveys = session_surveys_between(self.cb_admin, self.field("owner"), start, end)
        return self.surveys

    def validate_input_for(self, page_id: str) -> None:
        """``_validateInputFor`` (306-317): ``cbAdmin``, ``owner``, ``startDate``, ``endDate``.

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
        """``fetchFor`` (319-327)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            self.validate_input_for(page_id)
            call_page_method(self, name)

    # ---------------------------------------------------------- page fetches

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (415-435): a row per iso week from the start's week to the end's.

        ``while (curDate < end)``: each row is ``Moment(curDate)`` to its
        ``endOf('isoWeek')``, then the parent's participant, conditions and
        daily states.
        """
        start_date = self._moment("start_date")
        end_date = self._moment("end_date")
        start = None if start_date is None else start_of_isoweek(start_date)
        end = None if end_date is None else end_of_isoweek(end_date)
        week_input = self.fetch_inputs()
        weekly: list[ProvePageData] = []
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
        self.fetch_daily_states()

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

    def _fetch_daily_activity(self) -> None:
        """``_fetchDailyActivity`` (334-356): the window's reads, then a chart row per session survey.

        Each chart row is ``Moment.unix(survey.createdAt)`` to
        ``Moment.unix(survey.confirmedEndSessionTimestamp)``, which the
        constructor moves to the end of that day, so its Actigraph read runs
        from the session's start to the end of its confirmed-end day.
        """
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_goals()
        self.fetch_actigraph_records()
        self.fetch_session_surveys()
        self.fetch_daily_states()
        session_input = self.fetch_inputs()
        chart: list[ProvePageData] = []
        for survey in js_list(self.field("surveys")):
            session_input = {
                **session_input,
                "startDate": from_unix(js_prop(survey, "createdAt")),
                "endDate": from_unix(js_prop(survey, "confirmedEndSessionTimestamp")),
            }
            datum = type(self)(session_input)
            chart.append(datum)
            datum._fetch_daily_activity_charts_data()
        self.data_by_id["dailyActivityChart"] = chart

    def _fetch_daily_activity_charts_data(self) -> None:
        """``_fetchDailyActivityChartsData`` (439-443)."""
        self.fetch_actigraph_records()

    def _fetch_daily_nutrition(self) -> None:
        """``_fetchDailyNutrition`` (361-382): the window's reads, then a chart row per day."""
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_goals()
        self.fetch_user_foods()
        self.fetch_participant()
        self.fetch_weights()
        self.fetch_daily_states()
        chart: list[ProvePageData] = []
        for day_input in self._day_inputs():
            datum = type(self)(day_input)
            chart.append(datum)
            datum._fetch_daily_nutrition_charts_daily_data()
        self.data_by_id["dailyNutritionChart"] = chart

    def _fetch_daily_nutrition_charts_daily_data(self) -> None:
        """``_fetchDailyNutritionChartsDailyData`` (445-450)."""
        self.fetch_user_foods()
        self.fetch_weights()

    def _fetch_daily_summary(self) -> None:
        """``_fetchDailySummary`` (387-410): a nutrition and an activity row per day, then the parent's reads."""
        nutrition: list[ProvePageData] = []
        activity: list[ProvePageData] = []
        for day_input in self._day_inputs():
            nutrition_row = type(self)(day_input)
            nutrition.append(nutrition_row)
            nutrition_row._fetch_daily_summary_nutrition_row()
            activity_row = type(self)(day_input)
            activity.append(activity_row)
            activity_row._fetch_daily_summary_activity_row()
        self.data_by_id["dailyNutrition"] = nutrition
        self.data_by_id["dailyActivity"] = activity
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_goals()
        self.fetch_daily_states()

    def _fetch_daily_summary_activity_row(self) -> None:
        """``_fetchDailySummaryActivityRow`` (452-457)."""
        self.fetch_actigraph_records()
        self.fetch_session_surveys()

    def _fetch_daily_summary_nutrition_row(self) -> None:
        """``_fetchDailySummaryNutritionRow`` (463-468)."""
        self.fetch_weights()
        self.fetch_user_foods()

    def _fetch_week_row(self) -> None:
        """``_fetchWeekRow`` (488-497)."""
        self.fetch_user_settings()
        self.fetch_goals()
        self.fetch_conditions()
        self.fetch_actigraph_records()
        self.fetch_session_surveys()


# --------------------------------------------------------------------------- #
# PAPageView (paPageView.js)
# --------------------------------------------------------------------------- #


class ProvePageView(PageView):
    """``PAPageView`` (``paPageView.js``)."""

    data: ProvePageData

    page_ids: ClassVar[dict[str, str]] = {
        "weekly": "_generate_weekly",
        "dailySummary": "_generate_daily_summary",
        "dailyNutrition": "_generate_daily_nutrition",
        "dailyActivity": "_generate_daily_activity",
    }

    def generate_content(self, page_id: str) -> Any:
        """``generateContent`` (26-32)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            call_page_method(self, name)
        return self.content

    def _generate_weekly(self) -> list[Any]:
        """``_generateWeekly`` (36-42)."""
        self.content = [
            self.generate_participant_information_table(),
            self.generate_weekly_information_table(),
        ]
        return self.content

    def _generate_daily_activity(self) -> list[Any]:
        """``_generateDailyActivity`` (44-56): the charts stay one nested array (``concat`` flattens one level)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_ACTIVITY))
        content.extend(
            [
                self.generate_daily_activity_details_table(),
                self.generate_daily_activity_sessions_table(),
                self.generate_daily_activity_charts(),
            ]
        )
        self.content = content
        return self.content

    def generate_daily_activity_charts(self) -> list[dict[str, Any]]:
        """``generateDailyActivityCharts`` (129-144): a chart per session, titled with its start date."""
        data = self.data
        charts: list[dict[str, Any]] = []
        for datum in data.data_by_id["dailyActivityChart"]:
            content: list[Any] = [
                ChartGoalLine("High", [data.goal_high_intensity]),
                ChartGoalLine("Low", [data.goal_low_intensity]),
            ]
            content.extend(self.generate_chart_data_from(datum.field("a_records")))
            chart = Chart(datum.formatted_start_date, content, Chart.types["actigraph"])
            charts.append(chart.generate_displayed())
        return charts

    def generate_daily_activity_details_table(self) -> dict[str, Any]:
        """``generateDailyActivityDetailsTable`` (149-170)."""
        data = self.data
        rows: list[Any] = [
            TableHeader(
                [
                    "Low Intensity Threshold",
                    "Minutes @ Low",
                    "High Intensity Threshold",
                    "Minutes @ High",
                    "Goal",
                    "Logged Minutes",
                ]
            ),
            TableRow(
                [
                    data.goal_low_intensity,
                    data.low_intensity_minutes,
                    data.goal_high_intensity,
                    data.high_intensity_minutes,
                    data.goal_minutes,
                    data.total_confirmed_minutes,
                ]
            ),
        ]
        title = js_add(js_add(js_add(js_add("Week ", data.week), " Details ("), data.date_range()), ")")
        return Table(title, rows).generate_displayed()

    def generate_daily_activity_sessions_table(self) -> dict[str, Any]:
        """``generateDailyActivitySessionsTable`` (175-205): ``No Sessions``, or one row per session survey."""
        data = self.data
        surveys = data.field("surveys")
        rows: list[Any] = []
        if js_strict_eq(js_prop(surveys, "length"), 0):
            rows.append(TableRow(["No Sessions", "", "", "", "", ""]))
        else:
            rows.append(TableHeader(["Date", "Time", "Minutes @ Low", "Minutes @ High", "LoggedMinutes"]))
            for survey in js_list(surveys):
                created = js_prop(survey, "createdAt")
                date = data.format_date("M/D/YYYY", created)
                start = data.format_date("hh:mm a", created)
                end = data.format_date("hh:mm a", js_prop(survey, "confirmedEndSessionTimestamp"))
                rows.append(
                    TableRow(
                        [
                            date,
                            f"{start} - {end}",
                            js_prop(survey, "lowIntensityMins"),
                            js_prop(survey, "highIntensityMins"),
                            js_prop(survey, "minutesWalkingSession"),
                        ]
                    )
                )
        title = js_add(js_add("Week ", data.week), " Sessions")
        return Table(title, rows).generate_displayed()

    def _generate_daily_nutrition(self) -> list[Any]:
        """``_generateDailyNutrition`` (72-90): each table and chart is an object, so ``concat`` appends it."""
        data = self.data
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_NUTRITION))
        content.append(self.generate_daily_nutrition_details_table())
        content.append(self.generate_daily_nutrition_meals_table())
        content.append(
            self.generate_daily_nutrition_chart_for(data.goal_calories, "Calories", "Avg Calories - ", "calories", "cals")
        )
        content.append(
            self.generate_daily_nutrition_chart_for(data.goal_fat, "Fat Grams", "Avg Fat Grams - ", "fat", "grams")
        )
        content.append(
            self.generate_daily_nutrition_chart_for(
                data.goal_protein, "Protein Grams", "Avg Protein Grams - ", "protein", "grams"
            )
        )
        content.append(
            self.generate_daily_nutrition_chart_for(
                data.goal_weight, "Weight", js_add("Current Weight - ", data.weight), "weight", "lbs", False
            )
        )
        self.content = content
        return self.content

    def generate_daily_nutrition_details_table(self) -> dict[str, Any]:
        """``generateDailyNutritionDetailsTable`` (210-231).

        ``latestWeight`` is the weight object (or -1), so frame's differences
        read ``NaN`` whenever a weight exists.
        """
        data = self.data
        rows: list[Any] = [
            TableHeader(["Wt Goal", "Tot Wt Lost", "Wt Loss To Go", "Cal Goal", "Fat Goal", "Protein Goal"]),
            TableRow(
                [
                    js_add(data.goal_weight, " lbs"),
                    js_add(js_sub(data.latest_weight, data.start_weight), " lbs"),
                    js_add(js_sub(data.latest_weight, data.goal_weight), " lbs"),
                    js_add(data.goal_calories, " cals"),
                    js_add(data.goal_fat, " g"),
                    js_add(data.goal_protein, " g"),
                ]
            ),
        ]
        title = js_add(js_add(js_add(js_add("Week ", data.week), " Details ("), data.date_range()), ")")
        return Table(title, rows).generate_displayed()

    def generate_daily_nutrition_meals_table(self) -> dict[str, Any]:
        """``generateDailyNutritionMealsTable`` (236-265): ``No Food``, or one row per food."""
        data = self.data
        foods = data.field("foods")
        rows: list[Any] = []
        if js_strict_eq(js_prop(foods, "length"), 0):
            rows.append(TableRow(["No Food", "", "", "", "", ""]))
        else:
            rows.append(TableHeader(["Day & Date", "Time", "Food", "Calories", "Fat Grams", "Protein"]))
            for food in js_list(foods):
                eaten_at = js_prop(food, "eatenAt")
                rows.append(
                    TableRow(
                        [
                            data.format_date("dddd L", eaten_at),
                            data.format_date("hh:mm a", eaten_at),
                            js_prop(food, "name"),
                            js_add(js_parse_int(js_prop(food, "calories")), " cal"),
                            js_add(js_parse_int(js_prop(food, "fat")), " g"),
                            js_add(js_parse_int(js_prop(food, "protein")), " g"),
                        ]
                    )
                )
        title = js_add(js_add("Week ", data.week), " Meals by Day")
        return Table(title, rows).generate_displayed()

    def generate_daily_nutrition_chart_for(
        self,
        goal: Any,
        title: str,
        subtitle_base: Any,
        metric: str,
        measurement: str,
        do_avg: bool = True,
    ) -> dict[str, Any]:
        """``generateDailyNutritionChartFor`` (280-302): a line chart over the chart rows.

        Each point is labelled ``ddd`` of the row's start; the average is
        ``parseInt(sum / days)``.
        """
        from ..couch import unix_or_nan

        data = self.data
        heading = js_add(js_add(js_add(js_add(js_add("Week ", data.week), " Goal - "), goal), " "), measurement)
        content: list[Any] = [ChartSubtitle(heading), ChartSubtitle(subtitle_base)]
        daily = data.data_by_id["dailyNutritionChart"]
        content.append(ChartGoalLine("Goal", [data.fetch_goal_for(metric)] * len(daily)))
        total: Any = 0.0
        for datum in daily:
            label = datum.format_date("ddd", unix_or_nan(datum.start_date))
            value = getattr(datum, metric)
            total = js_add(total, value)
            content.append(ChartData(label, [label, value]))
        if do_avg:
            average = js_parse_int(js_div(total, len(daily)))
            subtitle = content[1]
            subtitle.title = js_add(subtitle.title, js_add(js_add(average, " "), measurement))
        return Chart(title, content, Chart.types["line"]).generate_displayed()

    def _generate_daily_summary(self) -> list[Any]:
        """``_generateDailySummary`` (58-70).

        ``[].concat([table], tabs, [nutrition, activity, charts])``: the
        charts stay one nested array, as ``concat`` flattens one level.
        """
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_SUMMARY))
        content.extend(
            [
                self.generate_daily_summary_nutrition_table(),
                self.generate_daily_summary_activity_table(),
                self.generate_daily_summary_charts(),
            ]
        )
        self.content = content
        return self.content

    def generate_chart_data_from(self, a_records: Any) -> list[ChartData]:
        """``generateChartDataFrom`` (114-123): a point per record at its local time, intensity or -1.

        ``fetchLocalTimeString()`` (``actigraphRecord.js`` 107-109) is
        ``new Moment(this.timestampSubjectTZ).format('hh:mm a')``.
        """
        content: list[ChartData] = []
        for record in js_list(a_records):
            title = format_moment(from_value(js_prop(record, "timestampSubjectTZ")), "hh:mm a")
            intensity = js_prop(record, "intensity")
            content.append(ChartData(title, [title, intensity if js_truthy(intensity) else -1]))
        return content

    def generate_daily_summary_activity_table(self) -> dict[str, Any]:
        """``generateDailySummaryActivityTable`` (316-341): one row per day."""
        rows: list[Any] = [
            TableHeader(
                ["Date", "Number of Sessions", "Minutes @ Low", "Minutes @ High", "Logged Minutes", "Steps"]
            )
        ]
        for datum in self.data.data_by_id["dailyActivity"]:
            rows.append(
                TableRow(
                    [
                        datum.formatted_start_date,
                        datum.num_sessions,
                        datum.low_intensity_minutes,
                        datum.high_intensity_minutes,
                        datum.total_confirmed_minutes,
                        datum.total_confirmed_steps,
                    ]
                )
            )
        title = js_add(js_add("Week ", self.data.week), " - Day by Day Activity Summary")
        return Table(title, rows).generate_displayed()

    def generate_daily_summary_charts(self) -> list[dict[str, Any]]:
        """``generateDailySummaryCharts`` (347-354): a chart per day."""
        return [self.generate_daily_summary_chart_for(datum) for datum in self.data.data_by_id["dailyActivity"]]

    def generate_daily_summary_chart_for(self, datum: ProvePageData) -> dict[str, Any]:
        """``generateDailySummaryChartFor`` (361-370): the day's Actigraph, the parent's goal lines."""
        content: list[Any] = [
            ChartSubtitle(datum.formatted_start_date),
            ChartGoalLine("High", [self.data.goal_high_intensity]),
            ChartGoalLine("Low", [self.data.goal_low_intensity]),
        ]
        content.extend(self.generate_chart_data_from(datum.field("a_records")))
        return Chart("24 Hour Actigraph", content, Chart.types["actigraph"]).generate_displayed()

    def generate_daily_summary_nutrition_table(self) -> dict[str, Any]:
        """``generateDailySummaryNutritionTable`` (376-400): one row per day."""
        rows: list[Any] = [TableHeader(["Date", "Weight", "Calories", "Fat", "Protein"])]
        for datum in self.data.data_by_id["dailyNutrition"]:
            rows.append(
                TableRow(
                    [
                        datum.formatted_start_date,
                        js_add(js_add(datum.weight, " lbs"), datum.weight_type),
                        datum.calories,
                        js_add(datum.fat, " g"),
                        js_add(datum.protein, " g"),
                    ]
                )
            )
        title = js_add(js_add("Week ", self.data.week), " - Day by Day Nutrition Summary")
        return Table(title, rows).generate_displayed()

    def generate_tabbed_controls(self, current: str) -> list[dict[str, Any]]:
        """``generateTabbedControls`` (442-445) over prove's ``DailyControl`` (503-573)."""
        data = self.data
        tabs = (
            (_SUMMARY, data.daily_summary_page_id),
            (_NUTRITION, data.daily_nutrition_page_id),
            (_ACTIVITY, data.daily_activity_page_id),
        )
        return daily_controls(data, current, tabs)

    def generate_add_goal_button(self) -> Button:
        """``generateAddGoalButton`` (98-107): reads the participant's ``studyId`` and ``couchId``, links ``goals/add``."""
        participant = self.data.field("participant")
        js_prop(participant, "studyId")
        js_prop(participant, "couchId")
        return Button("Add Goal", [Link("addGoal", "GET", "goals/add")])

    def generate_participant_information_table(
        self, has_add_butt: bool = True, has_start_butt: bool = True
    ) -> dict[str, Any]:
        """``generateParticipantInformationTable`` (407-424)."""
        data = self.data
        rows: list[Any] = []
        if has_add_butt and not js_strict_eq(data.group, 0):
            rows.append(self.generate_add_goal_button())
        if has_start_butt and js_strict_eq(data.group, 0):
            rows.append(self.generate_start_intervention_button())
        rows.append(TableHeader(["Participant Num", "Condition", "Call?"]))
        participant = data.field("participant")
        should_call = data.should_call
        condition = data.condition
        rows.append(TableRow([js_prop(participant, "participantNumber"), condition, should_call]))
        return Table("Participant Information", rows).generate_displayed()

    def generate_start_intervention_button(self) -> Button:
        """``generateStartInterventionButton`` (430-434)."""
        return Button("Start Intervention", [Link("startIntervention", "GET", "device")])

    def generate_weekly_information_table(self) -> dict[str, Any]:
        """``generateWeeklyInformationTable`` (451-470)."""
        rows: list[Any] = [
            TableHeader(
                [
                    "Week Num",
                    "Date Range",
                    "Total Logged",
                    "Low Min.",
                    "High Min.",
                    "Goal",
                    "Steps",
                    "Weight Delta",
                ]
            )
        ]
        for datum in self.data.data_by_id["weekly"]:
            rows.append(self.generate_week_row_from(datum))
        return Table("Weekly Breakdown", rows).generate_displayed()

    def generate_week_row_from(self, data: ProvePageData) -> TableRow:
        """``generateWeekRowFrom`` (477-495): the week's row, linking its daily summary."""
        pid = js_prop(self.data.field("participant"), "couchId")
        start = format_moment(from_value(data.start_date), "YYYY-MM-DD")
        end = format_moment(from_value(data.end_date), "YYYY-MM-DD")
        page_id = self.data.daily_summary_page_id
        href = js_add(f"/pages/{page_id}?owner=", pid) + f"&startDate={start}&endDate={end}"
        link = Link("dailySummary", "GET", href)
        displayed = [
            data.week,
            data.date_range(),
            data.total_confirmed_minutes,
            data.low_intensity_minutes,
            data.high_intensity_minutes,
            data.goal_minutes,
            data.total_steps,
            data.weight_delta,
        ]
        return TableRow(displayed, [link])


class ProvePageController(PageController):
    """``PAPageController`` (``paPageController.js``)."""

    namespace = "pa"
    rel_href = "/rels/prove/rel"
    page_data_cls = ProvePageData
    page_view_cls = ProvePageView
