"""frame's page ``Link`` (R3, 11-12).

Frame: ``api/server/models/pages/link.js`` (24 lines, frame ``api`` @
``59dc146``). A Link is the action a component offers: ``rel``, HTTP
``action``, ``href`` and content ``types``; ``generateDisplayed()`` returns
the Link itself, which ``JSON.stringify`` writes as its four fields.
"""

from __future__ import annotations

from typing import Any, Self

__all__ = ["Link"]


class Link:
    """``new Link(rel='', action='GET', href='/', types=[])``."""

    def __init__(
        self, rel: str = "", action: str = "GET", href: str = "/", types: list[Any] | None = None
    ) -> None:
        self.rel = rel
        self.action = action
        self.href = href
        self.types: list[Any] = [] if types is None else types

    def generate_displayed(self) -> Self:
        """``generateDisplayed()``: the Link itself (21-23)."""
        return self

    def to_json(self) -> dict[str, Any]:
        """The object ``JSON.stringify`` writes: own fields in order."""
        return dict(vars(self))
