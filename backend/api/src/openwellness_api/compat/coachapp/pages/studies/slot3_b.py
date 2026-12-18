"""fitForSurgery: frame's FIT4SURGERY study page controller (D-26 slot 3, 11-16).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/fitForSurgery/``:

* ``fitForSurgeryPageContoller.js`` (18 lines, frame's spelling): namespace
  ``fitForSurgery``, relHref ``/rels/fitForSurgery/rel``,
  :class:`FitForSurgeryPageData` and :class:`FitForSurgeryPageView`;
* ``fitForSurgeryPageData.js`` (484 lines): a copy of myActivity's
  ``maPageData.js`` (its own header still says "MyActivity PageView") with
  the survey and step getters (88-379) added, no ``participants`` page id,
  no ``fetchGoals`` override, and survey results and activities in the row
  fetches;
* ``fitForSurgeryPageView.js`` (207 lines): one generator per page id
  (32-79) and the table and chart helpers (83-205).

Page ids (``pageIDs``, in frame's order): ``weekly``, ``dailySummary``. The
PageView also maps ``participants`` to ``_generateParticipants``, but the
PageData has no such page id, so ``participantData`` is never set and the
view's ``for..of`` over ``undefined`` throws ``TypeError``: frame answers
``participants`` with D-12's 400 (``step=page_view``).

So :class:`FitForSurgeryPageData` subclasses :mod:`.slot2_b`'s
:class:`MyActivityPageData` and keeps what frame's copy keeps unchanged: the
constructor's fields and conditional dates (``startDate`` and ``endDate``
only when ``input.startDate`` is truthy, ``endDate`` with no
``endOf('day')``), ``isInactive``, ``location``, ``percentGoalComplete``,
``randomization``, ``randomizationWeek``, ``wave``, ``calculatedweek``,
``fetchInputs``, ``fetchFor``, ``_validateInputFor``, ``_fetchWeekly`` and
``_fetchDaily`` (whose rows are ``type(self)(...)``, frame's ``new
fitForSurgeryPageData(...)``). It overrides:

* the page ids (28-33): ``weekly`` and ``dailySummary`` only;
* ``fetchGoals``: the base reader (``Goal.fetchObjectForParticipant``, an
  object keyed by each goal's local start date), not myActivity's list;
* the row fetches (465-481): the day row reads Fitbit records, activities
  and survey results; the week row goals, conditions, Fitbit records,
  activities and survey results.

Reads. fitForSurgery has no statement of its own: every read is a base
PageData reader (survey results through ``N1QL_SURVEY_RESULTS``, 11-20).
``goalTypeOn`` (247-362) is the same text as ``ftmbDaily.js``'s, so it calls
:func:`..ftmb.goal_type_label`.

Moments of activity dates. ``combinedSteps`` and ``averageDailySteps`` key
an activity by ``Moment(act.date).format('YYYY-MM-DD')``. ``act.date`` is
unix **seconds** and ``Moment(number)`` reads milliseconds, so every
activity lands on a January 1970 date (``1970-01-18`` for December 2019 in
America/Chicago): manual steps never meet a day's goal in ``daysGoalMet``,
and each such date counts as one more day in ``averageDailySteps``. Kept as
frame has it.

frame starts each page's reads together (``Promise.all``) and the rows'
reads alongside the parent's; here they run in code order, so the step a
failure names is the first failing read in that order. Every read only
reads.
"""

from __future__ import annotations

from typing import Any, ClassVar, Final, cast

from .....event_handlers.hapi import js_string
from ....shared.joi import MISSING
from ...summary import js_add
from ..components import Chart, ChartData, ChartSubtitle, Table, TableHeader, TableRow, js_truthy
from ..controller import PageController
from ..couch import js_string_key
from ..ftmb import goal_type_label, js_ge
from ..link import Link
from ..moment import add_days, format_moment, from_value
from ..page_data import PageData, js_keys, js_prop, to_fixed
from ..page_view import PageView
from . import call_page_method, js_div, js_list, js_strict_eq, moment_input, page_method
from .slot2_b import MyActivityPageData

