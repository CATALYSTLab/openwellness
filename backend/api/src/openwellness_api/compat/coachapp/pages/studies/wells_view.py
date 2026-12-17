"""wells: frame's WELLS study PageView (D-26 overflow, 11-23).

Frame (``api`` @ ``59dc146``): ``api/server/models/pages/wells/wellsPageView.js``
(1235 lines). The PageData and the controller are in :mod:`.wells`; this
module holds :class:`WellsPageView` alone because frame's view is over 1,200
lines on its own.

Page ids (``pageIDs``, 23-31): ``weekly``, ``dailySummary``,
``dailyActivity``, ``dailyNutrition``, ``dailySleep``, ``info``,
``participants``.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar, Final

from .....event_handlers.hapi import js_string
from ....shared.joi import MISSING
from ...summary import js_add
from ..components import (
    Button,
    Chart,
    ChartData,
    ChartGoalLine,
    ChartOptions,
    ChartSubtitle,
    Paging,
    Table,
    TableHeader,
    TableRow,
    js_truthy,
)
from ..link import Link
from ..moment import (
    add_days,
    end_of_isoweek,
    format_moment,
    from_unix,
    from_value,
    in_zone,
    parse_utc_ymdhms,
    start_of_isoweek,
    to_utc,
)
from ..page_data import js_keys, js_parse_int, js_prop, to_fixed
from ..page_view import PageView
from . import (
    add_minutes,
    call_page_method,
    daily_controls,
    js_div,
    js_list,
    js_round,
    js_strict_eq,
    js_sub,
    page_method,
    participant_tz,
)

if TYPE_CHECKING:
    from .wells import WellsPageData

__all__ = ["WellsPageView"]

# wellsPageView.js 1166-1183: DailyControl.types, in orderedTypes' order.
_SUMMARY: Final = "Summary"
_ACTIVITY: Final = "Activity"
_NUTRITION: Final = "Nutrition"
_SLEEP: Final = "Sleep"


def _week(data: WellsPageData) -> Any:
    """``'Week ' + data.calculateWeekNumber()``."""
    return js_add("Week ", data.calculate_week_number())


def _values(obj: Any) -> list[Any]:
    """``Object.values(obj)``: ``TypeError`` on null or undefined."""
    if obj is None or obj is MISSING:
        raise TypeError("Cannot convert undefined or null to object")
    if isinstance(obj, dict):
        return [obj[key] for key in js_keys(obj)]
    if isinstance(obj, (list, str)):
        return list(obj)
    return []


def _length(value: Any) -> Any:
    """``value.length``: ``TypeError`` on null or undefined."""
    if value is None or value is MISSING:
        raise TypeError(f"Cannot read properties of {'null' if value is None else 'undefined'} (reading 'length')")
    if isinstance(value, (list, str)):
        return len(value)
    return js_prop(value, "length")


def _in_zone_or_local(seconds: Any, tz: Any) -> datetime | None:
    """``Moment.unix(seconds).tz(tz)`` when ``tz`` is truthy, else ``Moment.unix(seconds)`` (local)."""
    moment = from_unix(seconds)
    return in_zone(moment, tz) if js_truthy(tz) else moment


# wellsPageView.js 941-1052: each sleep chart's options, in frame's key order.
def _sleep_chart_options(suggested: bool) -> dict[str, Any]:
    if suggested:
        ticks: dict[str, Any] = {"min": 0, "stepSize": 10, "suggestedMax": 100}
    else:
        ticks = {"min": 0, "max": 600, "stepSize": 60, "callback": "unitToHours"}
    return {
        "responsive": True,
        "scales": {"xAxes": [{"gridLines": {"display": True}}], "yAxes": [{"ticks": ticks}]},
    }


class WellsPageView(PageView):
    """``wellsPageView`` (``wellsPageView.js``)."""

    data: WellsPageData

    page_ids: ClassVar[dict[str, str]] = {
        "weekly": "_generate_weekly",
        "dailySummary": "_generate_daily_summary",
        "dailyActivity": "_generate_daily_activity",
        "dailyNutrition": "_generate_daily_nutrition",
        "dailySleep": "_generate_daily_sleep",
        "info": "_generate_participant_info",
        "participants": "_generate_participant_list",
    }

    def generate_content(self, page_id: str) -> Any:
        """``generateContent`` (1145-1151)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            call_page_method(self, name)
        return self.content

    # ---------------------------------------------------------------- pages

    def _generate_weekly(self) -> list[Any]:
        """``_generateWeekly`` (36-42)."""
        self.content = [
            self.generate_participant_information_table(False, True),
            self.generate_weekly_breakdown_table(),
        ]
        return self.content

    def _generate_daily_summary(self) -> list[Any]:
        """``_generateDailySummary`` (44-57)."""
        self.content = [
            self.generate_participant_information_table(False, False),
            *self.generate_tabbed_controls(_SUMMARY),
            self.generate_daily_summary_table(),
        ]
        return self.content

    def _generate_daily_activity(self) -> list[Any]:
        """``_generateDailyActivity`` (59-70)."""
        self.content = [
            self.generate_participant_information_table(False, False),
            *self.generate_tabbed_controls(_ACTIVITY),
            self.generate_daily_activity_summary_table(),
            self.generate_daily_activity_details_table(),
        ]
        return self.content

    def _generate_daily_nutrition(self) -> list[Any]:
        """``_generateDailyNutrition`` (72-90).

        A misplaced parenthesis closes ``[].concat(...)`` after the survey
        table, so ``content`` is the information table, the tabs, the
        details, weight logs, meals and survey tables; the three nutrition
        charts after it are comma-operator operands: evaluated (so a throw
        in one is a page error) and dropped.
        """
        data = self.data
        self.content = [
            self.generate_participant_information_table(False, False),
            *self.generate_tabbed_controls(_NUTRITION),
            self.generate_daily_nutrition_details_table(),
            self.generate_daily_weight_logs_table(),
            self.generate_daily_nutrition_meals_table(),
            self.generate_survey_results(),
        ]
        self.generate_daily_nutrition_chart_for(data.goal_calories, "Calories", "Avg Calories - ", "calories", "cals")
        self.generate_daily_nutrition_chart_for(data.goal_fat, "Fat Grams", "Avg Fat Grams - ", "fat", "grams")
        self.generate_daily_nutrition_chart_for(
            data.goal_weight, "Weight", js_add("Current Weight - ", data.weight), "weight", "lbs", False
        )
        return self.content

    def _generate_daily_sleep(self) -> list[Any]:
        """``_generateDailySleep`` (92-110).

        ``generateDailySleepGoalsTable`` returns ``undefined`` with no sleep
        goal, which ``concat`` keeps (``null`` in the body).
        """
        self.content = [
            self.generate_participant_information_table(True, False),
            *self.generate_tabbed_controls(_SLEEP),
            self.generate_daily_sleep_details_table(),
            self.generate_daily_sleep_sessions_table(),
            self.generate_daily_sleep_goals_table(),
            self.generate_daily_sleep_chart_for("Time In Bed"),
            self.generate_daily_sleep_chart_for("Success %"),
            self.generate_daily_sleep_chart_for("Time Asleep"),
        ]
        return self.content

    def _generate_participant_info(self) -> list[Any]:
        """``_generateParticipantInfo`` (112-121): the base participant and Fitbit tables."""
        self.content = [self.generate_participant_info(), self.generate_fitbit_info()]
        return self.content

    def _generate_participant_list(self) -> list[Any]:
        """``_generateParticipantList`` (123-130)."""
        self.content = [self.generate_participants(), self.generate_paging_pages(), self.generate_paging_items()]
        return self.content

    # ---------------------------------------------------------- participants

    def generate_participants(self) -> dict[str, Any]:
        """``generateParticipants`` (162-188): a row per participant, linking its goals list.

        There is no ``No participants`` row: an empty page has the header alone.
        """
        rows: list[Any] = [TableHeader(["ID Number", "Coach", "Week", "Condition"])]
        for p_data in js_list(self.data.field("participant_data")):
            href = js_add(
                js_add("/dashboard/participant/", js_prop(p_data.field("participant"), "couchId")), "/goals/list"
            )
            rows.append(
                TableRow(
                    [
                        p_data.participant_num,
                        p_data.coach_last_first_name,
                        p_data.calculate_week_number(),
                        p_data.app_group(),
                    ],
                    [Link("participant", "GET", href)],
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
        """``generatePagingPages`` (190-193)."""
        return self._paging("pages", Paging.types["pages"])

    def generate_paging_items(self) -> dict[str, Any]:
        """``generatePagingItems`` (195-198)."""
        return self._paging("items", Paging.types["items"])

    # ------------------------------------------------------- shared tables

    def generate_participant_information_table(
        self, has_add_butt: bool = True, has_start_butt: bool = True
    ) -> dict[str, Any]:
        """``generateParticipantInformationTable`` (205-234).

        With a latest condition: the Start Intervention button when its
        ``appGroup`` is 0 (the Randomize branch at 215 tests the same
        condition, so it is never taken and not ported), then the Add Sleep
        Goal button when asked for.
        """
        data = self.data
        rows: list[Any] = []
        participant = data.field("participant")
        condition = data.latest_condition
        if js_truthy(condition):
            if has_start_butt and js_strict_eq(js_prop(condition, "appGroup"), 0):
                rows.append(self.generate_start_intervention_button())
            if has_add_butt:
                rows.append(self.generate_add_goal_button())
        rows.append(TableHeader(["Participant Number", "Coach", "Condition", "Fitbit Status"]))
        rows.append(
            TableRow(
                [
                    js_prop(participant, "participantNumber"),
                    data.coach_last_first_name,
                    data.app_group(),
                    data.fitbit_status,
                ]
            )
        )
        return Table("Participant Information", rows).generate_displayed()

    # --------------------------------------------------------------- weekly

    def generate_weekly_breakdown_table(self) -> dict[str, Any]:
        """``generateWeeklyBreakdownTable`` (241-262)."""
        weekly = self.data.data_by_id["weekly"]
        rows: list[Any] = [
            TableHeader(["Week", "Date Range", "Avg Sleep Success %", "Calories", "MVPA", "Steps"])
        ]
        for datum in weekly:
            rows.append(self.generate_week_row_from(datum))
        return Table("Weekly Breakdown", rows).generate_displayed()

    def generate_week_row_from(self, data: WellsPageData) -> TableRow:
        """``generateWeekRowFrom`` (269-290): the week's row, linking its daily summary."""
        pid = js_prop(self.data.field("participant"), "couchId")
        start = format_moment(from_value(data.start_date), "YYYY-MM-DD")
        end = format_moment(from_value(data.end_date), "YYYY-MM-DD")
        page_id = self.data.daily_summary_page_id
        href = f"/pages/{page_id}?owner={js_string(pid)}&startDate={start}&endDate={end}"
        link = Link("dailySummary", "GET", href)
        displayed: list[Any] = [
            data.calculate_week_number(),
            data.date_range(),
            data.success_stat("Avg"),
            data.calories,
            data.total_mvpa_minutes,
            data.fitbit_steps,
        ]
        return TableRow(displayed, [link])

    # -------------------------------------------------------------- summary

    def generate_daily_summary_table(self) -> dict[str, Any]:
        """``generateDailySummaryTable`` (294-341): a row per day.

        Each row's weight and survey times are in ``participant.tz`` when it
        is truthy (read per row, so no participant is ``TypeError``).
        """
        data = self.data
        rows: list[Any] = [
            TableHeader(
                [
                    "Date",
                    "Sleep Success %",
                    "Weight Time",
                    "Weight",
                    "VAS Time",
                    "VAS Full",
                    "VAS Hungry",
                    "VAS Desire",
                    "MVPA",
                    "Steps",
                    "Calories",
                    "Fat Grams",
                ]
            )
        ]
        for datum in data.data_by_id["dailySummary"]:
            tz = participant_tz(data)
            if js_truthy(tz):
                weight_time = datum.weight_date(tz)
                survey_time = datum.survey_date(tz)
            else:
                weight_time = datum.weight_date()
                survey_time = datum.survey_date()
            earliest = datum.earliest_weight
            weight = None if earliest is None else data.round_if_decimal(js_prop(earliest, "weight"))
            rows.append(
                TableRow(
                    [
                        datum.formatted_start_date,
                        datum.success_stat("Avg"),
                        weight_time,
                        weight,
                        survey_time,
                        datum.survey_metric("full"),
                        datum.survey_metric("hungry"),
                        datum.survey_metric("strong"),
                        datum.total_mvpa_minutes,
                        datum.fitbit_steps,
                        datum.totalcalories,
                        datum.totalfat,
                    ]
                )
            )
        title = js_add(_week(data), " - Day by Day Summary")
        return Table(title, rows).generate_displayed()

    # ------------------------------------------------------------- activity

    def _activity_title(self) -> Any:
        """```Week ${n}  Details (${dateRange()})``` (two spaces)."""
        data = self.data
        return js_add(js_add(js_add(_week(data), "  Details ("), data.date_range()), ")")

    def generate_daily_activity_summary_table(self) -> dict[str, Any]:
        """``generateDailyActivitySummaryTable`` (349-371)."""
        data = self.data
        rows: list[Any] = [TableHeader(["Goal", "Total MVPA Mins"])]
        if len(data.combined_activity) == 0:
            rows.append(TableRow([data.goal_minutes, "No Activity Data"]))
        else:
            rows.append(TableRow([data.goal_minutes, data.total_mvpa_minutes]))
        return Table(self._activity_title(), rows).generate_displayed()

    def generate_daily_activity_details_table(self) -> dict[str, Any]:
        """``generateDailyActivityDetailsTable`` (377-417): a row per FitbitRecord or PhysicalActivity."""
        data = self.data
        rows: list[Any] = [TableHeader(["Date", "Steps", "MVPA Type", "MVPA Mins", "Type"])]
        combined = data.combined_activity
        if len(combined) == 0:
            rows.append(TableRow(["No Activity Data", "", "", ""]))
        else:
            for pad in combined:
                if js_strict_eq(js_prop(pad, "type"), "FitbitRecord"):
                    mvpa = js_add(js_prop(pad, "fairlyActiveMinutes"), js_prop(pad, "veryActiveMinutes"))
                    rows.append(TableRow([js_prop(pad, "fitbitDate"), js_prop(pad, "steps"), "Fitbit", mvpa]))
                else:
                    date = format_moment(from_unix(js_prop(pad, "date")), "YYYY-MM-DD")
                    rows.append(
                        TableRow(
                            [date, js_prop(pad, "steps"), "Manual", js_prop(pad, "mvpa"), js_prop(pad, "paName")]
                        )
                    )
        return Table(self._activity_title(), rows).generate_displayed()

    # ------------------------------------------------------------ nutrition

    def generate_daily_nutrition_details_table(self) -> dict[str, Any]:
        """``generateDailyNutritionDetailsTable`` (424-468).

        ``goalWeight`` is wells' (``null`` with no goal weight, so ``'null
        lbs'``).
        """
        data = self.data
        rows: list[Any] = [
            TableHeader(
                [
                    "Starting Weight",
                    "Latest Weight",
                    "Total Wt Change",
                    "Wt Goal",
                    "Wt Loss To Go",
                    "Cal Goal",
                    "Fat Goal",
                ]
            )
        ]
        weights = data.field("weights")
        length = _length(weights)
        if isinstance(length, int) and length > 0:
            latest = data.round_if_decimal(js_prop(data.latest_weight, "weight"))
            lost = js_add(data.round_if_decimal(js_sub(latest, data.start_weight)), " lbs")
            to_go = js_add(data.round_if_decimal(js_sub(latest, data.goal_weight)), " lbs")
            latest = js_add(data.round_if_decimal(js_prop(data.latest_weight, "weight")), " lbs")
        else:
            latest, lost, to_go = "No weight logged this week", "", ""
        rows.append(
            TableRow(
                [
                    js_add(data.start_weight, " lbs"),
                    latest,
                    lost,
                    js_add(data.goal_weight, " lbs"),
                    to_go,
                    js_add(js_add("", data.goal_calories), " cals"),
                    js_add(js_add("", data.goal_fat), " g"),
                ]
            )
        )
        title = js_add(js_add(js_add(_week(data), " Details ("), data.date_range()), ")")
        return Table(title, rows).generate_displayed()

    def generate_daily_nutrition_meals_table(self) -> dict[str, Any]:
        """``generateDailyNutritionMealsTable`` (473-509): ``No Food`` (no header), or a row per food.

        With a truthy ``participant.tz`` the day and time are
        ``Moment.unix(eatenAt).tz(tz)``; otherwise ``formatDate`` (local).
        """
        data = self.data
        foods = data.field("foods")
        rows: list[Any] = []
        if js_strict_eq(_length(foods), 0):
            rows.append(TableRow(["No Food", "", "", "", "", ""]))
        else:
            rows.append(TableHeader(["Day & Date", "Time", "Food", "Calories", "Fat Grams"]))
            for food in js_list(foods):
                eaten_at = js_prop(food, "eatenAt")
                tz = participant_tz(data)
                if js_truthy(tz):
                    moment = in_zone(from_unix(eaten_at), tz)
                    eaten_date = format_moment(moment, "dddd L")
                    eaten_time = format_moment(moment, "hh:mm A")
                else:
                    eaten_date = data.format_date("dddd L", eaten_at)
                    eaten_time = data.format_date("hh:mm A", eaten_at)
                rows.append(
                    TableRow(
                        [
                            eaten_date,
                            eaten_time,
                            js_prop(food, "name"),
                            js_add(js_string(js_parse_int(js_prop(food, "calories"))), " cal"),
                            js_string(js_parse_int(js_prop(food, "fat"))),
                        ]
                    )
                )
        title = js_add(_week(data), "  Meals by Day")
        return Table(title, rows).generate_displayed()

    def generate_daily_nutrition_chart_for(
        self, goal: Any, title: str, subtitle_base: Any, metric: str, measurement: str, do_avg: bool = True
    ) -> dict[str, Any]:
        """``generateDailyNutritionChartFor`` (524-547): a line chart over ``dailyNutritionChart``.

        ``_generateDailyNutrition`` evaluates it and drops the result.
        """
        data = self.data
        first = ChartSubtitle(js_add(js_add(js_add(js_add(_week(data), " Goal - "), goal), " "), measurement))
        subtitle = ChartSubtitle(subtitle_base)
        content: list[Any] = [first, subtitle]
        daily = data.data_by_id["dailyNutritionChart"]
        goals = [data.fetch_goal_for(metric)] * len(daily)
        content.append(ChartGoalLine("Goal", goals))
        total: Any = 0.0
        for datum in daily:
            label = datum.format_date("ddd", datum._unix("start_date"))
            y = getattr(datum, metric)
            total = js_add(total, y)
            content.append(ChartData(label, [label, y]))
        if do_avg:
            avg = js_parse_int(js_div(total, len(daily)))
            subtitle.title = js_add(subtitle.title, js_add(js_add(js_string(avg), " "), measurement))
        return Chart(title, content, Chart.types["line"]).generate_displayed()

    def generate_survey_results(self) -> dict[str, Any]:
        """``generateSurveyResults`` (549-594): a row per survey (keyed by date), created time in ``participant.tz``."""
        data = self.data
        rows: list[Any] = [TableHeader(["Survey Date", "Survey Created At", "Full", "Hungry", "Desire"])]
        surveys = _values(data.field("survey_results"))
        if len(surveys) == 0:
            rows.append(TableRow(["No Survey Results"]))
        else:
            tz = participant_tz(data)
            for result in surveys:
                created = _in_zone_or_local(js_prop(result, "createdAt"), tz)
                rows.append(
                    TableRow(
                        [
                            js_prop(result, "surveyDate"),
                            format_moment(created, "hh:mm A"),
                            js_prop(result, "full"),
                            js_prop(result, "hungry"),
                            js_prop(result, "strong"),
                        ]
                    )
                )
        title = "Survey Results - " + js_string(len(surveys)) + " Surveys this week"
        return Table(title, rows).generate_displayed()

    # --------------------------------------------------------------- weight

    def generate_daily_weight_logs_table(self) -> dict[str, Any]:
        """``generateDailyWeightLogsTable`` (631-674): a row per weight.

        An Aria weight shows its ``time`` in UTC (else ``undefined``); the
        created time is in ``participant.tz`` when truthy, else local.
        """
        data = self.data
        rows: list[Any] = [TableHeader(["Type", "Weight", "Logged at Time", "Created at Time"])]
        weights = _values(data.field("weights"))
        if len(weights) == 0:
            rows.append(TableRow(["No weights Logged this week"]))
        else:
            for doc in weights:
                weight_time: Any = None
                if js_strict_eq(js_prop(doc, "weightType"), "Aria"):
                    weight_time = format_moment(from_unix(js_prop(doc, "time"), utc=True), "dddd L hh:mm A")
                tz = participant_tz(data)
                created = format_moment(_in_zone_or_local(js_prop(doc, "createdAt"), tz), "dddd L hh:mm A")
                rows.append(
                    TableRow(
                        [
                            js_prop(doc, "weightType"),
                            js_add(data.round_if_decimal(js_prop(doc, "weight")), " lbs"),
                            weight_time,
                            created,
                        ]
                    )
                )
        title = js_add(
            js_add(js_add(_week(data), " Weights Logged - "), js_string(len(weights))), " weights logged this week"
        )
        return Table(title, rows).generate_displayed()

    # ---------------------------------------------------------------- sleep

    def generate_daily_sleep_sessions_table(self) -> dict[str, Any]:
        """``generateDailySleepSessionsTable`` (680-736): a row per FitbitSleep session.

        Start and end are on UTC's wall clock (``Moment.utc(startTime,
        'YYYY-MM-DD_HH:mm:ss')``, the end adding ``timeInBed`` minutes).
        """
        data = self.data
        sessions = data.field("fitbit_sleep_sessions")
        rows: list[Any] = []
        if js_strict_eq(_length(sessions), 0):
            rows.append(TableRow(["No Fitbit Sleep Sessions Exists", "", "", "", "", ""]))
        else:
            rows.append(
                TableHeader(
                    [
                        "Type",
                        "Date of Sleep",
                        "Start Time",
                        "End Time",
                        "Time in Bed",
                        "Time Asleep",
                        "WASO",
                        "Success %",
                        "Efficiency",
                    ]
                )
            )
            for session in js_list(sessions):
                in_bed = js_prop(session, "timeInBed")
                asleep = js_prop(session, "minutesAsleep")
                start = parse_utc_ymdhms(js_prop(session, "startTime"))
                session_start = format_moment(start, "hh:mm a")
                session_end = format_moment(add_minutes(start, in_bed), "hh:mm a")
                efficiency = to_fixed(js_div(asleep, in_bed) * 100, 0)
                main = js_truthy(js_prop(session, "isMainSleep"))
                success: Any = "N/A"
                if main:
                    success = js_round(js_div(in_bed, 510) * 100)
                    success = min(success, 100) if success == success else success
                rows.append(
                    TableRow(
                        [
                            "Main" if main else "Nap",
                            js_prop(session, "dateOfSleep"),
                            session_start,
                            session_end,
                            data.convert_to_hours_and_mins(in_bed),
                            data.convert_to_hours_and_mins(asleep),
                            js_sub(in_bed, asleep),
                            success,
                            efficiency,
                        ]
                    )
                )
        title = js_add(_week(data), "  Sleep Sessions")
        return Table(title, rows).generate_displayed()

    def generate_daily_sleep_details_table(self) -> dict[str, Any]:
        """``generateDailySleepDetailsTable`` (738-796): minimum, maximum and average rows."""
        data = self.data
        rows: list[Any] = [
            TableHeader(
                ["Type", "Start time", "End time", "Time In Bed", "Time Asleep", "WASO", "Success %", "Efficiency"]
            )
        ]
        if js_strict_eq(_length(data.field("fitbit_sleep_sessions")), 0):
            rows.append(TableRow(["No Sessions"]))
        else:
            hm = data.convert_to_hours_and_mins
            for label, kind, time_of in (
                ("Minimum", "Min", data.min_time),
                ("Maximum", "Max", data.max_time),
                ("Average", "Avg", data.avg_time),
            ):
                rows.append(
                    TableRow(
                        [
                            label,
                            time_of("start"),
                            time_of("end"),
                            hm(data.timeinbed_stat(kind)),
                            hm(data.timeasleep_stat(kind)),
                            data.waso_stat(kind),
                            js_add(data.success_stat(kind), " %"),
                            data.efficiency_stat(kind),
                        ]
                    )
                )
        title = js_add(js_add(js_add(_week(data), " Details - "), data.num_sessions), " Sleep Sessions")
        return Table(title, rows).generate_displayed()

    def generate_daily_sleep_goals_table(self) -> dict[str, Any] | None:
        """``generateDailySleepGoalsTable`` (802-826): ``undefined`` (``None``) with no sleep goal.

        With none frame builds a placeholder row and returns nothing.
        """
        data = self.data
        goals = data.field("sleep_goals")
        if js_strict_eq(_length(goals), 0):
            return None
        rows: list[Any] = [TableHeader(["Day", "Sleep Time", "Wake Time", "Goal Start Date"])]
        for goal in self._sleep_summary_for_week(js_list(goals)):
            rows.append(TableRow([goal["day"], goal["sleep"], goal["wake"], goal["start"]]))
        title = js_add(_week(data), " Sleep Goals")
        return Table(title, rows).generate_displayed()

    def _sleep_summary_for_week(self, goals: list[Any]) -> list[dict[str, Any]]:
        """``#getSleepSummaryForWeek`` (837-913): Monday to Sunday of ``startDate``'s UTC iso week.

        A day with a goal starting on it (UTC ``M/D/YYYY``; the later goal
        wins a shared day) shows that goal; any other day carries the last
        goal shown forward, starting from the last goal before the week, or
        ``'-'``. Times are ``HH:mm A`` in UTC.
        """
        start = from_value(self.data.field("start_date"))
        if start is None:
            week_start: datetime | None = None
            week_end: datetime | None = None
        else:
            week_start = start_of_isoweek(to_utc(start))
            week_end = end_of_isoweek(to_utc(start))

        def started(goal: Any) -> datetime | None:
            return from_unix(js_prop(goal, "startDate"), utc=True)

        def shown(goal: Any) -> dict[str, datetime | None]:
            return {
                "sleep": from_unix(js_prop(goal, "sleepTime"), utc=True),
                "wake": from_unix(js_prop(goal, "wakeTime"), utc=True),
                "start": started(goal),
            }

        before = [
            g for g in goals if week_start is not None and (s := started(g)) is not None and s < week_start
        ]
        by_date: dict[str, dict[str, datetime | None]] = {}
        for goal in goals:
            s = started(goal)
            if s is not None and week_start is not None and week_end is not None and week_start <= s <= week_end:
                by_date[format_moment(s, "M/D/YYYY")] = shown(goal)
        current = shown(before[-1]) if before else None
        result: list[dict[str, Any]] = []
        for i in range(7):
            day = None if week_start is None else add_days(week_start, i)
            key = format_moment(day, "M/D/YYYY")
            name = format_moment(day, "dddd")
            if key in by_date:
                current = by_date[key]
            if current is not None:
                result.append(
                    {
                        "day": name,
                        "sleep": format_moment(current["sleep"], "HH:mm A"),
                        "wake": format_moment(current["wake"], "HH:mm A"),
                        "start": format_moment(current["start"], "M/D/YYYY"),
                    }
                )
            else:
                result.append({"day": name, "sleep": "-", "wake": "-", "start": "-"})
        return result

    def generate_daily_sleep_chart_for(self, title: str) -> dict[str, Any]:
        """``generateDailySleepChartFor(title)`` (928-1066): a day per ``dailySleepChart`` row.

        ``Time In Bed`` and ``Time Asleep`` are bar charts with a 480 goal
        line, ``Success %`` a line chart with a 100 goal line (strings, as
        frame fills them). With no day, ``chartType`` stays ``undefined``,
        which the Chart's default reads as ``null``.
        """
        data = self.data
        daily = data.data_by_id["dailySleepChart"]
        content: list[Any] = []
        goals: list[Any] | None = None
        options: dict[str, Any] | None = None
        chart_type: Any = None
        for datum in daily:
            y: Any = 0
            options = None
            chart_type = Chart.types["bar"]
            date = datum.formatted_start_date
            if title == "Success %":
                y = datum.successforday
                goals = ["100"] * len(daily)
                options = _sleep_chart_options(True)
                chart_type = Chart.types["line"]
            elif title == "Time In Bed":
                y = datum.inbedtimeforday
                goals = ["480"] * len(daily)
                options = _sleep_chart_options(False)
            elif title == "Time Asleep":
                y = datum.asleepforday
                goals = ["480"] * len(daily)
                options = _sleep_chart_options(False)
            content.append(ChartData(title, [date, y]))
        if goals:
            content.append(ChartGoalLine("Goal", goals))
        if options:
            content.append(ChartOptions("Options", options))
        return Chart(title, content, chart_type).generate_displayed()

    # -------------------------------------------------------------- buttons

    def generate_start_intervention_button(self) -> Button:
        """``generateStartInterventionButton`` (1108-1112)."""
        return Button("Start Intervention", [Link("startIntervention", "GET", "startIntervention")])

    def generate_add_goal_button(self) -> Button:
        """``generateAddGoalButton`` (1128-1132): ``Add Sleep Goal``, linking ``goals/add``."""
        return Button("Add Sleep Goal", [Link("addGoal", "GET", "goals/add")])

    def generate_tabbed_controls(self, current: str) -> list[dict[str, Any]]:
        """``generateTabbedControls`` (1140-1143) over wells' ``DailyControl`` (1159-1233)."""
        data = self.data
        tabs = (
            (_SUMMARY, data.daily_summary_page_id),
            (_ACTIVITY, data.daily_activity_page_id),
            (_NUTRITION, data.daily_nutrition_page_id),
            (_SLEEP, data.daily_sleep_page_id),
        )
        return daily_controls(data, current, tabs)
