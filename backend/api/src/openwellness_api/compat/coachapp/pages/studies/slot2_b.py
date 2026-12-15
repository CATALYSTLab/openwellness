"""myActivity: frame's MY ACTIVITY study page controller (D-26 slot 2, 11-15).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/myActivity/``:

* ``maPageController.js`` (17 lines): namespace ``ma``, relHref
  ``/rels/prove/rel`` (frame's own value), :class:`MyActivityPageData` and
  :class:`MyActivityPageView`;
* ``maPageData.js`` (232 lines): the constructor (11-35), the getters
  (37-99), ``fetchInputs``/``fetchFor``/``fetchGoals`` (102-127), the page
  fetches (129-186), ``_validateInputFor`` (188-202) and the row fetches
  (206-228);
* ``maPageView.js`` (209 lines): one generator per page id (32-80) and the
  table and chart helpers (84-206).

Page ids (``pageIDs``, in frame's order): ``weekly``, ``dailySummary``,
``participants``.

Dates. The constructor sets ``startDate`` and ``endDate`` only when
``input.startDate`` is truthy: ``startDate`` is ``Moment(input.startDate)``
and ``endDate`` is ``Moment(input.endDate)``, with **no** ``endOf('day')``
(so ``endDate=2019-12-08`` is that day's midnight, and ``datesByDay`` still
ends on it). An unset ``endDate`` with a set ``startDate`` is now (the
route's clock).

Reads. myActivity has no statement of its own: it reads through the base
PageData readers and overrides only ``fetchGoals`` (119-125) with
``Goal.fetchForParticipant(owner, start.unix, end.unix)``
(:func:`..couch.goals_for_participant`, a list, not the base's object keyed
by start date). ``fetchConditions`` is the base weekly view, which reads
``settings.startDate``; with no UserSettings that throws ``TypeError`` (a
400), as frame does.

frame starts each page's reads together (``Promise.all``) and the rows'
reads alongside the parent's; here they run in code order, so the step a
failure names is the first failing read in that order. Every read only
reads.

Child rows. The weekly, daily and participants rows are built from
``{owner}`` (plus the dates), so frame's row has no ``cbAdmin``; none of the
row's reads uses it. Here the row carries the parent's ``cb_admin``, which
the ported readers take as their dependencies.
"""

from __future__ import annotations

import math
from typing import Any, ClassVar, Final, cast

from .....event_handlers.hapi import js_string
from ....shared.joi import MISSING
from ..components import Chart, ChartData, ChartSubtitle, Table, TableHeader, TableRow, js_truthy
from ..controller import PageController
from ..link import Link
from ..moment import (
    add_days,
    diff_days,
    end_of_day,
    end_of_isoweek,
    format_moment,
    from_unix,
    from_value,
    start_of_day,
    start_of_isoweek,
)
from ..page_data import PageData, js_prop, to_fixed
from ..page_view import PageView
from . import (
    PageInputError,
    call_page_method,
    js_div,
    js_list,
    js_round,
    js_strict_eq,
    moment_input,
    page_method,
)

__all__ = [
    "MY_ACTIVITY_KEY",
    "MyActivityPageController",
    "MyActivityPageData",
    "MyActivityPageView",
]

MY_ACTIVITY_KEY: Final = "myActivity"

# maPageView.js metric names (the ``d[metric]`` getters) and their attributes.
_METRICS: Final[dict[str, str]] = {
    "fitbitMVPAMinutes": "fitbit_mvpa_minutes",
    "fitbitSteps": "fitbit_steps",
    "percentGoalComplete": "percent_goal_complete",
}


