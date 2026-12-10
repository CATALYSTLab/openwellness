"""frame's base ``PageData`` (R3, 11-12).

Frame: ``api/server/models/pages/pageData.js`` (890 lines, frame ``api`` @
``59dc146``). The base class has no page ids (``this.pageIDs = {}``, line
46) and its ``fetchFor`` fetches nothing (402-404).
"""

from __future__ import annotations

from typing import Any

__all__ = ["PageData"]


class PageData:
    """``PageData``: what a page needs, fetched for one page id."""

    def __init__(self, page_input: dict[str, Any] | None = None) -> None:
        page_input = page_input if page_input is not None else {}
        self.study_id = page_input.get("studyId")
        self.cb_admin = page_input.get("cbAdmin")
        self.admin = page_input.get("admin")
        self.page_ids: dict[str, Any] = {}

    def fetch_for(self, page_id: str) -> None:
        """``fetchFor``: the base fetches nothing (402-404)."""
