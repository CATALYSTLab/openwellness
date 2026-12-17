"""smarter: frame's SMARTER study page controller (D-26 overflow, 11-24).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/smarter/``:

* ``smarterPageController.js`` (17 lines): namespace ``smarter``, relHref
  ``/rels/smarter/rel``, :class:`SmarterPageData` and
  :class:`SmarterPageView`;
* ``smarterPageData.js`` (575 lines): the constructor (22-53), the getters
  (55-257), the per-page fetches (259-469), the reads (471-527) and
  ``fetchInputs``/``_validateInputFor``/``fetchFor`` (529-571);
* ``smarterPageView.js`` (621 lines): one generator per page id and the
  ``DailyControl`` tabs (Summary, Activity, Nutrition).

Page ids (``pageIDs``, in frame's order): ``weekly``, ``dailySummary``,
``dailyActivity``, ``dailyNutrition``, ``info``, ``participants``.

smarter is frame's copy of stellar (``api/server/models/pages/stellar/``)
with named changes: ``diff -w`` of the PageData files changes 122 lines and
of the PageView files 241 (the closest other study changes 602 and 538). So
:class:`SmarterPageData` and :class:`SmarterPageView` subclass
:mod:`.slot1_b`'s :class:`~.slot1_b.StellarPageData` and
:class:`~.slot1_b.StellarPageView` and override only what frame's copy
changed. Stellar builds its rows as ``type(self)``, so smarter's rows run
smarter's getters.

What smarter changes (PageData):

* no ``dailySmoking`` page id (stellar 38, 47);
* ``appGroup()`` (148-172) in place of stellar's ``condition(type)``;
* ``_fetchWeekly`` (296-320): each row starts at
  ``Moment(curDate).startOf('isoWeek')`` (the same instant: ``curDate`` is
  already an iso-week start) and the parent reads only the participant,
  conditions, coach and Fitbit record, not stellar's Fitbit records,
  activities and cigarettes (stellar 337-339).

The rest of smarter's PageData is stellar's text: the totals, ``weight``,
``weightDelta``, ``calculateWeekNumber``, ``formattedStartDate``,
``fitbitStatus``, ``daysLogged``, ``fetchGoalFor``, ``percentGoalComplete``,
``fetchWeeklyGoals`` (507-513, ``Goal.fetchGoalByType`` kind 0 over the UTC
days: :func:`.slot1_b.goals_by_type`, ``N1QL_GOALS_BY_TYPE``),
``fetchInputs``, ``_validateInputFor``, ``fetchFor``, ``_fetchParticipants``
(263-278), ``_fetchParticipantRow`` (280-289), ``_fetchInfo`` (322-331),
``_fetchWeekRow`` (337-352), ``_fetchDailySummary`` (359-378) and its row
(386-397), ``_fetchDailyActivity`` (404-427) and its chart rows (429-434),
``_fetchDailyNutrition`` (441-462) and its chart rows (464-469).
``totalsatfat`` is defined twice (98-109 and 111-122) with the same text; a
class body keeps the later, which equals stellar's.

Not ported, because no smarter page id reaches them: ``fetchCigarettes``
(defined twice, 232-237 and 482-488; stellar called it from ``weekly`` and
``dailySmoking``, which smarter drops), ``fetchConversations`` (475-480),
``fetchPosts`` (493-497; it reads an undeclared ``channel``) and
``fetchDailyGoals`` (521-527; only stellar's ``dailySmoking`` read it). They
stay inherited from stellar's port where stellar has them, and no smarter
page calls them.

frame starts each page's reads together (``Promise.all``) and the rows' reads
alongside the parent's; here they run in code order, so the step a failure
names is the first failing read in that order. Every read only reads.
"""

from __future__ import annotations

from typing import Any, ClassVar, Final

from ...summary import js_add
from ..components import Button, Table, TableHeader, TableRow, js_truthy
from ..controller import PageController
from ..link import Link
from ..moment import add_days, end_of_isoweek, start_of_isoweek
from ..page_data import js_prop
from . import daily_controls, js_in, js_strict_eq
from .slot1_b import StellarPageData, StellarPageView

__all__ = ["SMARTER_KEY", "SmarterPageController", "SmarterPageData", "SmarterPageView"]

SMARTER_KEY: Final = "smarter"

