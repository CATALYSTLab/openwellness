"""fitForTreatment: frame's FIT4TREATMENT study page controller (D-26 overflow, 11-22).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/fitForTreatment/``:

* ``fitForTreatmentPageController.js`` (18 lines): namespace
  ``fitForTreatment``, relHref ``/rels/fitForTreatment/rel``,
  :class:`FitForTreatmentPageData` and :class:`FitForTreatmentPageView`;
* ``fitForTreatmentPageData.js`` (634 lines): fitForSurgery's PageData
  (itself myActivity's) with the dates always set, its own ``calculatedweek``,
  the participants list over the last 21 days, ``condition(type)``, the
  condition read of every condition (``Condition.fetchForParticipant``) and
  ``Moment.unix`` for activity dates;
* ``fitForTreatmentPageView.js`` (299 lines): one generator per page id and
  the table and chart helpers.

Page ids (``pageIDs``, in frame's order): ``participants``, ``weekly``,
``dailySummary``, ``info``.

So :class:`FitForTreatmentPageData` subclasses :mod:`.slot3_b`'s
:class:`FitForSurgeryPageData` and keeps what frame's copy keeps unchanged
(``isInactive``, ``location``, ``percentGoalComplete``, ``wave``, the survey
and step getters, ``daysGoalMet``, ``dateRangeArr``, ``goalTypeOn``,
``fetchInputs``, ``fetchFor``, the day and week row fetches and the base
``fetchGoals``). It overrides:

* the constructor (11-40): ``startDate`` and ``endDate`` are always
  ``Moment(input.<date>)`` (now when absent), and the four page ids;
* the activity day (195, 226): ``Moment.unix(act.date)``, not fitForSurgery's
  ``Moment(act.date)``;
* ``fetchConditions`` and ``latestCondition`` (432-450): every condition of
  the owner through :func:`.slot2_a.conditions_for_participant`, raw rows
  ``createdAt`` descending, and the LAST row's ``spring`` (the earliest);
* ``calculatedweek`` (419-430): whole UTC iso weeks from ``currentDate`` to
  this row's ``startDate``, plus 1; ``"error"`` with no settings;
* ``_validateInputFor`` (507-531), ``_fetchWeekly`` and ``_fetchDaily``
  (which also read the Fitbit record, and give the week rows the parent's
  settings), ``_fetchInfo``, ``_fetchParticipants`` and
  ``_fetchParticipantRow``.

Reads. fitForTreatment adds no statement and no view read: the condition read
is :data:`.slot2_a.N1QL_CONDITIONS_FOR_PARTICIPANT` (11-15), and the others
are base PageData readers. The participants page calls
:meth:`..page_data.PageData.fetch_participants_paged` with the route's
``studyId``, so only that study's participants are listed.

Child rows. frame builds week, day and participant rows from ``{owner,
startDate, endDate}`` alone; each row here also gets the parent's
``cb_admin`` (:meth:`.slot2_b.MyActivityPageData._row`).

frame starts each page's reads together (``Promise.all``) and the rows'
reads alongside the parent's; here they run in code order, so the step a
failure names is the first failing read in that order. Every read only
reads.
"""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any, ClassVar, Final

from .....event_handlers.hapi import js_string
from ....shared.joi import MISSING
from ...summary import js_add
from ..components import Paging, Table, TableHeader, TableRow, js_truthy
from ..controller import PageController
from ..ftmb import js_ge
from ..link import Link
from ..moment import (
    add_days,
    end_of_day,
    end_of_isoweek,
    format_moment,
    from_unix,
    from_value,
    start_of_day,
    start_of_isoweek,
    to_utc,
    unix,
)
from ..page_data import js_prop, to_fixed
from . import PageInputError, js_div, js_list, js_strict_eq, moment_input
from .slot2_a import conditions_for_participant
from .slot3_b import _METRICS, FitForSurgeryPageData, FitForSurgeryPageView

__all__ = [
    "FIT_FOR_TREATMENT_KEY",
    "FitForTreatmentPageController",
    "FitForTreatmentPageData",
    "FitForTreatmentPageView",
]

