"""frame's base ``PageController`` (R3, 11-12).

Frame: ``api/server/models/pages/pageController.js`` (149 lines, frame
``api`` @ ``59dc146``).

A controller pairs a PageData class (what to fetch) with a PageView class
(what to render) for one study. ``pageFor(input, pageId)`` builds the
PageData from the route's input, awaits ``fetchFor(pageId)``, then renders
``new PageView(data).generateContent(pageId)`` (``pageFor`` 95-99,
``_pageViewFor`` 130-134, ``_pageDataFor`` 143-148). The base pair fetches
nothing and renders the empty ``content`` list, so for a study with no
controller (``forStudy`` falls through to ``new PageController(studyId)`` at
line 80) every page id answers ``[]``.

Study controllers subclass this and set ``namespace``, ``page_data_cls`` and
``page_view_cls`` as frame's ~17-line study controllers do; which class a
study gets is :func:`..registry.controller_for` (frame's ``forStudy``).

Frame's async methods are plain methods here: the route runs the whole page
in a worker thread, as the other compat reads do.
"""

from __future__ import annotations

from typing import Any, ClassVar, Final

from .page_data import PageData
from .page_view import PageView

__all__ = ["BASE_HREF", "PageController"]

# frame's _baseHref (line 15); the links template a study's pages hang from.
BASE_HREF: Final = "/api/studies/{studyId}/pages"


class PageController:
    """``PageController`` with frame's members in snake case."""

    namespace: ClassVar[str] = "default"
    base_href: ClassVar[str] = BASE_HREF
    rel_href: ClassVar[str] = ""
    page_data_cls: ClassVar[type[PageData]] = PageData
    page_view_cls: ClassVar[type[PageView]] = PageView

    def __init__(self, study_id: str) -> None:
        self.study_id = study_id

    def page_for(self, page_input: dict[str, Any], page_id: str) -> Any:
        """``pageFor``: fetch the page's data, then render it (95-99)."""
        data = self.page_data_for(page_input, page_id)
        return self.page_view_for(data, page_id)

    def pages(self) -> dict[str, Any]:
        """``pages()``: the HAL links to each page id, in ``pageIDs`` order (107-122)."""
        links: dict[str, Any] = {"_links": {}}
        links["_links"]["self"] = {"href": self.base_href}
        links["_links"]["curies"] = [
            {"name": self.namespace, "href": self.rel_href, "templated": True}
        ]
        for page_id in self.page_data_cls().page_ids:
            links["_links"][f"{self.namespace}:{page_id}"] = {
                "href": f"{self.base_href}/{page_id}"
            }
        return links

    def page_view_for(self, data: PageData, page_id: str) -> Any:
        """``_pageViewFor``: ``new PageView(data).generateContent(pageId)`` (130-134)."""
        return self.page_view_cls(data).generate_content(page_id)

    def page_data_for(self, page_input: dict[str, Any], page_id: str) -> PageData:
        """``_pageDataFor``: ``new PageData(input)``, then ``fetchFor(pageId)`` (143-148)."""
        data = self.page_data_cls(page_input)
        data.fetch_for(page_id)
        return data
