"""optToMove: frame's OPT2MOVE study page controller (D-26 slot 3, 11-16).

Frame (``api`` @ ``59dc146``), ``api/server/models/pages/optToMove/``:

* ``optToMovePageController.js`` (17 lines): namespace ``optToMove``,
  relHref ``/rels/optToMove/rel``, :class:`OptToMovePageData` and
  :class:`OptToMovePageView`;
* ``optToMovePageData.js`` (893 lines) and ``optToMovePageView.js`` (780
  lines): copies of fitToThriveMind's (``fitToThriveMindPageData.js``, 911
  lines, and ``fitToThriveMindPageView.js``, 781), with the class names
  changed.

Page ids (``pageIDs``, in frame's order, as fitToThriveMind's): ``weekly``,
``dailySummary``, ``dailyActivity``, ``dailyBuddy``, ``info``,
``participants``, ``dailyMind``, ``dailyPamind``, ``ecoach``,
``notifications``.

So each class here subclasses its :mod:`.slot2_a` counterpart and overrides
only what frame's copy changed (``diff -w`` of the two files):

* every child row is ``new optToMovePageData(...)``: the slot2_a rows are
  ``type(self)(...)``, so they are this class;
* ``shortCondition`` (``optToMovePageData.js`` 173-179): the PAMind part is
  ``'Pa '``/``'- '`` (fitToThriveMind's ``'Pa'``/``'-'``), so every short
  condition ends in a space;
* last week's zone minutes is the getter ``lastWeeksfitbitHRmins`` (108-120;
  fitToThriveMind's ``fetchLastWeeksfitbitHRmins``, same body);
* ``_fetchParticipantRow`` (334-351) reads the settings, then the
  conditions, coach, Fitbit, Fitbit records, heart records and last week's
  heart and Fitbit records; its ``fetchLatestPost`` is commented out;
* ``generateParticipants`` (``optToMovePageView.js`` 185-230) has no ``Last
  Message`` column and prints ``lastWeeksfitbitHRmins``.

Everything else (the dates, ``Condition.fetchForParticipant``, the posts,
conversations and buddy reads, every other page) is fitToThriveMind's code,
imported from :mod:`.slot2_a`, never redefined. optToMove has no statement
of its own.
"""

from __future__ import annotations

from typing import Any, Final

from ...summary import js_add
from ..components import Table, TableHeader, TableRow
from ..controller import PageController
from ..link import Link
from ..page_data import js_prop
from .slot2_a import FitToThriveMindPageData, FitToThriveMindPageView

__all__ = [
    "OPT_TO_MOVE_KEY",
    "OptToMovePageController",
    "OptToMovePageData",
    "OptToMovePageView",
]

OPT_TO_MOVE_KEY: Final = "optToMove"


class OptToMovePageData(FitToThriveMindPageData):
    """``optToMovePageData`` (``optToMovePageData.js``)."""

    @property
    def short_condition(self) -> str:
        """``shortCondition`` (173-179): each part ends in a space, PAMind's too."""
        bd = "Bd " if self.condition("Buddy") == "True" else "- "
        ec = "Ec " if self.condition("eCoach") == "True" else "- "
        md = "Md " if self.condition("Mind") == "True" else "- "
        pa = "Pa " if self.condition("PAMind") == "True" else "- "
        return bd + ec + md + pa

    @property
    def last_weeks_fitbit_hr_mins(self) -> Any:
        """``lastWeeksfitbitHRmins`` (108-120): last week's zone minutes, ``'-'`` for ``null``."""
        return self.fetch_last_weeks_fitbit_hr_mins

    def _fetch_participant_row(self) -> None:
        """``_fetchParticipantRow`` (334-351): no ``fetchLatestPost`` (commented out in frame)."""
        self.fetch_user_settings()
        self.fetch_conditions()
        self.fetch_coach()
        self.fetch_fitbit()
        self.fetch_fitbit_records()
        self.fetch_fitbit_heart_records()
        self.fetch_last_week_fitbit_heart_records()
        self.fetch_last_week_fitbit_records()


class OptToMovePageView(FitToThriveMindPageView):
    """``optToMovePageView`` (``optToMovePageView.js``)."""

    data: OptToMovePageData

    def generate_participants(self) -> dict[str, Any]:
        """``generateParticipants`` (185-230): fitToThriveMind's without the ``Last Message`` column."""
        rows: list[Any] = [
            TableHeader(["ID", "Coach", "Condition", "Week", "Zone Mins", "Steps", "Wave", "Fitbit Status"])
        ]
        participant_data = self.data.field("participant_data")
        if js_prop(participant_data, "length") == 0:
            rows.append(TableRow(["No participants to display"]))
        else:
            for row in participant_data:
                couch_id = js_prop(row.field("participant"), "couchId")
                href = js_add(js_add("/dashboard/participant/", couch_id), "/goals/list")
                link = Link("participant", "GET", href)
                rows.append(
                    TableRow(
                        [
                            row.participant_num,
                            row.coach_last_first_name,
                            row.short_condition,
                            row.calculate_week_number(),
                            js_add(js_add(row.fetchfitbit_hr_mins("mvpa"), " / "), row.last_weeks_fitbit_hr_mins),
                            js_add(js_add(row.fitbit_steps, " / "), row.last_weeks_fitbit_steps),
                            row.wave,
                            row.fitbit_status,
                        ],
                        [link],
                    )
                )
        return Table("Select Participant", rows).generate_displayed()


class OptToMovePageController(PageController):
    """``optToMovePageController`` (``optToMovePageController.js``)."""

    namespace = OPT_TO_MOVE_KEY
    rel_href = "/rels/optToMove/rel"
    page_data_cls = OptToMovePageData
    page_view_cls = OptToMovePageView
