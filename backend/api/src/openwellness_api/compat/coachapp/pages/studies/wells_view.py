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

from typing import TYPE_CHECKING, Any, ClassVar, Final

from .....event_handlers.hapi import js_string
from ..components import Button, Table, TableHeader, TableRow, js_truthy
from ..link import Link
from ..moment import format_moment, from_value
from ..page_data import js_prop
from ..page_view import PageView
from . import call_page_method, daily_controls, js_strict_eq, page_method

if TYPE_CHECKING:
    from .wells import WellsPageData

__all__ = ["WellsPageView"]

# wellsPageView.js 1166-1183: DailyControl.types, in orderedTypes' order.
_SUMMARY: Final = "Summary"
_ACTIVITY: Final = "Activity"
_NUTRITION: Final = "Nutrition"
_SLEEP: Final = "Sleep"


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