FIT_FOR_TREATMENT_KEY: Final = "fitForTreatment"

# fitForTreatmentPageData.js 118-131: the condition fields condition(type) reads.
_CONDITION_TYPES: Final = ("appGroup", "coaching", "hasEmr", "hasPartner")

_WEEK: Final = timedelta(weeks=1)


class FitForTreatmentPageData(FitForSurgeryPageData):
    """``fitForTreatmentPageData`` (``fitForTreatmentPageData.js``)."""

    items: Any
    pages: Any

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (11-40): the dates are always set; four page ids."""
        super().__init__(page_input)
        page_input = page_input if page_input is not None else {}
        deps = page_input.get("cbAdmin", MISSING)
        self.start_date = moment_input(page_input.get("startDate", MISSING), deps)
        self.end_date = moment_input(page_input.get("endDate", MISSING), deps)
        self.info_page_id = "info"
        self.page_ids = {
            self.participants_id: "_fetch_participants",
            self.weekly_page_id: "_fetch_weekly",
            self.daily_page_id: "_fetch_daily",
            self.info_page_id: "_fetch_info",
        }

    # ----------------------------------------------------------------- getters

    @property
    def todays_steps(self) -> Any:
        """``todaysSteps`` (62-75): today's combined steps (0 for 0 or none), ``'-'`` with no entry.

        Today is ``Moment(new Date().toISOString())``: the clock's instant
        on the process zone's calendar.
        """
        today = format_moment(moment_input(MISSING, self.cb_admin), "YYYY-MM-DD")
        combined = self.combined_steps
        if today in combined:
            steps = combined[today]
            if js_strict_eq(steps, 0) or steps is MISSING:
                return 0
            return steps
        return "-"

    @property
    def twentyone_day_avg_steps(self) -> Any:
        """``twentyoneDayAvgSteps`` (81-90): ``(sum of steps / 21).toFixed(2)``, 0 with no record."""
        combined = self.combined_activity
        if len(combined) == 0:
            return 0
        total: Any = 0
        for record in combined:
            total = js_add(total, js_prop(record, "steps"))
        return to_fixed(js_div(total, 21), 2)

    @property
    def twentyone_day_proportion(self) -> int:
        """``twentyoneDayProportion`` (96-107): records with ``steps >= 5000``, 0 with none."""
        combined = self.combined_activity
        if len(combined) == 0:
            return 0
        return sum(1 for record in combined if js_ge(js_prop(record, "steps"), 5000))

    def condition(self, type_: Any) -> str:
        """``condition(type)`` (113-133): ``"True"`` when the latest condition's ``type`` is truthy.

        ``"No Condition"`` when there is none (``null``); ``'-'`` otherwise,
        a ``spring``-less row included.
        """
        latest = self.latest_condition
        if js_truthy(latest):
            for name in _CONDITION_TYPES:
                if js_strict_eq(type_, name) and js_truthy(js_prop(latest, name)):
                    return "True"
        elif latest is None:
            return "No Condition"
        return "-"

    def _activity_day(self, activity: Any) -> str:
        """``Moment.unix(act.date).format('YYYY-MM-DD')`` (195, 226)."""
        return format_moment(from_unix(js_prop(activity, "date")), "YYYY-MM-DD")

    @property
    def fitbit_steps_on_day(self) -> Any:
        """``fitbitStepsOnDay`` (204-212): the records' steps summed from 0, ``'-'`` with none."""
        records = js_list(self.field("fitbit_records"))
        if len(records) == 0:
            return "-"
        total: Any = 0
        for record in records:
            total = js_add(total, js_prop(record, "steps"))
        return total

    def calculatedweek(self, start_date: Any) -> Any:
        """``calculatedweek(currentDate)`` (419-430): ``"error"`` with no settings.

        ``start_date`` is frame's ``currentDate`` (the view passes the
        settings' ``startDate``), named as the base method names it.

        ``Moment(this.startDate).utc().startOf('isoWeek')`` diffed in whole
        weeks (truncated) from ``Moment.unix(currentDate).utc()
        .startOf('isoWeek')``, plus 1; ``NaN`` with an invalid date.
        """
        if self.field("settings") is MISSING:
            return "error"
        current = from_unix(start_date, utc=True)
        start = self._moment("start_date")
        if current is None or start is None:
            return math.nan
        current_week = start_of_isoweek(current)
        start_week = start_of_isoweek(to_utc(start))
        return math.trunc((start_week - current_week) / _WEEK) + 1

    @property
    def latest_condition(self) -> Any:
        """``latestCondition`` (445-450): the last row's ``spring``, else ``null``.

        The rows are ``createdAt`` descending, so this is the earliest
        condition. A last row of ``null`` throws ``TypeError``.
        """
        conditions = self.field("conditions")
        if js_truthy(conditions) and isinstance(conditions, list) and len(conditions) > 0:
            return js_prop(conditions[-1], "spring")
        return None

    # ------------------------------------------------------------------- reads

    def fetch_conditions(self) -> Any:
        """``fetchConditions`` (436-443): every condition of the owner, ``createdAt`` descending.

        Reads the settings first only when ``this.settings`` is falsy.
        """
        if not js_truthy(self.field("settings")):
            self.fetch_user_settings()
        self.conditions = conditions_for_participant(self.cb_admin, self.field("owner"))
        return self.conditions

    # ---------------------------------------------------------------- methods

    def validate_input_for(self, page_id: str) -> None:
        """``_validateInputFor`` (507-531).

        ``participants`` needs a truthy ``cbAdmin``, ``studyId``, ``sort``,
        ``order`` and ``page``; every other page ``cbAdmin``, ``owner`` and
        the dates (always set Moments, so never missing).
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

    # ---------------------------------------------------------- page fetches

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (465-487): a row per iso week, each holding the parent's settings."""
        self.fetch_coach()
        self.fetch_conditions()
        self.fetch_user()
        self.fetch_fitbit()
        start_date = self._moment("start_date")
        end_date = self._moment("end_date")
        current = None if start_date is None else start_of_isoweek(start_date)
        end = None if end_date is None else end_of_isoweek(end_date)
        weekly: list[FitForTreatmentPageData] = []
        while current is not None and end is not None and current < end:
            row = self._row(current, end_of_isoweek(current), self.owner)
            assert isinstance(row, FitForTreatmentPageData)
            row.settings = self.field("settings")
            weekly.append(row)
            current = add_days(current, 7)
        self.data_by_id[self.weekly_page_id] = weekly
        for row in weekly:
            row._fetch_week_row()

    def _fetch_daily(self) -> None:
        """``_fetchDaily`` (489-505): a row per day of ``datesByDay``, sharing the parent's goals."""
        self.fetch_coach()
        self.fetch_conditions()
        self.fetch_user()
        self.fetch_goals()
        self.fetch_fitbit()
        daily: list[FitForTreatmentPageData] = []
        for day in self.dates_by_day:
            moment = from_value(day)
            start = None if moment is None else start_of_day(moment)
            end = None if moment is None else end_of_day(moment)
            row = self._row(start, end, self.owner)
            assert isinstance(row, FitForTreatmentPageData)
            row.goals = self.field("goals")
            daily.append(row)
            row._fetch_daily_row()
        self.data_by_id["dailyTable"] = daily

    def _fetch_info(self) -> None:
        """``_fetchInfo`` (552-561)."""
        self.fetch_participant()
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_user()
        self.fetch_coach()
        self.fetch_fitbit()

    def _fetch_participants(self) -> None:
        """``_fetchParticipants`` (566-583): a row per participant of the page, over this iso week."""
        self.fetch_participants_paged()
        self.items = js_prop(self.participants_page, "items")
        self.pages = js_prop(self.participants_page, "pages")
        self.participant_data = []
        now = moment_input(MISSING, self.cb_admin)
        assert now is not None
        start, end = start_of_isoweek(now), end_of_isoweek(now)
        for participant in js_list(js_prop(self.participants_page, "data")):
            row = self._row(start, end, js_prop(participant, "couchId"))
            row.participant = participant
            row._fetch_participant_row()
            self.participant_data.append(row)

    def _fetch_participant_row(self) -> None:
        """``_fetchParticipantRow`` (585-597): settings, then the last 21 days' records and activities.

        ``today`` is now and ``past`` 21 calendar days before it; the Fitbit
        records are read by their dates, the activities by ``unix()``; the
        heart records over the row's own week.
        """
        today = moment_input(MISSING, self.cb_admin)
        assert today is not None
        past = add_days(today, -21)
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_fitbit_records(format_moment(past, "YYYY-MM-DD"), format_moment(today, "YYYY-MM-DD"))
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_fitbit_heart_records()
        self.fetch_activities(unix(past), unix(today))