class MyActivityPageData(PageData):
    """``MAPageData`` (``maPageData.js``)."""

    participant_data: Any

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (11-35)."""
        super().__init__(page_input)
        page_input = page_input if page_input is not None else {}
        deps = page_input.get("cbAdmin", MISSING)
        self.data_by_id: dict[str, Any] = {}
        self.owner = page_input.get("owner", MISSING)
        if js_truthy(page_input.get("startDate", MISSING)):
            self.start_date = moment_input(page_input.get("startDate", MISSING), deps)
            self.end_date = moment_input(page_input.get("endDate", MISSING), deps)
        self.page = page_input.get("page", MISSING)
        self.sort = page_input.get("sort", MISSING)
        self.order = page_input.get("order", MISSING)
        self.limit = page_input.get("limit", MISSING)
        self.assigned_coach_id = page_input.get("assignedCoachId", MISSING)
        self.participant_number = page_input.get("participantNumber", MISSING)
        self.exclude_inactive = page_input.get("excludeInactive", MISSING)
        self.weekly_page_id = "weekly"
        self.daily_page_id = "dailySummary"
        self.participants_id = "participants"
        self.page_ids = {
            self.weekly_page_id: "_fetch_weekly",
            self.daily_page_id: "_fetch_daily",
            self.participants_id: "_fetch_participants",
        }

    # ----------------------------------------------------------------- getters

    def _conditions(self, method: str) -> list[Any]:
        """``this.conditions``, an array (``slice``, ``[0]``): ``TypeError`` when unset."""
        conditions = self.field("conditions")
        if conditions is None or conditions is MISSING:
            raise TypeError(f"Cannot read properties of {conditions!r} (reading '{method}')")
        return js_list(conditions)

    def _last_condition(self) -> Any:
        """``this.conditions.slice(-1).pop()``: ``undefined`` for none."""
        conditions = self._conditions("slice")
        return conditions[-1] if conditions else MISSING

    @property
    def is_inactive(self) -> str:
        """``isInactive`` (37-46)."""
        participant = self.field("participant")
        if js_truthy(participant):
            return "Yes" if js_truthy(js_prop(participant, "isDropped")) else "No"
        return "Unknown"

    @property
    def location(self) -> Any:
        """``location`` (48-53): the user's location (``undefined`` when unset), else ``'Unknown'``."""
        user = self.field("user")
        if js_truthy(user):
            return js_prop(user, "location")
        return "Unknown"

    @property
    def percent_goal_complete(self) -> str:
        """``percentGoalComplete`` (55-57): ``((fitbitMVPAMinutes / goalMinutes) * 100).toFixed(0)``."""
        return to_fixed(js_div(self.fitbit_mvpa_minutes, self.goal_minutes) * 100, 0)

    @property
    def randomization(self) -> str:
        """``randomization`` (59-71): the last condition's, strictly 1 or 2."""
        condition = self._last_condition()
        if js_truthy(condition):
            value = js_prop(condition, "randomization")
            if js_strict_eq(value, 1):
                return "Coaching"
            if js_strict_eq(value, 2):
                return "Online Gym"
            return "Responder"
        return "Unknown"

    @property
    def randomization_week(self) -> Any:
        """``randomizationWeek`` (73-79): the last condition's when truthy, else ``'-'``."""
        condition = self._last_condition()
        if js_truthy(condition) and js_truthy(js_prop(condition, "randomizationWeek")):
            return js_prop(condition, "randomizationWeek")
        return "-"

    @property
    def wave(self) -> Any:
        """``wave`` (81-87): the FIRST condition's when truthy, else ``'-'``."""
        conditions = self._conditions("0")
        condition = conditions[0] if conditions else MISSING
        if js_truthy(condition) and js_truthy(js_prop(condition, "wave")):
            return js_prop(condition, "wave")
        return "-"

    def calculatedweek(self, start_date: Any) -> Any:
        """``calculatedweek(startDate)`` (89-100).

        ``Moment.unix(startDate)`` (local) against this row's ``startDate``.
        ``this.conditions.week`` reads a property of the array, always
        ``undefined``; it throws only when ``conditions`` is unset. With an
        invalid Moment the result is ``NaN``.
        """
        start = from_unix(start_date)
        compare = self._moment("start_date")
        conditions = self.field("conditions")
        if conditions is None or conditions is MISSING:
            raise TypeError("Cannot read properties of undefined (reading 'week')")
        week = js_prop(conditions, "week")
        if js_truthy(week):
            return week
        if start is None or compare is None:
            return math.nan
        days = diff_days(compare, start)
        divided = js_round(days / 7)
        modulus = math.fmod(days, 7)
        if compare.isoweekday() == 7 and modulus == 0:
            return divided
        return divided + 1

    # ------------------------------------------------------------------- reads

    def fetch_goals(self) -> Any:
        """``fetchGoals`` (119-125): ``Goal.fetchForParticipant(owner, start.unix(), end.unix())``, a list."""
        from .. import couch

        owner = self.field("owner")
        start: Any = self._unix("start_date")
        end: Any = self._unix("end_date")
        # A view key element: ``undefined`` in an array is ``null`` in JSON.
        key: Any = None if owner is MISSING else owner
        self.goals = couch.goals_for_participant(self.cb_admin, key, start, end)
        return self.goals

    # ---------------------------------------------------------------- methods

    def fetch_inputs(self) -> dict[str, Any]:
        """``fetchInputs`` (102-110)."""
        inputs = super().fetch_inputs()
        inputs.update(
            {"owner": self.owner, "startDate": self.field("start_date"), "endDate": self.field("end_date")}
        )
        return inputs

    def validate_input_for(self, page_id: str) -> None:
        """``_validateInputFor`` (188-202).

        ``participants`` needs nothing; every other page ``cbAdmin``,
        ``owner``, ``startDate`` and ``endDate``. A Moment is an object, so a
        set date is never missing (an invalid Moment too); an unset one is.
        """
        if page_id == self.participants_id:
            return
        missing = [
            key
            for key, present in (
                ("cbAdmin", js_truthy(self.cb_admin)),
                ("owner", js_truthy(self.owner)),
                ("startDate", self.field("start_date") is not MISSING),
                ("endDate", self.field("end_date") is not MISSING),
            )
            if not present
        ]
        if missing:
            raise PageInputError("Missing " + ", ".join(missing))

    def fetch_for(self, page_id: str) -> None:
        """``fetchFor`` (112-120)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            self.validate_input_for(page_id)
            call_page_method(self, name)

    def _row(self, start: Any, end: Any, owner: Any) -> MyActivityPageData:
        """``new MAPageData({owner, startDate, endDate})``, plus the parent's ``cb_admin``.

        ``type(self)``: frame's fitForSurgery copy of this file builds ``new
        fitForSurgeryPageData(...)`` rows, so :mod:`.slot3_b`'s subclass gets
        rows of its own class.
        """
        return type(self)({"cbAdmin": self.cb_admin, "owner": owner, "startDate": start, "endDate": end})

    # ---------------------------------------------------------- page fetches

    def _fetch_participants(self) -> None:
        """``_fetchParticipants`` (129-143): a row per participant of the page, over this iso week."""
        self.fetch_participants_paged()
        self.participant_data = []
        now = moment_input(MISSING, self.cb_admin)
        assert now is not None
        start, end = start_of_isoweek(now), end_of_isoweek(now)
        for participant in js_list(js_prop(self.participants_page, "data")):
            row = self._row(start, end, js_prop(participant, "couchId"))
            row.participant = participant
            self.participant_data.append(row)
            row._fetch_participant_row()

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (145-165): one row per iso week from ``startDate`` to ``endDate``."""
        self.fetch_coach()
        self.fetch_conditions()
        self.fetch_user()
        start_date = self._moment("start_date")
        end_date = self._moment("end_date")
        current = None if start_date is None else start_of_isoweek(start_date)
        end = None if end_date is None else end_of_isoweek(end_date)
        weekly: list[MyActivityPageData] = []
        rows: list[MyActivityPageData] = []
        while current is not None and end is not None and current < end:
            row = self._row(current, end_of_isoweek(current), self.owner)
            weekly.append(row)
            rows.append(row)
            current = add_days(current, 7)
        self.data_by_id[self.weekly_page_id] = weekly
        for row in rows:
            row._fetch_week_row()

    def _fetch_daily(self) -> None:
        """``_fetchDaily`` (167-186): one row per day of ``datesByDay``, sharing the parent's goals."""
        self.fetch_coach()
        self.fetch_conditions()
        self.fetch_user()
        self.fetch_goals()
        daily: list[MyActivityPageData] = []
        for day in self.dates_by_day:
            moment = from_value(day)
            start = None if moment is None else start_of_day(moment)
            end = None if moment is None else end_of_day(moment)
            row = self._row(start, end, self.owner)
            row.goals = self.field("goals")
            daily.append(row)
            row._fetch_daily_row()
        self.data_by_id["dailyTable"] = daily

    # ------------------------------------------------------------ row fetches

    def _fetch_daily_row(self) -> None:
        """``_fetchDailyRow`` (206-210)."""
        self.fetch_fitbit_records()

    def _fetch_participant_row(self) -> None:
        """``_fetchParticipantRow`` (212-218)."""
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_fitbit_records()

    def _fetch_week_row(self) -> None:
        """``_fetchWeekRow`` (220-226)."""
        self.fetch_goals()
        self.fetch_conditions()
        self.fetch_fitbit_records()


