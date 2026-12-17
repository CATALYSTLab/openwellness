"""Fixtures for ``GET /api/pages/{pageId}`` (R3, 11-12).

``STUDY_SPECIFIC`` is frame's study-id key (``api/config.js:18,112-129``).
The default fixture value maps every study key frame's ``PageController
.forStudy`` reads to an id no seeded study has, so every seeded study gets
the base controller, as frame answers a study with no controller
(``api/server/models/pages/pageController.js:80``). ``WELLS_ID`` is the
id under ``wellsId``: wells is ported (11-23), so it gets
``WellsPageController``; tests that need a base-controller study under that
id patch ``registry.PORTED``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from bson import ObjectId

from tests.compat.conftest import FrameSeed

WELLS_ID = "5e18d28056983e03dfa15301"

# frame's config.js studyID keys behind PageController.forStudy, each mapped
# to an id no test study has (wellsId to WELLS_ID).
STUDY_KEYS_ENV: dict[str, str] = {
    "proveId": "5e18d28056983e03dfa15302",
    "myActivityId": "5e18d28056983e03dfa15303",
    "cpapId": "5e18d28056983e03dfa15304",
    "mPower2Id": "5e18d28056983e03dfa15305",
    "evoId": "5e18d28056983e03dfa15306",
    "uOfKId": "5e18d28056983e03dfa15307",
    "f4sId": "5e18d28056983e03dfa15308",
    "o2mId": "5e18d28056983e03dfa15309",
    "stellarId": "5e18d28056983e03dfa1530a",
    "f4TreatmentId": "5e18d28056983e03dfa1530b",
    "fttmId": "5e18d28056983e03dfa1530c",
    "smarterId": "5e18d28056983e03dfa1530d",
    "wellsId": WELLS_ID,
    # The legacy-study keys other routes read (event handlers).
    "smartId": "5e18d28056983e03dfa1530e",
    "fit2ThriveId": "5e18d28056983e03dfa1530f",
    "mPowerId": "5e18d28056983e03dfa15310",
}


def _clear_registry_cache() -> None:
    try:
        from openwellness_api.compat.coachapp.pages import registry
    except ModuleNotFoundError:
        return
    clear = getattr(registry, "clear_cache", None)
    if clear is not None:
        clear()


@pytest.fixture(autouse=True)
def study_specific(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, str]]:
    """``STUDY_SPECIFIC`` with no key matching a seeded study."""
    monkeypatch.setenv("STUDY_SPECIFIC", json.dumps(STUDY_KEYS_ENV))
    _clear_registry_cache()
    yield STUDY_KEYS_ENV
    _clear_registry_cache()


def seed_participant(db: Any, study_id: str | None, **fields: Any) -> str:
    """A ``participants`` document in ``study_id``; returns its id hex."""
    pid = ObjectId()
    doc: dict[str, Any] = {"_id": pid, "participantNumber": "P100", **fields}
    if study_id is not None:
        doc["studyId"] = ObjectId(study_id)
    db["participants"].insert_one(doc)
    return str(pid)


@pytest.fixture
def pages_study(frame_seed: FrameSeed) -> str:
    """A study whose id is under no STUDY_SPECIFIC key."""
    return frame_seed.seed_study(name="Base Study")
