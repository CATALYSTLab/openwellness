"""frame's page components (R3, 11-12).

Frame: ``api/server/models/pages/components/*.js`` (frame ``api`` @
``59dc146``): ``component.js`` (the base and its ``types``), ``table.js``,
``tableHeader.js``, ``tableRow.js``, ``button.js``, ``chart.js``,
``chartData.js``, ``chartGoalLine.js``, ``chartOptions.js``,
``chartSubtitle.js``, ``tabbedControl.js`` and ``paging.js``.

``Component.generateDisplayed()`` (component.js 36-68) builds the JSON a
page sends: ``type``, then ``title`` when truthy, then every own property
in creation order (``type``, ``title``, ``content``, ``_links``, then the
subclass's own, then any set later) whose value is truthy in JavaScript. An
array value is copied with each truthy element that has
``generateDisplayed`` replaced by its result; any other value is kept as
is. JavaScript truthiness is reproduced (:func:`js_truthy`): ``0``, ``''``,
``null``, ``undefined``, ``false`` and ``NaN`` are dropped, while an empty
array or object is kept.

Python attributes keep insertion order like JavaScript's own properties, so
each class assigns its fields in the JS constructor's order. A property
added after construction (``table.googleHealthLinked = true`` in
``pageView.js``) goes through :meth:`Component.set`.

:func:`js_plain` is ``JSON.stringify``'s view of what a PageView returns:
components and Links not yet displayed are written with all their own
fields, Mongo ids and dates as frame's drivers serialize them.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, ClassVar, Final

from bson import ObjectId

from ...shared.joi import MISSING
from ...shared.js_json import iso_ms
from .link import Link

__all__ = [
    "Button",
    "Chart",
    "ChartData",
    "ChartGoalLine",
    "ChartOptions",
    "ChartSubtitle",
    "Component",
    "Paging",
    "TabbedControl",
    "Table",
    "TableHeader",
    "TableRow",
    "js_plain",
    "js_truthy",
]

# component.js 3-15, in frame's order.
TYPES: Final[dict[str, str]] = {
    "table": "Table",
    "tableHeader": "TableHeader",
    "tableRow": "TableRow",
    "button": "Button",
    "chart": "Chart",
    "chartSubtitle": "ChartSubtitle",
    "chartData": "ChartData",
    "chartGoalLine": "ChartGoalLine",
    "tabbedControl": "TabbedControl",
    "chartOptions": "ChartOptions",
    "paging": "Paging",
}


def js_truthy(value: Any) -> bool:
    """JavaScript's ``!!value`` for the values a page holds."""
    if value is None or value is MISSING or value is False:
        return False
    if isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        return not (value == 0 or (isinstance(value, float) and math.isnan(value)))
    if isinstance(value, str):
        return value != ""
    return True


class Component:
    """``Component``: the base of every displayed page element."""

    types: ClassVar[dict[str, str]] = TYPES

    def __init__(self, type_: str) -> None:
        self.type = type_
        self.title: Any = None
        self.content: Any = None
        self._links: Any = None

    def set(self, name: str, value: Any) -> None:
        """A property added after construction, after every existing one."""
        setattr(self, name, value)

    def generate_displayed(self) -> dict[str, Any]:
        """``generateDisplayed()`` (component.js 36-68)."""
        displayed: dict[str, Any] = {"type": self.type}
        if js_truthy(self.title):
            displayed["title"] = self.title
        for key, value in vars(self).items():
            if not js_truthy(value):
                continue
            if isinstance(value, (list, tuple)):
                displayed[key] = [
                    item.generate_displayed()
                    if js_truthy(item) and callable(getattr(item, "generate_displayed", None))
                    else item
                    for item in value
                ]
            else:
                displayed[key] = value
        return displayed


class Table(Component):
    """``TableComponent(title='', content=null, links=null)`` (table.js)."""

    def __init__(self, title: str = "", content: Any = None, links: Any = None) -> None:
        super().__init__(TYPES["table"])
        self.title = title
        self.content = content
        self._links = links