__all__ = [
    "FIT_FOR_SURGERY_KEY",
    "FitForSurgeryPageController",
    "FitForSurgeryPageData",
    "FitForSurgeryPageView",
]

FIT_FOR_SURGERY_KEY: Final = "fitForSurgery"

# fitForSurgeryPageView.js metric names (the ``d[metric]`` getters) and their attributes.
_METRICS: Final[dict[str, str]] = {
    "fitbitMVPAMinutes": "fitbit_mvpa_minutes",
    "totalSteps": "total_steps",
    "averageSymptomRating": "average_symptom_rating",
}


def _lookup(obj: Any, key: str) -> Any:
    """``obj[key]`` on an object keyed by ``YYYY-MM-DD``: ``TypeError`` on ``null``/``undefined``."""
    if obj is None or obj is MISSING:
        raise TypeError(f"Cannot read properties of {js_string(obj)} (reading '{key}')")
    if isinstance(obj, dict):
        return obj.get(key, MISSING)
    return MISSING


def _is_js_object(value: Any) -> bool:
    """``typeof value === 'object'``: ``null``, an object or an array."""
    return value is None or isinstance(value, (dict, list))


class FitForSurgeryPageData(MyActivityPageData):
    """``fitForSurgeryPageData`` (``fitForSurgeryPageData.js``)."""

    survey_results: Any

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (11-34): myActivity's, without the ``participants`` page id."""
        super().__init__(page_input)
        self.page_ids = {
            self.weekly_page_id: "_fetch_weekly",
            self.daily_page_id: "_fetch_daily",
        }

    # ----------------------------------------------------------------- reads

    # fitForSurgery does not override fetchGoals: the base reader, an object
    # keyed by each goal's local start date (pageData.js 691-698).
    fetch_goals = PageData.fetch_goals

    # ----------------------------------------------------------------- getters

    def _survey(self, date: str) -> Any:
        """``this.surveyResults[date]``."""
        return _lookup(self.field("survey_results"), date)

    def is_self_selected(self, date: str) -> str:
        """``isSelfSelected(date)`` (93-95): ``'Y'`` when the day's survey is an object (``null`` too)."""
        return "Y" if _is_js_object(self._survey(date)) else "N"

    def steps_based_on(self, date: str) -> Any:
        """``stepsBasedOn(date)`` (102-105): the survey's ``calculatedSteps``, else ``'-'``."""
        survey = self._survey(date)
        return js_prop(survey, "calculatedSteps") if js_truthy(survey) else "-"

    def steps_goal_on(self, date: str) -> Any:
        """``stepsGoalOn(date)`` (111-114): the goal's ``steps``, else ``'-'``."""
        goal = _lookup(self.field("goals"), date)
        return js_prop(goal, "steps") if js_truthy(goal) else "-"

    def symptom_rating_on(self, date: str) -> Any:
        """``symptomRatingOn(date)`` (120-123): the survey's ``symptomRating``, else ``'-'``."""
        survey = self._survey(date)
        return js_prop(survey, "symptomRating") if js_truthy(survey) else "-"

    def _activity_day(self, activity: Any) -> str:
        """``Moment(act.date).format('YYYY-MM-DD')``: ``act.date`` (seconds) read as milliseconds."""
        return format_moment(moment_input(js_prop(activity, "date"), self.cb_admin), "YYYY-MM-DD")

    @property
    def average_daily_steps(self) -> Any:
        """``averageDailySteps`` (129-159): total steps over the days with data, at most 7.

        The Fitbit days count first; activity days only when fewer than 7.
        The average is ``toFixed(0)`` text, or the number ``0`` with no day.
        """
        num_days = 0
        date_to_obj: dict[str, Any] = {}
        for record in js_list(self.field("fitbit_records")):
            key = js_string_key(js_prop(record, "fitbitDate"))
            if key in date_to_obj:
                date_to_obj[key] = js_add(date_to_obj[key], js_prop(record, "steps"))
            else:
                date_to_obj[key] = js_prop(record, "steps")
                num_days += 1
        if num_days < 7:
            for activity in js_list(self.field("activities")):
                key = self._activity_day(activity)
                if key in date_to_obj:
                    date_to_obj[key] = js_add(date_to_obj[key], js_prop(activity, "steps"))
                else:
                    date_to_obj[key] = js_prop(activity, "steps")
                    num_days += 1
        divisor = min(num_days, 7)
        avg: Any = 0 if divisor == 0 else to_fixed(js_div(self.total_steps, divisor), 0)
        return js_add(js_add(js_add(avg, " over "), divisor), " days")

    @property
    def combined_steps(self) -> dict[str, Any]:
        """``combinedSteps`` (164-180): Fitbit steps by ``fitbitDate`` (a later record replaces), plus activities."""
        date_to_obj: dict[str, Any] = {}
        for record in js_list(self.field("fitbit_records")):
            date_to_obj[js_string_key(js_prop(record, "fitbitDate"))] = js_prop(record, "steps")
        for activity in js_list(self.field("activities")):
            key = self._activity_day(activity)
            if key in date_to_obj:
                date_to_obj[key] = js_add(date_to_obj[key], js_prop(activity, "steps"))
            else:
                date_to_obj[key] = js_prop(activity, "steps")
        return date_to_obj

    @property
    def days_goal_met(self) -> int:
        """``daysGoalMet`` (186-201): days of ``dateRangeArr`` whose combined steps reach the goal.

        A day with no steps, 0 steps or a goal of 0 (no goal) is skipped;
        the comparison is JavaScript's ``>=``.
        """
        days_met = 0
        combined = self.combined_steps
        for day in self.date_range_arr:
            goal = _lookup(self.field("goals"), day)
            steps = combined.get(day, MISSING)
            steps_goal = 0 if goal is MISSING else js_prop(goal, "steps")
            if js_strict_eq(steps, 0) or js_strict_eq(steps_goal, 0) or steps is MISSING:
                continue
            if js_ge(steps, steps_goal):
                days_met += 1
        return days_met

    @property
    def date_range_arr(self) -> list[str]:
        """``dateRangeArr`` (207-216): each ``YYYY-MM-DD`` from ``startDate`` while before ``endDate``.

        The end is exclusive (``cur < end``), unlike the base ``datesByDay``.
        """
        current = moment_input(self.field("start_date"), self.cb_admin)
        end = moment_input(self.field("end_date"), self.cb_admin)
        dates: list[str] = []
        while current is not None and end is not None and current < end:
            dates.append(format_moment(current, "YYYY-MM-DD"))
            current = add_days(current, 1)
        return dates

    def _survey_values(self) -> list[Any]:
        """``Object.values(this.surveyResults)`` (``TypeError`` on ``undefined``)."""
        surveys = self.field("survey_results")
        if not isinstance(surveys, dict):
            raise TypeError("Cannot convert undefined or null to object")
        return [surveys[key] for key in js_keys(surveys)]

    @property
    def num_surveys(self) -> int:
        """``numSurveys`` (222-224)."""
        return len(self._survey_values())

    @property
    def average_symptom_rating(self) -> str:
        """``averageSymptomRating`` (230-245): ``toFixed(2)`` of the mean rating, else ``'0.0'``."""
        rating: Any = 0
        days = 0
        for survey in self._survey_values():
            if survey is not None:
                rating = js_add(rating, js_prop(survey, "symptomRating"))
                days += 1
        if days > 0:
            return to_fixed(js_div(rating, days), 2)
        return "0.0"

    def goal_type_on(self, date: str) -> Any:
        """``goalTypeOn(date)`` (247-362): ``null`` unless the day's survey is an object.

        A ``null`` survey passes ``typeof``, then throws ``TypeError``.
        """
        survey = self._survey(date)
        if not _is_js_object(survey):
            return None
        return goal_type_label(survey)

    # ------------------------------------------------------------ row fetches

    def _fetch_daily_row(self) -> None:
        """``_fetchDailyRow`` (465-471)."""
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_survey_results()

    def _fetch_week_row(self) -> None:
        """``_fetchWeekRow`` (473-481)."""
        self.fetch_goals()
        self.fetch_conditions()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_survey_results()