# smarterPageView.js 556-571: DailyControl.types, in orderedTypes order.
_SUMMARY: Final = "Summary"
_ACTIVITY: Final = "Activity"
_NUTRITION: Final = "Nutrition"

# smarterPageData.js 152-165: appGroup -> label.
_APP_GROUPS: Final[tuple[tuple[int, str], ...]] = (
    (0, "Run In"),
    (1, "Failure"),
    (2, "DPP"),
    (3, "Self Guided"),
    (4, "App"),
)


class SmarterPageData(StellarPageData):
    """``smarterPageData`` (``smarterPageData.js``): stellar's with smarter's changes."""

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        """The constructor (22-53): stellar's, without ``dailySmoking``."""
        super().__init__(page_input)
        del self.daily_smoking_page_id
        self.page_ids = {
            self.weekly_page_id: "_fetch_weekly",
            self.daily_summary_page_id: "_fetch_daily_summary",
            self.daily_activity_page_id: "_fetch_daily_activity",
            self.daily_nutrition_page_id: "_fetch_daily_nutrition",
            self.info_page_id: "_fetch_info",
            self.participants_id: "_fetch_participants",
        }

    def app_group(self) -> str:
        """``appGroup()`` (148-172): the latest condition's ``appGroup`` label.

        ``'?'`` for another value, ``'Missing App Group'`` when the condition
        has no ``appGroup`` key, ``'No Condition'`` when the latest condition
        is ``null`` and ``'-'`` otherwise. ``"appGroup" in c`` throws on a
        truthy non-object.
        """
        latest = self.latest_condition
        if js_truthy(latest):
            if js_in("appGroup", latest):
                group = js_prop(latest, "appGroup")
                for value, label in _APP_GROUPS:
                    if js_strict_eq(group, value):
                        return label
                return "?"
            return "Missing App Group"
        if latest is None:
            return "No Condition"
        return "-"

    def _fetch_weekly(self) -> None:
        """``_fetchWeekly`` (296-320): one row per iso week of the window.

        Unlike stellar, the parent reads only the participant, conditions,
        coach and Fitbit record after the rows.
        """
        start_date = self._moment("start_date")
        end_date = self._moment("end_date")
        start = None if start_date is None else start_of_isoweek(start_date)
        end = None if end_date is None else end_of_isoweek(end_date)
        week_input = self.fetch_inputs()
        weekly: list[SmarterPageData] = []
        self.fetch_user_settings()
        current = start
        while current is not None and end is not None and current < end:
            week_input = {**week_input, "startDate": start_of_isoweek(current), "endDate": end_of_isoweek(current)}
            row = type(self)(week_input)
            row.settings = self.field("settings")
            weekly.append(row)
            row._fetch_week_row()
            current = add_days(current, 7)
        self.data_by_id["weekly"] = weekly
        self.fetch_participant()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()


