"""optin: frame's OPTIN (mPower2) study page controller (D-26 overflow, 11-24).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/optin/``, keyed by
``STUDY_SPECIFIC.mPower2Id`` (``pageController.js`` 27-80 over ``config.js``
112-129; the legacy ``mPowerId`` key has no controller and gets the base):

* ``opPageController.js`` (17 lines): namespace ``op``, relHref
  ``/rels/optin/rel``, :class:`OptinPageData` and :class:`OptinPageView`;
* ``opPageData.js`` (374 lines): the constructor (9-24), the getters
  (30-183), ``fetchInputs``/``_validateInputFor``/``fetchFor`` (185-216) and
  the per-page fetches (223-371);
* ``opPageView.js`` (505 lines): one generator per page id and the
  ``DailyControl`` tabs (Summary, Nutrition, Activity).

Page ids (``pageIDs``, in frame's order): ``weekly``, ``dailySummary``,
``dailyNutrition``, ``dailyActivity``.

optin is frame's copy of evo (``api/server/models/pages/evo/``) with named
changes: ``diff -w`` of the PageData files changes 190 lines and of the
PageView files 126. So :class:`OptinPageData` and :class:`OptinPageView`
subclass :mod:`.slot1_a`'s :class:`~.slot1_a.EvoPageData` and
:class:`~.slot1_a.EvoPageView` and override only what frame's copy changed.
Every optin fetch that builds rows is overridden here, and builds them as
``type(self)``.

What optin changes (PageData):

* ``condition`` (58-74): no ``appGroup`` 2 label (frame comments it out);
* ``condition``, ``group`` (81-87), ``coaching`` (138-145),
  ``mealReplacements`` (151-158) and ``notificationGroup`` (164-171) read
  ``this.conditions.slice(-1).pop()``, which throws ``TypeError`` before any
  condition is fetched (evo's ``latestCondition`` answers ``null``);
* ``formattedStartDate`` (105-107): no participant-zone branch;
* ``weightType`` (125-131): the last weight's ``weightType``, else ``'-'``;
* no ``fetchGoals`` of its own: the base ``fetchGoals`` (``pageData.js``
  691-698, unix bounds, no participant zone);
* no participant zone anywhere in the page fetches, and Fitbit records read
  alongside the activities: ``_fetchDailyActivity`` (223-244) with local-day
  chart rows (325-330), ``_fetchDailyNutrition`` (249-269) with its chart
  rows (332-337), ``_fetchDailySummary`` (274-296) with its activity
  (343-348) and nutrition (350-355) rows, ``_fetchWeekly`` (301-321,
  ``while (curDate < end)``) and ``_fetchWeekRow`` (361-371).

optin's ``week`` (42-51) restates the base's (``pageData.js`` 386-394) and is
inherited. ``calories``, ``fat``, ``weight`` and ``weightDelta`` are evo's
text.

frame starts each page's reads together (``Promise.all``) and the rows' reads
alongside the parent's; here they run in code order, so the step a failure
names is the first failing read in that order. Every read only reads.

optin runs no N1QL of its own: its reads are the base readers
(:class:`..page_data.PageData`).
"""

from __future__ import annotations

from typing import Any, Final

from ....shared.joi import MISSING
from ...summary import js_add
from ..components import Table, TableHeader, TableRow, js_truthy
from ..controller import PageController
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
)
from ..page_data import PageData, js_parse_int, js_prop
from . import js_list, js_strict_eq, js_sub
from .slot1_a import EvoPageData, EvoPageView

__all__ = ["OPTIN_KEY", "OptinPageController", "OptinPageData", "OptinPageView"]

OPTIN_KEY: Final = "optin"

# opPageView.js 440-446: DailyControl.types.activity.
_ACTIVITY: Final = "Activity"

# opPageData.js 62-70: appGroup -> condition label (2 is commented out).
_CONDITIONS: Final[tuple[tuple[int, str], ...]] = (
    (0, "Run In 0"),
    (1, "App 1"),
    (3, "Failed Run In 3"),
)