class TableHeader(Component):
    """``TableHeaderComponent(content, links=null)`` (tableHeader.js)."""

    def __init__(self, content: Any = MISSING, links: Any = None) -> None:
        super().__init__(TYPES["tableHeader"])
        self.content = content
        self._links = links


class TableRow(Component):
    """``TableRowComponent(content, links=null)`` (tableRow.js)."""

    def __init__(self, content: Any = MISSING, links: Any = None) -> None:
        super().__init__(TYPES["tableRow"])
        self.content = content
        self._links = links


class Button(Component):
    """``ButtonComponent(title='', links=null)`` (button.js)."""

    def __init__(self, title: str = "", links: Any = None) -> None:
        super().__init__(TYPES["button"])
        self.title = title
        self._links = links


class Chart(Component):
    """``ChartComponent(title='', content=null, chartType=null)`` (chart.js)."""

    types: ClassVar[dict[str, str]] = {
        "bar": "Bar",
        "line": "Line",
        "actigraph": "Actigraph",
        "floating": "Floating",
    }

    def __init__(self, title: str = "", content: Any = None, chart_type: Any = None) -> None:
        super().__init__(TYPES["chart"])
        self.title = title
        self.content = content
        self.chartType = chart_type


class ChartData(Component):
    """``ChartDataComponent(title='', content=null)`` (chartData.js)."""

    def __init__(self, title: str = "", content: Any = None) -> None:
        super().__init__(TYPES["chartData"])
        self.title = title
        self.content = content


class ChartGoalLine(Component):
    """``ChartGoalLineComponent(title='', content=[])`` (chartGoalLine.js)."""

    def __init__(self, title: str = "", content: Any = MISSING) -> None:
        super().__init__(TYPES["chartGoalLine"])
        self.title = title
        # A fresh [] per call, as JavaScript evaluates the default each time.
        self.content = [] if content is MISSING else content


class ChartOptions(Component):
    """``ChartOptionsComponent(title='', content=null)`` (chartOptions.js)."""

    def __init__(self, title: str = "", content: Any = None) -> None:
        super().__init__(TYPES["chartOptions"])
        self.title = title
        self.content = content


class ChartSubtitle(Component):
    """``ChartSubtitleComponent(title='')`` (chartSubtitle.js)."""

    def __init__(self, title: str = "") -> None:
        super().__init__(TYPES["chartSubtitle"])
        self.title = title


class TabbedControl(Component):
    """``TabbedControlComponent(title='', links=null)`` (tabbedControl.js)."""

    def __init__(self, title: str = "", links: Any = None) -> None:
        super().__init__(TYPES["tabbedControl"])
        self.title = title
        self._links = links


class Paging(Component):
    """``Paging(content=null, pagingType)`` (paging.js; frame names it ChartComponent)."""

    types: ClassVar[dict[str, str]] = {"items": "Items", "pages": "Pages"}

    def __init__(self, content: Any = None, paging_type: Any = MISSING) -> None:
        super().__init__(TYPES["paging"])
        self.content = content
        self.pagingType = paging_type


def js_plain(value: Any) -> Any:
    """What ``JSON.stringify`` reads from a rendered page value.

    A Component or Link is its own fields (a ``MISSING`` field is
    ``undefined``, which ``JSON.stringify`` omits from an object and writes
    as ``null`` in an array); an ObjectId is its hex string, a date its ISO
    string.
    """
    if isinstance(value, Component):
        value = dict(vars(value))
    elif isinstance(value, Link):
        value = value.to_json()
    if isinstance(value, dict):
        return {str(k): js_plain(v) for k, v in value.items() if v is not MISSING}
    if isinstance(value, (list, tuple)):
        return [None if item is MISSING else js_plain(item) for item in value]
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return iso_ms(value)
    return value
