"""evo: frame's EVO study page controller (D-26 slot 1, 11-14).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/evo/``:

* ``evPageController.js`` (17 lines): namespace ``ev``, relHref
  ``/rels/evo/rel``, :class:`EvoPageData` and :class:`EvoPageView`;
* ``evPageData.js`` (416 lines): the constructor (12-27), the getters
  (29-159), ``fetchGoals`` (166-181, participant-zone aware),
  ``fetchInputs``/``_validateInputFor``/``fetchFor`` (183-214) and the
  per-page fetches (216-413);
* ``evPageView.js`` (513 lines): one generator per page id and the
  ``DailyControl`` tabs (Summary, Nutrition, Activity).

Page ids (``pageIDs``, in frame's order): ``weekly``, ``dailySummary``,
``dailyNutrition``, ``dailyActivity``.

Dates. ``startDate`` is ``Moment(input.startDate)`` and ``endDate`` is
``Moment(input.endDate).endOf('day')``, aware datetimes on their own wall
clock (:mod:`..moment`). A participant with a truthy ``tz`` moves the week
and day windows to that zone (moment-timezone, :func:`..moment.in_zone` and
:func:`..moment.tz_parse`).

frame starts each page's reads together (``Promise.all``) and the rows' reads
alongside the parent's; here they run in code order, so the step a failure
names is the first failing read in that order. Every read only reads.

evo runs no N1QL of its own: its reads are the base readers
(:class:`..page_data.PageData`) and ``Goal.fetchObjectForParticipant``.
"""

from __future__ import annotations

from typing import Any, ClassVar, Final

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
    start_of_week,
    to_utc,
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
    js_strict_eq,
    js_sub,
    moment_input,
    ms_to_seconds,
    page_method,
    participant_tz,
)

__all__ = ["EVO_KEY", "EvoPageController", "EvoPageData", "EvoPageView"]

EVO_KEY: Final = "evo"

# evPageView.js 448-454: DailyControl.types, in orderedTypes order.
_SUMMARY: Final = "Summary"
_NUTRITION: Final = "Nutrition"
_ACTIVITY: Final = "Activity"

# evPageData.js 45-59: appGroup -> condition label.
_CONDITIONS: Final[tuple[tuple[int, str], ...]] = (
    (0, "Run In 0"),
    (1, "App 1"),
    (2, "No App 2"),
    (3, "Failed Run In 3"),
)


def _sum_field(items: Any, name: str) -> Any:
    """``items.reduce((sum, x) => sum + x[name], 0)``."""
    total: Any = 0
    for item in js_list(items):
        total = js_add(total, js_prop(item, name))
    return total