class MyActivityPageView(PageView):
    """``MAPageView`` (``maPageView.js``)."""

    data: MyActivityPageData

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
        """``_generateParticipants`` (32-61): one Table (not a list), titled ``''`` (no title key)."""
        table_content: list[Any] = [
            TableHeader(
                [
                    "Participant #",
                    "Coach",
                    "Week",
                    "Randomization Week",
                    "Inactive?",
                    "Condition",
                    "Steps",
                    "MVPA",
                    "Wave",
                ]
            )
        ]
        for p_data in js_list(self.data.field("participant_data")):
            table_content.append(
                TableRow(
                    [
                        p_data.participant_num,
                        p_data.coach_last_first_name,
                        p_data.week,
                        p_data.randomization_week,
                        p_data.is_inactive,
                        p_data.randomization,
                        p_data.fitbit_steps,
                        p_data.fitbit_mvpa_minutes,
                        p_data.wave,
                    ]
                )
            )
        content = Table("", table_content).generate_displayed()
        # frame's content is the Table object itself here, not an array.
        self.content = cast(Any, content)
        return content

    def _generate_weekly(self) -> list[Any]:
        """``_generateWeekly`` (63-71)."""
        self.content = [
            self._generate_participant_information_table(),
            self._generate_weekly_table(),
            self._generate_weekly_chart("Physical Activity", "TOTAL MVPA PER WEEK", "fitbitMVPAMinutes"),
            self._generate_weekly_chart("Steps", "TOTAL STEPS PER WEEK", "fitbitSteps"),
            self._generate_weekly_chart("Goal Met", "% Goal Complete", "percentGoalComplete"),
        ]
        return self.content

    def _generate_daily(self) -> list[Any]:
        """``_generateDaily`` (73-80)."""
        self.content = [
            self._generate_participant_information_table(),
            self._generate_daily_table(),
            self._generate_daily_chart("Physical Activity", "TOTAL MVPA PER DAY", "fitbitMVPAMinutes"),
            self._generate_daily_chart("Steps", "TOTAL STEPS PER DAY", "fitbitSteps"),
        ]
        return self.content

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _chart(title: str, subtitle: str, metric: str, points: list[tuple[Any, Any]]) -> dict[str, Any]:
        """``new Chart(title, [ChartSubtitle, ChartData...], type)``: Line for MVPA, else Bar."""
        content: list[Any] = [ChartSubtitle(subtitle)]
        content.extend(ChartData(label, [label, value]) for label, value in points)
        chart_type = Chart.types["line"] if metric == "fitbitMVPAMinutes" else Chart.types["bar"]
        return Chart(title, content, chart_type).generate_displayed()

    def _generate_daily_chart(self, title: str, subtitle: str, metric: str) -> dict[str, Any]:
        """``_generateDailyChart`` (84-101): a point per day, labelled ``ddd``."""
        points = [
            (d.format_date("ddd", d._unix("start_date")), getattr(d, _METRICS[metric]))
            for d in js_list(self.data.data_by_id.get("dailyTable", MISSING))
        ]
        return self._chart(title, subtitle, metric, points)

    def _generate_daily_table(self) -> dict[str, Any]:
        """``_generateDailyTable`` (103-125)."""
        data = self.data
        table_content: list[Any] = [TableHeader(["Date", "Goal", "Steps", "Activity"])]
        for d in js_list(data.data_by_id.get("dailyTable", MISSING)):
            table_content.append(
                TableRow(
                    [
                        d.format_date("M/D/YYYY", d._unix("start_date")),
                        d.goal_minutes,
                        d.fitbit_steps,
                        d.fitbit_mvpa_minutes,
                    ]
                )
            )
        title = f"Day By Day Breakdown - Week {_js_text(data.week)} ({data.date_range()})"
        return Table(title, table_content).generate_displayed()

    def _generate_participant_information_table(self) -> dict[str, Any]:
        """``_generateParticipantInformationTable`` (127-148)."""
        d = self.data
        table_content: list[Any] = [
            TableHeader(["Participant #", "Wave", "Coach", "Randomization", "Randomization Week", "Site"]),
            TableRow(
                [
                    d.participant_num,
                    d.wave,
                    d.coach_last_first_name,
                    d.randomization,
                    d.randomization_week,
                    d.location,
                ]
            ),
        ]
        return Table("Participant Information", table_content).generate_displayed()

    def _generate_weekly_chart(self, title: str, subtitle: str, metric: str) -> dict[str, Any]:
        """``_generateWeeklyChart`` (150-167): a point per week row, labelled by its ``week``."""
        points: list[tuple[Any, Any]] = []
        for d in js_list(self.data.data_by_id.get("weekly", MISSING)):
            label = d.week
            points.append((label, getattr(d, _METRICS[metric])))
        return self._chart(title, subtitle, metric, points)

    def _generate_weekly_table(self) -> dict[str, Any]:
        """``_generateWeeklyTable`` (169-206): a row per week, linking its daily summary."""
        data = self.data
        table_content: list[Any] = [
            TableHeader(["Week", "Date", "Steps", "MVPA", "Goal MVPA", "% Goal Met"])
        ]
        rows = js_list(data.data_by_id.get(data.weekly_page_id, MISSING))
        pid = js_prop(data.field("participant"), "couchId")
        for d in rows:
            comparedate = js_prop(data.field("settings"), "startDate")
            start = format_moment(from_value(d.field("start_date")), "YYYY-MM-DD")
            end = format_moment(from_value(d.field("end_date")), "YYYY-MM-DD")
            href = f"/pages/{data.daily_page_id}?owner={_js_text(pid)}&startDate={start}&endDate={end}"
            link = Link("daily", "GET", href)
            table_content.append(
                TableRow(
                    [
                        d.calculatedweek(comparedate),
                        d.date_range(),
                        d.fitbit_steps,
                        d.fitbit_mvpa_minutes,
                        d.goal_minutes,
                        d.percent_goal_complete,
                    ],
                    [link],
                )
            )
        return Table("Weekly", table_content).generate_displayed()


def _js_text(value: Any) -> str:
    """A value in a template literal (``${value}``)."""
    return js_string(value)


class MyActivityPageController(PageController):
    """``MAPageController`` (``maPageController.js``)."""

    namespace = "ma"
    rel_href = "/rels/prove/rel"
    page_data_cls = MyActivityPageData
    page_view_cls = MyActivityPageView
