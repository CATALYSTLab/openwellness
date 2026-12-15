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
  ``type(self)(...)``, so they are this class.

Everything else (the dates, ``Condition.fetchForParticipant``, the posts,
conversations and buddy reads, every other page) is fitToThriveMind's code,
imported from :mod:`.slot2_a`, never redefined. optToMove has no statement
of its own.
"""

from __future__ import annotations

from typing import Final

from ..controller import PageController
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


class OptToMovePageView(FitToThriveMindPageView):
    """``optToMovePageView`` (``optToMovePageView.js``)."""

    data: OptToMovePageData


class OptToMovePageController(PageController):
    """``optToMovePageController`` (``optToMovePageController.js``)."""

    namespace = OPT_TO_MOVE_KEY
    rel_href = "/rels/optToMove/rel"
    page_data_cls = OptToMovePageData
    page_view_cls = OptToMovePageView