class SmarterPageView(StellarPageView):
    """``smarterPageView`` (``smarterPageView.js``): stellar's with smarter's changes.

    Changed: no ``dailySmoking`` page and no Averages table on ``weekly``;
    the participant information table (179-203), the conditions table
    (100-123), the weekly table's ``Activity Goal`` header (220), the
    nutrition details without the protein goal (369-382), the week number in
    the nutrition and weight titles (``calculateWeekNumber()`` for
    ``data.week``) and three tabs (549-619). Inherited unchanged, compared
    line by line with stellar's text: ``generateParticipants`` (132-162), the
    paging (164-172), ``generateWeekRowFrom`` (238-260), the daily summary
    table (264-294), the activity tables (298-362), the meals table
    (387-426), the weight tables (430-500) and the info and participant-list
    pages (76-95). The meals and weight-log tables read ``participant.tz``
    per row where stellar reads it once; the bodies are the same.
    """

    data: SmarterPageData

    page_ids: ClassVar[dict[str, str]] = {
        "weekly": "_generate_weekly",
        "dailySummary": "_generate_daily_summary",
        "dailyActivity": "_generate_daily_activity",
        "dailyNutrition": "_generate_daily_nutrition",
        "info": "_generate_participant_info",
        "participants": "_generate_participant_list",
    }

    def _generate_weekly(self) -> list[Any]:
        """``_generateWeekly`` (29-35): no Averages table."""
        self.content = [
            self.generate_participant_information_table(),
            self.generate_weekly_information_table(),
        ]
        return self.content

    def generate_participant_information_table(
        self, has_add_butt: bool = True, has_start_butt: bool = True
    ) -> dict[str, Any]:
        """``generateParticipantInformationTable`` (179-203).

        A truthy latest condition gives the Meal Replacements cell, and with
        ``hasStartButt`` and ``appGroup === 0`` the Start Intervention button
        first; with no condition the cell is ``''``.
        """
        data = self.data
        participant = data.field("participant")
        latest = data.latest_condition
        rows: list[Any] = []
        meal_replacements: Any = ""
        if js_truthy(latest):
            if has_start_butt and js_strict_eq(js_prop(latest, "appGroup"), 0):
                rows.append(self.generate_start_intervention_button())
            meal_replacements = "True" if js_truthy(js_prop(latest, "mealReplacements")) else "False"
        rows.append(TableHeader(["Participant #", "Coach", "Condition", "Meal Replacements", "Fitbit Status"]))
        rows.append(
            TableRow(
                [
                    js_prop(participant, "participantNumber"),
                    data.coach_last_first_name,
                    data.app_group(),
                    meal_replacements,
                    data.fitbit_status,
                ]
            )
        )
        return Table("Participant Information", rows).generate_displayed()

    def generate_start_intervention_button(self) -> Button:
        """``generateStartInterventionButton`` (508-512)."""
        return Button("Start Intervention", [Link("startIntervention", "GET", "startIntervention")])

    def generate_weekly_information_table(self) -> dict[str, Any]:
        """``generateWeeklyInformationTable`` (210-231): stellar's, its goal column ``Activity Goal``."""
        rows: list[Any] = [
            TableHeader(["Week #", "Dates", "Total Weight Delta", "MVPA Total", "Activity Goal", "% Goal Met", "Steps"])
        ]
        for datum in self.data.data_by_id["weekly"]:
            rows.append(self.generate_week_row_from(datum))
        return Table("Weekly Breakdown", rows).generate_displayed()

    def generate_condition_info(self) -> dict[str, Any]:
        """``generateConditionInfo`` (100-123): ``appGroup()`` and Meal Replacements.

        ``mr`` is ``'No Condition'``, ``'True'`` or ``'False'``, each a
        non-empty string, so the cell ``mr ? "True" : "False"`` is always
        ``'True'``.
        """
        data = self.data
        latest = data.latest_condition
        meal_replacements: Any = "No Condition"
        if js_truthy(latest):
            meal_replacements = "True" if js_truthy(js_prop(latest, "mealReplacements")) else "False"
        rows: list[Any] = [
            TableHeader(["Condition", "Meal Replacements"]),
            TableRow([data.app_group(), "True" if js_truthy(meal_replacements) else "False"]),
        ]
        return Table("Participant Current Conditions", rows).generate_displayed()

    def _week_label(self) -> Any:
        """smarter's nutrition and weight titles print ``data.calculateWeekNumber()`` (380, 424, 462, 498)."""
        return self.data.calculate_week_number()

    def generate_daily_nutrition_details_table(self) -> dict[str, Any]:
        """``generateDailyNutritionDetailsTable`` (369-382): stellar's without the Protein Goal."""
        data = self.data
        rows: list[Any] = [
            TableHeader(["Cal Goal", "Fat Goal"]),
            TableRow([js_add(data.goal_calories, " cals"), js_add(data.goal_fat, " g")]),
        ]
        return Table(self._details_title(), rows).generate_displayed()

    def generate_tabbed_controls(self, current: str) -> list[dict[str, Any]]:
        """``generateTabbedControls`` (530-533) over smarter's ``DailyControl`` (549-619)."""
        data = self.data
        tabs = (
            (_SUMMARY, data.daily_summary_page_id),
            (_ACTIVITY, data.daily_activity_page_id),
            (_NUTRITION, data.daily_nutrition_page_id),
        )
        return daily_controls(data, current, tabs)


class SmarterPageController(PageController):
    """``smarterPageController`` (``smarterPageController.js``)."""

    namespace = "smarter"
    rel_href = "/rels/smarter/rel"
    page_data_cls = SmarterPageData
    page_view_cls = SmarterPageView