class OptinPageData(EvoPageData):
    """``OPPageData`` (``opPageData.js``): evo's with optin's changes."""

    # ----------------------------------------------------------------- getters

    def _last_condition(self) -> Any:
        """``this.conditions.slice(-1).pop()``: ``undefined`` for none; unfetched throws."""
        conditions = self.field("conditions")
        if not isinstance(conditions, list):
            raise TypeError("Cannot read properties of undefined (reading 'slice')")
        return conditions[-1] if conditions else MISSING

    @property
    def condition(self) -> str:
        """``condition`` (58-74): the last condition's ``appGroup`` label, else ``'Unknown'``."""
        last = self._last_condition()
        if js_truthy(last):
            group = js_prop(last, "appGroup")
            for value, label in _CONDITIONS:
                if js_strict_eq(group, value):
                    return label
        return "Unknown"

    @property
    def group(self) -> Any:
        """``group`` (81-87): the last condition's ``appGroup``, else 0."""
        last = self._last_condition()
        if js_truthy(last):
            return js_prop(last, "appGroup")
        return 0

    def _latest(self, name: str) -> Any:
        """``coaching``, ``mealReplacements``, ``notificationGroup`` (138-171)."""
        last = self._last_condition()
        if js_truthy(last):
            return js_prop(last, name)
        return "-"

    @property
    def formatted_start_date(self) -> str:
        """``formattedStartDate`` (105-107)."""
        return format_moment(self.field("start_date"), "M/D/YYYY")

    @property
    def weight_type(self) -> Any:
        """``weightType`` (125-131): the last weight's ``weightType``, else ``'-'``."""
        weights = js_list(self.field("weights"))
        last = weights[-1] if weights else MISSING
        if js_truthy(last):
            return js_prop(last, "weightType")
        return "-"

    def fetch_goals(self) -> Any:
        """The base ``fetchGoals`` (``pageData.js`` 691-698): optin defines none."""
        return PageData.fetch_goals(self)

    # ---------------------------------------------------------- page fetches

    def _day_rows(self, day_input: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
        """``Moment(strDate).startOf('day')`` to ``endOf('day')`` for each day of ``datesByDay``."""
        rows: list[tuple[dict[str, Any], str]] = []
        for day in self.dates_by_day:
            moment = from_value(day)
            start = None if moment is None else start_of_day(moment)
            end = None if moment is None else end_of_day(moment)
            rows.append(({**day_input, "startDate": start, "endDate": end}, day))
        return rows

    def _fetch_daily_activity(self) -> None:
        """``_fetchDailyActivity`` (223-244): the window's records and activities, and a chart row per day.

        The chart rows are fetched but the optin view never renders them.
        """
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_goals()
        self.fetch_fitbit_records()
        self.fetch_activities()
        chart: list[OptinPageData] = []
        for row_input, _day in self._day_rows(self.fetch_inputs()):
            datum = type(self)(row_input)
            chart.append(datum)
            datum._fetch_daily_activity_charts_data()
        self.data_by_id["dailyActivityChart"] = chart

    def _fetch_daily_activity_charts_data(self) -> None:
        """``_fetchDailyActivityChartsData`` (325-330)."""
        self.fetch_fitbit_records()
        self.fetch_activities()

    def _fetch_daily_nutrition(self) -> None:
        """``_fetchDailyNutrition`` (249-269): the window's foods and weights, and a chart row per day."""
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_goals()
        self.fetch_user_foods()
        self.fetch_participant()
        self.fetch_weights()
        chart: list[OptinPageData] = []
        for row_input, _day in self._day_rows(self.fetch_inputs()):
            datum = type(self)(row_input)
            chart.append(datum)
            datum._fetch_daily_nutrition_charts_daily_data()
        self.data_by_id["dailyNutritionChart"] = chart

    def _fetch_daily_summary(self) -> None:
        """``_fetchDailySummary`` (274-296): a nutrition and an activity row per day, then the parent."""
        nutrition: list[OptinPageData] = []
        activity: list[OptinPageData] = []
        for row_input, _day in self._day_rows(self.fetch_inputs()):
            nutrition_row = type(self)(row_input)
            nutrition.append(nutrition_row)
            nutrition_row._fetch_daily_summary_nutrition_row()
            activity_row = type(self)(row_input)
            activity.append(activity_row)
            activity_row._fetch_daily_summary_activity_row()
        self.data_by_id["dailyNutrition"] = nutrition
        self.data_by_id["dailyActivity"] = activity
        self.fetch_user_settings()
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_goals()

    def _fetch_daily_summary_activity_row(self) -> None:
        """``_fetchDailySummaryActivityRow`` (343-348)."""
        self.fetch_fitbit_records()
        self.fetch_activities()

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (301-321): one row per iso week, ``while (curDate < end)``.

        Each row runs from ``Moment(curDate)`` (an iso-week start) to its
        ``endOf('isoWeek')``; then the parent reads the participant and the
        conditions (which read the settings first).
        """
        start = self.start_date
        end = self.end_date
        start = None if start is None else start_of_isoweek(start)
        end = None if end is None else end_of_isoweek(end)
        week_input = self.fetch_inputs()
        weekly: list[OptinPageData] = []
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
        """``_fetchWeekRow`` (361-371)."""
        self.fetch_user_settings()
        self.fetch_goals()
        self.fetch_conditions()
        self.fetch_fitbit_records()
        self.fetch_activities()
        self.fetch_user_foods()


class OptinPageView(EvoPageView):
    """``OPPageView`` (``opPageView.js``): evo's with optin's changes.

    Changed: the activity page's details table (200-239, Fitbit records and
    activities in place of evo's manual-only table), the nutrition details
    without ``Starting Weight`` (106-125), the meals table with no
    participant zone and a lowercase ``hh:mm a`` (130-157), the summary
    nutrition table's ``Weight Type`` (279-303), the summary activity table's
    five columns (309-332) and the week row's ``totalMVPAMinutes`` (406-425).
    Inherited unchanged, compared line by line with evo's text: the page
    generators (36-99, the activity page aside), the nutrition charts
    (172-194), the goals table (245-273), the participant table (339-352),
    the Start Intervention button (358-362), the tabs (370-373, 433-503) and
    the weekly table (379-399).
    """

    data: OptinPageData

    def _generate_daily_activity(self) -> list[Any]:
        """``_generateDailyActivity`` (44-54)."""
        content: list[Any] = [self.generate_participant_information_table(False, False)]
        content.extend(self.generate_tabbed_controls(_ACTIVITY))
        content.append(self.generate_daily_activity_details_table())
        self.content = content
        return self.content

    def generate_daily_activity_details_table(self) -> dict[str, Any]:
        """``generateDailyActivityDetailsTable`` (200-239): ``combinedActivity`` by date.

        A Fitbit row has four cells (its ``mvpaMinutes`` getter does not
        survive ``combinedActivity``'s spread, so it is ``undefined``); a
        manual row five, its date ``YYYY-MM-DD`` on the process zone's clock.
        """
        data = self.data
        rows: list[Any] = [TableHeader(["Date", "Steps", "MVPA Type", "MVPA Mins", "Type"])]
        combined = data.combined_activity
        if len(combined) == 0:
            rows.append(TableRow(["No Activity Data", "", "", ""]))
        else:
            for item in combined:
                if js_strict_eq(js_prop(item, "type"), "FitbitRecord"):
                    rows.append(
                        TableRow(
                            [js_prop(item, "fitbitDate"), js_prop(item, "steps"), "Fitbit", js_prop(item, "mvpaMinutes")]
                        )
                    )
                else:
                    rows.append(
                        TableRow(
                            [
                                format_moment(from_unix(js_prop(item, "date")), "YYYY-MM-DD"),
                                js_prop(item, "steps"),
                                "Manual",
                                js_prop(item, "mvpa"),
                                js_prop(item, "paName"),
                            ]
                        )
                    )
        title = js_add(js_add(js_add(js_add("Week ", data.week), " Details ("), data.date_range()), ")")
        return Table(title, rows).generate_displayed()

    def generate_daily_nutrition_details_table(self) -> dict[str, Any]:
        """``generateDailyNutritionDetailsTable`` (106-125): evo's without ``Starting Weight``.

        ``latestWeight`` is the weight object (or -1), so the differences
        read ``NaN`` whenever a weight exists.
        """
        data = self.data
        rows: list[Any] = [
            TableHeader(["Wt Goal", "Tot Wt Lost", "Wt Loss To Go", "Cal Goal", "Fat Goal"]),
            TableRow(
                [
                    js_add(data.goal_weight, " lbs"),
                    js_add(js_sub(data.latest_weight, data.start_weight), " lbs"),
                    js_add(js_sub(data.latest_weight, data.goal_weight), " lbs"),
                    js_add(data.goal_calories, " cals"),
                    js_add(data.goal_fat, " g"),
                ]
            ),
        ]
        title = js_add(js_add(js_add(js_add("Week ", data.week), " Details ("), data.date_range()), ")")
        return Table(title, rows).generate_displayed()

    def generate_daily_nutrition_meals_table(self) -> dict[str, Any]:
        """``generateDailyNutritionMealsTable`` (130-157): ``No Food``, or one row per food, no zone."""
        data = self.data
        foods = js_list(data.field("foods"))
        rows: list[Any] = []
        if len(foods) == 0:
            rows.append(TableRow(["No Food", "", "", "", "", ""]))
        else:
            rows.append(TableHeader(["Day & Date", "Time", "Food", "Calories", "Fat Grams"]))
            for food in foods:
                eaten_at = js_prop(food, "eatenAt")
                rows.append(
                    TableRow(
                        [
                            data.format_date("dddd L", eaten_at),
                            data.format_date("hh:mm a", eaten_at),
                            js_prop(food, "name"),
                            js_add(js_parse_int(js_prop(food, "calories")), " cal"),
                            js_add(js_parse_int(js_prop(food, "fat")), " g"),
                        ]
                    )
                )
        title = js_add(js_add("Week ", data.week), " Meals by Day")
        return Table(title, rows).generate_displayed()

    def generate_daily_summary_nutrition_table(self) -> dict[str, Any]:
        """``generateDailySummaryNutritionTable`` (279-303): evo's with ``Weight Type``."""
        rows: list[Any] = [TableHeader(["Date", "Weight", "Weight Type", "Calories", "Fat"])]
        for datum in self.data.data_by_id["dailyNutrition"]:
            rows.append(
                TableRow(
                    [
                        datum.formatted_start_date,
                        datum.weight,
                        datum.weight_type,
                        datum.calories,
                        js_add(datum.fat, " g"),
                    ]
                )
            )
        title = js_add(js_add("Week ", self.data.week), " - Day by Day Nutrition Summary")
        return Table(title, rows).generate_displayed()

    def generate_daily_summary_activity_table(self) -> dict[str, Any]:
        """``generateDailySummaryActivityTable`` (309-332).

        Frame's header names ``Manual Mins`` then ``Fitbit Mins`` and its
        cells give the Fitbit minutes then the manual ones; kept.
        """
        rows: list[Any] = [
            TableHeader(["Date", "Total MVPA Mins", "Manual Mins", "Fitbit Mins", "Fitbit Steps"])
        ]
        for datum in self.data.data_by_id["dailyActivity"]:
            rows.append(
                TableRow(
                    [
                        datum.formatted_start_date,
                        datum.total_mvpa_minutes,
                        datum.fitbit_mvpa_minutes,
                        datum.manual_mvpa_minutes,
                        datum.fitbit_steps,
                    ]
                )
            )
        title = js_add(js_add("Week ", self.data.week), " - Day by Day Activity Summary")
        return Table(title, rows).generate_displayed()

    def generate_week_row_from(self, data: EvoPageData) -> TableRow:
        """``generateWeekRowFrom`` (406-425): evo's with ``totalMVPAMinutes`` for the PA minutes."""
        pid = js_prop(self.data.field("participant"), "couchId")
        start = format_moment(from_value(data.start_date), "YYYY-MM-DD")
        end = format_moment(from_value(data.end_date), "YYYY-MM-DD")
        page_id = self.data.daily_summary_page_id
        href = js_add(f"/pages/{page_id}?owner=", pid) + f"&startDate={start}&endDate={end}"
        displayed = [
            data.week,
            data.date_range(),
            data.calories,
            data.fat,
            data.weight_delta,
            data.total_mvpa_minutes,
            data.coaching,
            data.meal_replacements,
            data.notification_group,
        ]
        return TableRow(displayed, [Link("dailySummary", "GET", href)])


class OptinPageController(PageController):
    """``OPPageController`` (``opPageController.js``)."""

    namespace = "op"
    rel_href = "/rels/optin/rel"
    page_data_cls = OptinPageData
    page_view_cls = OptinPageView
