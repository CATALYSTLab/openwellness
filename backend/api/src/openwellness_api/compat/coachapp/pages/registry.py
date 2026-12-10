"""Which ``PageController`` a study gets: frame's ``forStudy`` under D-26.

Frame: ``api/server/models/pages/pageController.js`` 28-81 and
``api/config.js`` 112-129 (frame ``api`` @ ``59dc146``). ``forStudy``
compares the study id with ``Config.get('/studyID/<name>')`` for each study
controller in a fixed order, strictly (``===``), and returns the first
match's controller, else the base ``PageController``. Each ``studyID`` name
is one ``STUDY_SPECIFIC`` key (``config.js``: ``prove: studySpecific.proveId``
and so on); an absent key is ``undefined`` and matches no study.

D-26: ow ports a chosen set of study controllers (``D26_PORTED`` in
``11-ROUTE-INVENTORY.md``) in the slot plans, each adding its class to
:data:`PORTED`. A study whose key matches but whose controller is not in
``PORTED`` gets the base controller, exactly what frame answers for a study
with no controller (line 80). ``PORTED`` is empty until the slot plans land.

``STUDY_SPECIFIC`` is the same opserver ``.env`` key the event handlers read
(:mod:`openwellness_api.event_handlers.legacy_studies`), never a copy.
"""

from __future__ import annotations

import json
import os
from typing import Any, Final

from ....event_handlers.legacy_studies import ENV_KEY, parse_study_specific
from .controller import PageController

__all__ = ["PORTED", "STUDY_KEYS", "controller_for", "study_ids"]

# frame's forStudy order (pageController.js 30-79): (studyID name,
# STUDY_SPECIFIC key from config.js 117-129).
STUDY_KEYS: Final[tuple[tuple[str, str], ...]] = (
    ("prove", "proveId"),
    ("myActivity", "myActivityId"),
    ("cpap", "cpapId"),
    ("optin", "mPower2Id"),
    ("evo", "evoId"),
    ("uOfK", "uOfKId"),
    ("fitForSurgery", "f4sId"),
    ("optToMove", "o2mId"),
    ("stellar", "stellarId"),
    ("fitForTreatment", "f4TreatmentId"),
    ("fitToThriveMind", "fttmId"),
    ("smarter", "smarterId"),
    ("wells", "wellsId"),
)

# studyID name -> ported controller class. The slot plans (11-14..11-16 and
# the D-26 overflow slots) add entries; a name not here gets the base.
PORTED: dict[str, type[PageController]] = {}


def study_ids() -> dict[str, str]:
    """``studyID`` name -> study id, for each key holding a string.

    ``parse_study_specific`` fails closed on an absent or malformed key, as
    the event handlers do. A key holding something other than a string can
    never ``===`` a study id string, so it is left out.
    """
    raw = os.environ.get(ENV_KEY)
    parse_study_specific(raw)
    document: dict[str, Any] = json.loads(raw or "")
    ids: dict[str, str] = {}
    for name, key in STUDY_KEYS:
        value = document.get(key)
        if isinstance(value, str):
            ids[name] = value
    return ids


def controller_for(study_id: str) -> PageController:
    """``PageController.forStudy(studyId)`` with D-26's base fallback."""
    ids = study_ids()
    for name, _key in STUDY_KEYS:
        if ids.get(name) == study_id:
            ported = PORTED.get(name)
            return ported(study_id) if ported is not None else PageController(study_id)
    return PageController(study_id)
