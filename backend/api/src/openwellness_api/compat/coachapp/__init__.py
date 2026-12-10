"""Compat routes only coachapp calls (D-21).

Demolished as one directory when the coachapp half's trigger fires (D-22):
coaches on the OpenWellness dashboard, then 30 days of zero hits.
"""

from __future__ import annotations

from fastapi import APIRouter

from ..shared.routing import add_hapi_route
from . import (
    accounts,
    admin_groups,
    apps,
    pages,
    participants,
    statuses,
    studies,
    study_components,
    summary,
)

__all__ = ["build_router"]


def build_router() -> APIRouter:
    router = APIRouter()
    # Literal paths before {param} paths within a group (hapi precedence).
    add_hapi_route(router, studies.LIST_PATH, studies.list_studies, ["GET"], name="compatListStudies")
    add_hapi_route(router, studies.PATH, studies.get_study, ["GET"], name="compatGetStudy")
    add_hapi_route(router, summary.PATH, summary.get_summary, ["GET"], name="compatGetSummary")
    # R2 sweep groups (11-08 Task 4). Retired GET /api/accounts/my must come
    # before GET /api/accounts/{id}, which would otherwise take it.
    add_hapi_route(
        router,
        accounts.MY_PATH,
        accounts.retired_account_my,
        ["GET"],
        unauthenticated=True,
        name="compatRetiredAccountMy",
    )
    add_hapi_route(router, accounts.PATH, accounts.get_account, ["GET"], name="compatGetAccount")
    add_hapi_route(
        router, admin_groups.PATH, admin_groups.get_admin_group, ["GET"], name="compatGetAdminGroup"
    )
    add_hapi_route(router, apps.PATH, apps.get_app, ["GET"], name="compatGetApp")
    add_hapi_route(router, statuses.PATH, statuses.get_status, ["GET"], name="compatGetStatus")
    add_hapi_route(
        router,
        study_components.LIST_PATH,
        study_components.list_study_components,
        ["GET"],
        name="compatListStudyComponents",
    )
    add_hapi_route(
        router,
        study_components.PATH,
        study_components.get_study_component,
        ["GET"],
        name="compatGetStudyComponent",
    )
    # R3 /api/pages (11-12): its literal page routes (11-13) register
    # inside pages.build_router(), before GET /api/pages/{pageId}.
    router.include_router(pages.build_router())
    # POST /api/participants (D-06): frame-session guarded at its router level.
    router.include_router(participants.build_frame_participants_router())
    return router
