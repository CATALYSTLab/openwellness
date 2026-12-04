"""Compat routes only the participant apps call (D-20, D-21).

Demolished as one directory when the mobile half's trigger fires (D-22):
replacement apps shipped, then about 90 days of zero hits. Empty until a
mobile-facing group is ported.
"""

from __future__ import annotations

from fastapi import APIRouter

__all__ = ["build_router"]


def build_router() -> APIRouter:
    return APIRouter()