class EvoPageData(PageData):
    """``EVPageData`` (``evPageData.js``)."""

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (12-27)."""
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
        """``calories`` (33-39): ``parseInt`` of the foods' calorie sum."""
        return js_parse_int(_sum_field(self.field("foods"), "calories"))

    @property
    def condition(self) -> str:
        """``condition`` (45-59): the latest condition's ``appGroup`` label."""
        latest = self.latest_condition
        if js_truthy(latest):
            group = js_prop(latest, "appGroup")
            for value, label in _CONDITIONS:
                if js_strict_eq(group, value):
                    return label
        return "Unknown"

    @property
    def group(self) -> Any:
        """``group`` (66-72): the latest condition's ``appGroup``, else 0."""
        latest = self.latest_condition
        if js_truthy(latest):
            return js_prop(latest, "appGroup")
        return 0

    @property
    def fat(self) -> int | float:
        """``fat`` (78-84)."""
        return js_parse_int(_sum_field(self.field("foods"), "fat"))

    @property
    def formatted_start_date(self) -> str:
        """``formattedStartDate`` (90-96).

        With a participant ``tz`` frame reads an undeclared ``timezone``
        (a ``ReferenceError``); the evo views only call it on rows, which
        never fetch a participant.
        """
        participant = self.field("participant")
        if js_truthy(participant) and js_truthy(js_prop(participant, "tz")):
            raise NameError("timezone is not defined")
        return format_moment(self.field("start_date"), "M/D/YYYY")

    @property
    def weight(self) -> Any:
        """``weight`` (102-108): the last weight's ``weight``, else 0."""
        weights = js_list(self.field("weights"))
        last = weights[-1] if weights else MISSING
        if js_truthy(last):
            return js_prop(last, "weight")
        return 0.0

    def _latest(self, name: str) -> Any:
        latest = self.latest_condition
        if js_truthy(latest):
            return js_prop(latest, name)
        return "-"

    @property
    def coaching(self) -> Any:
        """``coaching`` (114-121)."""
        return self._latest("coaching")

    @property
    def meal_replacements(self) -> Any:
        """``mealReplacements`` (127-134)."""
        return self._latest("mealReplacements")

    @property
    def notification_group(self) -> Any:
        """``notificationGroup`` (140-147)."""
        return self._latest("notificationGroup")

    @property
    def weight_delta(self) -> Any:
        """``weightDelta`` (153-159): the first condition's ``weightDelta``, else 0."""
        conditions = self.field("conditions")
        first = conditions[0] if isinstance(conditions, list) and conditions else MISSING
        if js_truthy(first):
            return js_prop(first, "weightDelta")
        return 0.0

    # ----------------------------------------------------------------- helpers

    def _tz(self) -> Any:
        """``this.participant && this.participant['tz']``: the zone name when both are truthy."""
        participant = self.field("participant")
        if not js_truthy(participant):
            return None
        tz = js_prop(participant, "tz")
        return tz if js_truthy(tz) else None

    def fetch_goals(self) -> Any:
        """``fetchGoals`` (166-181): the participant zone's week start to the end of the day.

        With a participant ``tz``: ``Moment.tz(startDate, tz).startOf('week')``
        (Sunday) and ``Moment.tz(endDate, tz).endOf('day')``, each
        ``valueOf() / 1000`` (so the end carries ``.999``); else the unix
        bounds.
        """
        from .. import model_views

        tz = self._tz()
        if tz is not None:
            start_moment = tz_parse(self._moment("start_date"), tz)
            end_moment = tz_parse(self._moment("end_date"), tz)
            start = ms_to_seconds(None if start_moment is None else start_of_week(start_moment))
            end = ms_to_seconds(None if end_moment is None else end_of_day(end_moment))
        else:
            start = self._unix("start_date")
            end = self._unix("end_date")
        self.goals = model_views.goals_by_start_date(self.cb_admin, self.field("owner"), start, end)
        return self.goals

    def fetch_inputs(self) -> dict[str, Any]:
        """``fetchInputs`` (183-191)."""
        inputs = super().fetch_inputs()
        inputs.update({"owner": self.owner, "startDate": self.start_date, "endDate": self.end_date})
        return inputs

    def validate_input_for(self, page_id: str) -> None:
        """``_validateInputFor`` (193-204): ``cbAdmin``, ``owner``, ``startDate``, ``endDate``.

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
        """``fetchFor`` (206-214)."""
        name = page_method(self.page_ids, page_id)
        if name is not None:
            self.validate_input_for(page_id)
            call_page_method(self, name)

    # ---------------------------------------------------------- page fetches

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (328-363): one row per iso week of the window."""
        self.fetch_participant()
        tz = self._tz()
        start = self.start_date
        end = self.end_date
        if tz is not None:
            start = in_zone(start, tz)
            end = in_zone(end, tz)
        start = None if start is None else start_of_isoweek(start)
        end = None if end is None else end_of_isoweek(end)
        week_input = self.fetch_inputs()
        weekly: list[EvoPageData] = []
        current = start
        while current is not None and end is not None and current <= end:
            week = in_zone(current, tz) if tz is not None else current
            assert week is not None
            week_input = {**week_input, "startDate": start_of_isoweek(week), "endDate": end_of_isoweek(week)}
            row = EvoPageData(week_input)
            weekly.append(row)
            row._fetch_week_row()
            current = add_days(current, 7)
        self.data_by_id["weekly"] = weekly
        self.fetch_conditions()

    def _day_bounds(self, day: str) -> tuple[Any, Any]:
        """A day of ``datesByDay``: ``Moment.tz(day, tz)`` with a participant zone, else ``Moment(day)``."""
        tz = self._tz()
        moment = tz_parse(day, tz) if tz is not None else from_value(day)
        if moment is None:
            return None, None
        return start_of_day(moment), end_of_day(moment)

    def _fetch_daily_summary(self) -> None:
        """``_fetchDailySummary`` (293-323): a nutrition and an activity row per day."""
        day_input = self.fetch_inputs()
        nutrition: list[EvoPageData] = []
        self.fetch_user_settings()
        self.fetch_participant()
        activity: list[EvoPageData] = []
        for day in self.dates_by_day:
            start, end = self._day_bounds(day)
            day_input = {**day_input, "startDate": start, "endDate": end}
            nutrition_row = EvoPageData(day_input)
            nutrition.append(nutrition_row)
            nutrition_row._fetch_daily_summary_nutrition_row()
            activity_row = EvoPageData(day_input)
            activity.append(activity_row)
            activity_row._fetch_daily_summary_activity_row()
        self.data_by_id["dailyNutrition"] = nutrition
        self.data_by_id["dailyActivity"] = activity
        self.fetch_conditions()
        self.fetch_goals()

    def _fetch_daily_summary_activity_row(self) -> None:
        """``_fetchDailySummaryActivityRow`` (385-390)."""
        self.fetch_activities()

    def _fetch_daily_summary_nutrition_row(self) -> None:
        """``_fetchDailySummaryNutritionRow`` (392-397)."""
        self.fetch_weights()
        self.fetch_user_foods()

    def _fetch_daily_activity(self) -> None:
        """``_fetchDailyActivity`` (221-242): the window's activities and a UTC-day chart row per day.

        The chart rows (``Moment(day).clone().utc().startOf('day')``) are
        fetched but the evo view never renders them.
        """
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_activities()
        day_input = self.fetch_inputs()
        chart: list[EvoPageData] = []
        for day in self.dates_by_day:
            moment = from_value(day)
            utc_day = None if moment is None else to_utc(moment)
            day_input = {
                **day_input,
                "startDate": None if utc_day is None else start_of_day(utc_day),
                "endDate": None if utc_day is None else end_of_day(utc_day),
            }
            datum = EvoPageData(day_input)
            chart.append(datum)
            datum._fetch_daily_activity_charts_data()
        self.data_by_id["dailyActivityChart"] = chart
        self.fetch_goals()

    def _fetch_daily_activity_charts_data(self) -> None:
        """``_fetchDailyActivityChartsData`` (367-372)."""
        self.fetch_activities()

    def _fetch_daily_nutrition(self) -> None:
        """``_fetchDailyNutrition`` (247-288): the window's foods and weights, and a chart row per day.

        With a participant zone the foods run from the zone's start of the
        first day to its end of the last day.
        """
        from ..couch import unix_or_nan

        self.fetch_user_settings()
        self.fetch_participant()
        tz = self._tz()
        if tz is not None:
            start_moment = tz_parse(self._moment("start_date"), tz)
            end_moment = tz_parse(self._moment("end_date"), tz)
            start = unix_or_nan(None if start_moment is None else start_of_day(start_moment))
            end = unix_or_nan(None if end_moment is None else end_of_day(end_moment))
            self.fetch_conditions()
            self.fetch_user_foods(start, end)
            self.fetch_weights()
        else:
            self.fetch_conditions()
            self.fetch_user_foods()
            self.fetch_weights()
        day_input = self.fetch_inputs()
        chart: list[EvoPageData] = []
        for day in self.dates_by_day:
            day_start, day_end = self._day_bounds(day)
            day_input = {**day_input, "startDate": day_start, "endDate": day_end}
            datum = EvoPageData(day_input)
            chart.append(datum)
            datum._fetch_daily_nutrition_charts_daily_data()
        self.data_by_id["dailyNutritionChart"] = chart
        self.fetch_goals()

    def _fetch_daily_nutrition_charts_daily_data(self) -> None:
        """``_fetchDailyNutritionChartsDailyData`` (374-379)."""
        self.fetch_user_foods()
        self.fetch_weights()

    def _fetch_week_row(self) -> None:
        """``_fetchWeekRow`` (403-413)."""
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_activities()
        self.fetch_user_foods()
        self.fetch_goals()