class FitForTreatmentPageView(FitForSurgeryPageView):
    """``fitForTreatmentPageView`` (``fitForTreatmentPageView.js``).

    fitForSurgery's view gives the weekly table (``_generateWeeklyTable``),
    the daily page and its charts unchanged: frame's text is the same.
    """

    data: FitForTreatmentPageData  # pyright: ignore[reportIncompatibleVariableOverride]

    page_ids: ClassVar[dict[str, str]] = {
        "participants": "_generate_participant_list",
        "info": "_generate_participant_info",
        "weekly": "_generate_weekly",
        "dailySummary": "_generate_daily",
    }

    # ------------------------------------------------------------------ pages

    def _generate_participant_info(self) -> list[Any]:
        """``_generateParticipantInfo`` (27-35)."""
        self.content = [self.generate_participant_info(), self.generate_condition_info(), self.generate_fitbit_info()]
        return self.content

    def _generate_participant_list(self) -> list[Any]:
        """``_generateParticipantList`` (36-43)."""
        self.content = [self.generate_participants(), self.generate_paging_pages(), self.generate_paging_items()]
        return self.content

    def _generate_weekly(self) -> list[Any]:
        """``_generateWeekly`` (44-50)."""
        self.content = [
            self._generate_participant_information_table(),
            self._generate_weekly_table(),
            self._generate_weekly_chart("Physical Activity", "FITBIT MVPA PER WEEK", "fitbitMVPAMinutes"),
            self._generate_weekly_chart("Steps", "TOTAL STEPS PER WEEK", "totalSteps"),
        ]
        return self.content

    # ---------------------------------------------------------------- helpers

    def generate_participants(self) -> dict[str, Any]:
        """``generateParticipants`` (62-105): a row per participant, or ``No participants to display``."""
        participant_data = self.data.field("participant_data")
        rows: list[Any] = [
            TableHeader(
                [
                    "Participant Number",
                    "Coach",
                    "Week",
                    "Inactive?",
                    "Todays Steps",
                    "21 Day Avg. Steps",
                    "21 Day Proportion Over 5000",
                    "Fitbit Status",
                ]
            )
        ]
        if js_strict_eq(js_prop(participant_data, "length"), 0):
            rows.append(TableRow(["No participants to display"]))
        else:
            for p_data in js_list(participant_data):
                href = js_add(
                    js_add("/dashboard/participant/", js_prop(p_data.field("participant"), "couchId")), "/goals/list"
                )
                link = Link("participant", "GET", href)
                proportion = p_data.twentyone_day_proportion
                share = js_add(js_add(js_add(proportion, " of 21 : "), to_fixed(js_div(proportion, 21), 2)), "%")
                rows.append(
                    TableRow(
                        [
                            p_data.participant_num,
                            p_data.coach_last_first_name,
                            p_data.calculatedweek(js_prop(p_data.field("settings"), "startDate")),
                            p_data.is_inactive,
                            p_data.todays_steps,
                            p_data.twentyone_day_avg_steps,
                            share,
                            p_data.fitbit_status,
                        ],
                        [link],
                    )
                )
        # frame also sets this.content to the table; _generateParticipantList
        # replaces it at once.
        return Table("Select Participant", rows).generate_displayed()

    def _paging(self, name: str, paging_type: str) -> dict[str, Any]:
        """``new Paging(this._data.<name>, type)``; ``undefined`` takes the default ``null``."""
        content = self.data.field(name)
        return Paging(None if content is MISSING else content, paging_type).generate_displayed()

    def generate_paging_pages(self) -> dict[str, Any]:
        """``generatePagingPages`` (106-109)."""
        return self._paging("pages", Paging.types["pages"])

    def generate_paging_items(self) -> dict[str, Any]:
        """``generatePagingItems`` (110-113)."""
        return self._paging("items", Paging.types["items"])

    def generate_condition_info(self) -> dict[str, Any]:
        """``generateConditionInfo`` (115-133)."""
        d = self.data
        rows: list[Any] = [
            TableHeader(["App", "Emr", "Coaching", "Partner"]),
            TableRow([d.condition("appGroup"), d.condition("hasEmr"), d.condition("coaching"), d.condition("hasPartner")]),
        ]
        return Table("Condition Details", rows).generate_displayed()

    def _generate_participant_information_table(self) -> dict[str, Any]:
        """``_generateParticipantInformationTable`` (134-160)."""
        d = self.data
        rows: list[Any] = [
            TableHeader(["Participant Number", "Coach", "Site", "App", "Emr", "Coaching", "Partner", "Fitbit Status"]),
            TableRow(
                [
                    d.participant_num,
                    d.coach_last_first_name,
                    d.location,
                    d.condition("appGroup"),
                    d.condition("hasEmr"),
                    d.condition("coaching"),
                    d.condition("hasPartner"),
                    d.fitbit_status,
                ]
            ),
        ]
        return Table("Participant Information", rows).generate_displayed()

    def _generate_weekly_chart(self, title: str, subtitle: str, metric: str) -> dict[str, Any]:
        """``_generateWeeklyChart`` (196-214): a point per week labelled by its ``calculatedweek``."""
        comparedate = js_prop(self.data.field("settings"), "startDate")
        points = [
            (d.calculatedweek(comparedate), getattr(d, _METRICS[metric]))
            for d in js_list(self.data.data_by_id.get("weekly", MISSING))
        ]
        return self._chart(title, subtitle, metric == "fitbitMVPAMinutes", points)

    def _generate_daily_table(self) -> dict[str, Any]:
        """``_generateDailyTable`` (216-254): a row per day; ``Goal Met`` is ``totalSteps >= goal``."""
        data = self.data
        rows: list[Any] = [
            TableHeader(
                [
                    "Date",
                    "Self Selected?",
                    "Goal Type",
                    "Goal Met",
                    "Goal",
                    "Total Steps",
                    "Fitbit Steps",
                    "Manual Steps",
                    "Steps based On",
                    "Symptom Rating",
                ]
            )
        ]
        for d in js_list(data.data_by_id.get("dailyTable", MISSING)):
            date = d.format_date("YYYY-MM-DD", d._unix("start_date"))
            total_steps = d.total_steps
            goal = d.steps_goal_on(date)
            goal_met = "Y" if js_ge(total_steps, goal) else "N"
            rows.append(
                TableRow(
                    [
                        date,
                        d.is_self_selected(date),
                        d.goal_type_on(date),
                        goal_met,
                        goal,
                        total_steps,
                        d.fitbit_steps_on_day,
                        d.manual_steps,
                        d.steps_based_on(date),
                        d.symptom_rating_on(date),
                    ]
                )
            )
        comparedate = js_prop(data.field("settings"), "startDate")
        title = f"Day By Day Breakdown - Week {js_string(data.calculatedweek(comparedate))} ({data.date_range()})"
        return Table(title, rows).generate_displayed()


class FitForTreatmentPageController(PageController):
    """``fitForTreatmentPageController`` (``fitForTreatmentPageController.js``)."""

    namespace = FIT_FOR_TREATMENT_KEY
    rel_href = "/rels/fitForTreatment/rel"
    page_data_cls = FitForTreatmentPageData
    page_view_cls = FitForTreatmentPageView