class FitForSurgeryPageView(PageView):
    """``fitForSurgeryPageView`` (``fitForSurgeryPageView.js``)."""

    data: FitForSurgeryPageData

    page_ids: ClassVar[dict[str, str]] = {
        "participants": "_generate_participants",
        "weekly": "_generate_weekly",
        "dailySummary": "_generate_daily",
    }

    def generate_content(self, page_id: str) -> Any:
        """``generateContent`` (22-28)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            call_page_method(self, name)
        return self.content

    # ------------------------------------------------------------------ pages

    def _generate_participants(self) -> dict[str, Any]:
        """``_generateParticipants`` (32-61).

        The PageData has no ``participants`` page id, so ``participantData``
        is ``undefined`` and the ``for..of`` throws ``TypeError``. The rows
        below are frame's, never reached.
        """
        table_content: list[Any] = [
            TableHeader(
                ["Participant Number", "Coach", "Week", "Inactive?", "Surveys", "Steps", "MVPA", "Symptom Ratings"]
            )
        ]
        for p_data in js_list(self.data.field("participant_data")):
            table_content.append(
                TableRow(
                    [
                        p_data.participant_num,
                        p_data.coach_last_first_name,
                        p_data.week,
                        p_data.is_inactive,
                        p_data.fitbit_steps,
                        p_data.total_mvpa_minutes,
                    ]
                )
            )
        content = Table("", table_content).generate_displayed()
        self.content = cast(Any, content)
        return content

    def _generate_weekly(self) -> list[Any]:
        """``_generateWeekly`` (63-69)."""
        self.content = [
            self._generate_participant_information_table(),
            self._generate_weekly_table(),
            self._generate_weekly_chart("Physical Activity", "TOTAL MVPA PER WEEK", "fitbitMVPAMinutes"),
            self._generate_weekly_chart("Steps", "TOTAL STEPS PER WEEK", "totalSteps"),
        ]
        return self.content

    def _generate_daily(self) -> list[Any]:
        """``_generateDaily`` (71-79)."""
        self.content = [
            self._generate_participant_information_table(),
            self._generate_daily_table(),
            self._generate_daily_chart("Symptom", "SYMPTOM RATING BY DAY", "averageSymptomRating"),
            self._generate_daily_chart("Steps", "TOTAL STEPS PER DAY", "totalSteps"),
            self._generate_daily_chart("MVPA", "FITBIT MVPA BY DAY", "fitbitMVPAMinutes"),
        ]
        return self.content

    # ---------------------------------------------------------------- helpers

    def _generate_participant_information_table(self) -> dict[str, Any]:
        """``_generateParticipantInformationTable`` (83-98)."""
        d = self.data
        table_content: list[Any] = [
            TableHeader(["Participant Number", "Coach", "Site"]),
            TableRow([d.participant_num, d.coach_last_first_name, d.location]),
        ]
        return Table("Participant Information", table_content).generate_displayed()

    def _generate_weekly_table(self) -> dict[str, Any]:
        """``_generateWeeklyTable`` (102-132): a row per week, linking its daily summary."""
        data = self.data
        table_content: list[Any] = [
            TableHeader(["Week", "Date", "Days Goal Met", "MVPA", "Avg. Daily Steps", "Avg. Symptom Rating"])
        ]
        rows = js_list(data.data_by_id.get(data.weekly_page_id, MISSING))
        pid = js_prop(data.field("participant"), "couchId")
        for d in rows:
            comparedate = js_prop(data.field("settings"), "startDate")
            start = format_moment(from_value(d.field("start_date")), "YYYY-MM-DD")
            end = format_moment(from_value(d.field("end_date")), "YYYY-MM-DD")
            href = f"/pages/{data.daily_page_id}?owner={js_string(pid)}&startDate={start}&endDate={end}"
            link = Link("daily", "GET", href)
            table_content.append(
                TableRow(
                    [
                        d.calculatedweek(comparedate),
                        d.date_range(),
                        d.days_goal_met,
                        d.total_mvpa_minutes,
                        d.average_daily_steps,
                        d.average_symptom_rating,
                    ],
                    [link],
                )
            )
        return Table("Weekly", table_content).generate_displayed()

    @staticmethod
    def _chart(title: str, subtitle: str, line: bool, points: list[tuple[Any, Any]]) -> dict[str, Any]:
        """``new Chart(title, [ChartSubtitle, ChartData...], type)``."""
        content: list[Any] = [ChartSubtitle(subtitle)]
        content.extend(ChartData(label, [label, value]) for label, value in points)
        chart_type = Chart.types["line"] if line else Chart.types["bar"]
        return Chart(title, content, chart_type).generate_displayed()

    def _generate_weekly_chart(self, title: str, subtitle: str, metric: str) -> dict[str, Any]:
        """``_generateWeeklyChart`` (134-150): a point per week row, labelled by its ``week``; Line for MVPA."""
        points = [(d.week, getattr(d, _METRICS[metric])) for d in js_list(self.data.data_by_id.get("weekly", MISSING))]
        return self._chart(title, subtitle, metric == "fitbitMVPAMinutes", points)

    def _generate_daily_table(self) -> dict[str, Any]:
        """``_generateDailyTable`` (154-184): a row per day of the parent's ``datesByDay``."""
        data = self.data
        table_content: list[Any] = [
            TableHeader(
                [
                    "Date",
                    "Goal",
                    "Goal Type",
                    "Self Selected?",
                    "Fitbit Steps",
                    "Manual Steps",
                    "Steps based On",
                    "Symptom Rating",
                ]
            )
        ]
        for d in js_list(data.data_by_id.get("dailyTable", MISSING)):
            date = d.format_date("YYYY-MM-DD", d._unix("start_date"))
            table_content.append(
                TableRow(
                    [
                        date,
                        d.steps_goal_on(date),
                        d.goal_type_on(date),
                        d.is_self_selected(date),
                        d.fitbit_steps,
                        d.manual_steps,
                        d.steps_based_on(date),
                        d.symptom_rating_on(date),
                    ]
                )
            )
        title = f"Day By Day Breakdown - Week {js_string(data.week)} ({data.date_range()})"
        return Table(title, table_content).generate_displayed()

    def _generate_daily_chart(self, title: str, subtitle: str, metric: str) -> dict[str, Any]:
        """``_generateDailyChart`` (186-205): a point per day, labelled ``ddd``; Line for symptoms and MVPA."""
        points = [
            (d.format_date("ddd", d._unix("start_date")), getattr(d, _METRICS[metric]))
            for d in js_list(self.data.data_by_id.get("dailyTable", MISSING))
        ]
        line = metric in ("averageSymptomRating", "fitbitMVPAMinutes")
        return self._chart(title, subtitle, line, points)


class FitForSurgeryPageController(PageController):
    """``fitForSurgeryPageController`` (``fitForSurgeryPageContoller.js``)."""

    namespace = FIT_FOR_SURGERY_KEY
    rel_href = "/rels/fitForSurgery/rel"
    page_data_cls = FitForSurgeryPageData
    page_view_cls = FitForSurgeryPageView