class EvoPageView(PageView):
    """``EVPageView`` (``evPageView.js``)."""

    data: EvoPageData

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

    def _generate_daily_summary(self) -> list[Any]:
        """``_generateDailySummary`` (56-81): the goals table unless the group is 0 (Run In)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_SUMMARY))
        if not js_strict_eq(self.data.group, 0):
            content.append(self.generate_daily_summary_goals_table())
        content.append(self.generate_daily_summary_nutrition_table())
        content.append(self.generate_daily_summary_activity_table())
        self.content = content
        return self.content

    def _generate_daily_activity(self) -> list[Any]:
        """``_generateDailyActivity`` (44-54)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_ACTIVITY))
        content.append(self.generate_manual_daily_activity_details_table())
        self.content = content
        return self.content

    def generate_manual_daily_activity_details_table(self) -> dict[str, Any]:
        """``generateManualDailyActivityDetailsTable`` (346-381): ``No Activity Data``, or one row per activity."""
        data = self.data
        rows: list[Any] = [TableHeader(["Date", "Type", "MVPA Mins", "MVPA Type"])]
        activities = js_list(data.field("activities"))
        if len(activities) == 0:
            rows.append(TableRow(["No Activity Data", "", "", ""]))
        else:
            for activity in activities:
                date = js_prop(activity, "date")
                tz = participant_tz(data)
                if js_truthy(tz):
                    date_of = format_moment(in_zone(from_unix(date), tz), "llll")
                else:
                    date_of = data.format_date("llll", date)
                rows.append(
                    TableRow([date_of, js_prop(activity, "paName"), js_prop(activity, "mvpa"), "Manual"])
                )
        title = js_add(
            js_add(js_add(js_add("Week ", data.week), " Manual Activity Details ("), data.date_range()), ")"
        )
        return Table(title, rows).generate_displayed()

    def _generate_daily_nutrition(self) -> list[Any]:
        """``_generateDailyNutrition`` (83-99)."""
        data = self.data
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_NUTRITION))
        content.append(self.generate_daily_nutrition_details_table())
        content.append(self.generate_daily_nutrition_meals_table())
        content.append(
            self.generate_daily_nutrition_chart_for(
                data.goal_calories, "Calories", "Avg Calories - ", "calories", "cals"
            )
        )
        content.append(
            self.generate_daily_nutrition_chart_for(data.goal_fat, "Fat Grams", "Avg Fat Grams - ", "fat", "grams")
        )
        content.append(
            self.generate_daily_nutrition_chart_for(
                data.goal_weight, "Weight", js_add("Current Weight - ", data.weight), "weight", "lbs", False
            )
        )
        self.content = content
        return self.content

    def generate_daily_nutrition_details_table(self) -> dict[str, Any]:
        """``generateDailyNutritionDetailsTable`` (106-127).

        ``latestWeight`` is the weight object (or -1), so frame's differences
        read ``NaN`` whenever a weight exists.
        """
        data = self.data
        latest = data.latest_weight
        rows: list[Any] = [
            TableHeader(["Starting Weight", "Wt Goal", "Tot Wt Lost", "Wt Loss To Go", "Cal Goal", "Fat Goal"]),
            TableRow(
                [
                    data.start_weight,
                    js_add(data.goal_weight, " lbs"),
                    js_add(js_sub(latest, data.start_weight), " lbs"),
                    js_add(js_sub(data.latest_weight, data.goal_weight), " lbs"),
                    js_add(data.goal_calories, " cals"),
                    js_add(data.goal_fat, " g"),
                ]
            ),
        ]
        title = js_add(js_add(js_add(js_add("Week ", data.week), " Details ("), data.date_range()), ")")
        return Table(title, rows).generate_displayed()

    def generate_daily_nutrition_meals_table(self) -> dict[str, Any]:
        """``generateDailyNutritionMealsTable`` (132-169): ``No Food``, or one row per food."""
        data = self.data
        foods = js_list(data.field("foods"))
        rows: list[Any] = []
        if len(foods) == 0:
            rows.append(TableRow(["No Food", "", "", "", "", ""]))
        else:
            rows.append(TableHeader(["Day & Date", "Time", "Food", "Calories", "Fat Grams"]))
            for food in foods:
                eaten_at = js_prop(food, "eatenAt")
                tz = participant_tz(data)
                if js_truthy(tz):
                    adjusted = in_zone(from_unix(eaten_at), tz)
                    eaten_date = format_moment(adjusted, "dddd L")
                    eaten_time = format_moment(adjusted, "hh:mm A")
                else:
                    eaten_date = data.format_date("dddd L", eaten_at)
                    eaten_time = data.format_date("hh:mm A", eaten_at)
                rows.append(
                    TableRow(
                        [
                            eaten_date,
                            eaten_time,
                            js_prop(food, "name"),
                            js_add(js_parse_int(js_prop(food, "calories")), " cal"),
                            js_add(js_parse_int(js_prop(food, "fat")), " g"),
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
        """``generateDailyNutritionChartFor`` (184-206): a line chart over the chart rows.

        Each point is labelled ``ddd`` of the row's start on the process
        zone's clock; the average is ``parseInt(sum / days)``.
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

    def generate_daily_summary_goals_table(self) -> dict[str, Any]:
        """``generateDailySummaryGoalsTable`` (212-240)."""
        data = self.data
        rows: list[Any] = [
            TableHeader(
                [
                    "Starting Weight",
                    "Weight Goal",
                    "Cal Budget",
                    "Fat Budget",
                    "PA Goal",
                    "Coaching",
                    "MR",
                    "Messages",
                ]
            ),
            TableRow(
                [
                    data.start_weight,
                    data.goal_weight,
                    data.goal_calories,
                    data.goal_fat,
                    data.goal_minutes,
                    data.coaching,
                    data.meal_replacements,
                    data.notification_group,
                ]
            ),
        ]
        title = js_add(js_add("Week ", data.week), " - Goals Summary")
        return Table(title, rows).generate_displayed()

    def generate_daily_summary_nutrition_table(self) -> dict[str, Any]:
        """``generateDailySummaryNutritionTable`` (246-268): one row per day."""
        rows: list[Any] = [TableHeader(["Date", "Weight", "Calories", "Fat"])]
        for datum in self.data.data_by_id["dailyNutrition"]:
            rows.append(
                TableRow(
                    [datum.formatted_start_date, datum.weight, datum.calories, js_add(datum.fat, " g")]
                )
            )
        title = js_add(js_add("Week ", self.data.week), " - Day by Day Nutrition Summary")
        return Table(title, rows).generate_displayed()

    def generate_daily_summary_activity_table(self) -> dict[str, Any]:
        """``generateDailySummaryActivityTable`` (274-291): one row per day."""
        rows: list[Any] = [TableHeader(["Date", "Total MVPA Mins"])]
        for datum in self.data.data_by_id["dailyActivity"]:
            rows.append(TableRow([datum.formatted_start_date, datum.manual_mvpa_minutes]))
        title = js_add(js_add("Week ", self.data.week), " - Day by Day Activity Summary")
        return Table(title, rows).generate_displayed()

    def generate_tabbed_controls(self, current: str) -> list[dict[str, Any]]:
        """``generateTabbedControls`` (341-344) over evo's ``DailyControl`` (441-511)."""
        data = self.data
        tabs = (
            (_SUMMARY, data.daily_summary_page_id),
            (_NUTRITION, data.daily_nutrition_page_id),
            (_ACTIVITY, data.daily_activity_page_id),
        )
        return daily_controls(data, current, tabs)

    def generate_participant_information_table(
        self, has_add_butt: bool = True, has_start_butt: bool = True
    ) -> dict[str, Any]:
        """``generateParticipantInformationTable`` (298-311)."""
        data = self.data
        rows: list[Any] = []
        if has_start_butt and js_strict_eq(data.group, 0):
            rows.append(self.generate_start_intervention_button())
        rows.append(TableHeader(["Participant #", "Condition"]))
        participant = data.field("participant")
        condition = data.condition
        rows.append(TableRow([js_prop(participant, "participantNumber"), condition]))
        return Table("Participant Information", rows).generate_displayed()

    def generate_start_intervention_button(self) -> Button:
        """``generateStartInterventionButton`` (317-321)."""
        return Button("Start Intervention", [Link("startIntervention", "GET", "startIntervention")])

    def generate_weekly_information_table(self) -> dict[str, Any]:
        """``generateWeeklyInformationTable`` (387-407)."""
        rows: list[Any] = [
            TableHeader(
                [
                    "Week #",
                    "Date Range",
                    "Calories",
                    "Fat",
                    "Weight Delta",
                    "PA Mins",
                    "Coach",
                    "MR.",
                    "Messages",
                ]
            )
        ]
        for datum in self.data.data_by_id["weekly"]:
            rows.append(self.generate_week_row_from(datum))
        return Table("Weekly Breakdown", rows).generate_displayed()

    def generate_week_row_from(self, data: EvoPageData) -> TableRow:
        """``generateWeekRowFrom`` (414-433): the week's row, linking its daily summary."""
        pid = js_prop(self.data.field("participant"), "couchId")
        start = format_moment(from_value(data.start_date), "YYYY-MM-DD")
        end = format_moment(from_value(data.end_date), "YYYY-MM-DD")
        page_id = self.data.daily_summary_page_id
        href = js_add(f"/pages/{page_id}?owner=", pid) + f"&startDate={start}&endDate={end}"
        link = Link("dailySummary", "GET", href)
        displayed = [
            data.week,
            data.date_range(),
            data.calories,
            data.fat,
            data.weight_delta,
            data.manual_mvpa_minutes,
            data.coaching,
            data.meal_replacements,
            data.notification_group,
        ]
        return TableRow(displayed, [link])


class EvoPageController(PageController):
    """``EVPageController`` (``evPageController.js``)."""

    namespace = "ev"
    rel_href = "/rels/evo/rel"
    page_data_cls = EvoPageData
    page_view_cls = EvoPageView
