"""frame's base ``PageView`` (R3, 11-12).

Frame: ``api/server/models/pages/pageView.js`` (202 lines, frame ``api`` @
``59dc146``). ``generateContent`` returns ``this.content``, which the
constructor sets to ``[]`` (17-28).
"""

from __future__ import annotations

from typing import Any

from .page_data import PageData

__all__ = ["PageView"]


class PageView:
    """``PageView``: renders one page id from its PageData."""

    def __init__(self, data: PageData) -> None:
        self.data = data
        self.content: list[Any] = []

    def generate_content(self, page_id: str) -> Any:
        """``generateContent``: the base renders its empty content (26-28)."""
        return self.content
