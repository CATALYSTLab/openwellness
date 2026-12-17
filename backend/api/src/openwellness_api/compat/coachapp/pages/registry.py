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
with no controller (line 80). The slot plans fill ``PORTED``.

``STUDY_SPECIFIC`` is the same opserver ``.env`` key the event handlers read
(:mod:`openwellness_api.event_handlers.legacy_studies`), never a copy. Frame
parses it once at boot (``config.js:18``); here it is parsed on first use and
cached for the process (:func:`clear_cache` resets it, for tests). Frame
cannot boot without a usable key; ``ow_api`` does, so a missing or malformed
key sends every study to the base controller and logs one warning on the
compat logger naming the key, never its value.
"""

from __future__ import annotations

import functools
import json
import os
from typing import Any, Final

from ....event_handlers.legacy_studies import ENV_KEY, LegacyStudyConfigError, parse_study_specific
from ...shared.errors import compat_logger
from .controller import PageController
from .studies.fit_for_treatment import FitForTreatmentPageController
from .studies.optin import OptinPageController
from .studies.prove import ProvePageController
from .studies.slot1_a import EVO_KEY, EvoPageController
from .studies.slot1_b import STELLAR_KEY, StellarPageController
from .studies.slot2_a import FITTOTHRIVEMIND_KEY, FitToThriveMindPageController
from .studies.slot2_b import MY_ACTIVITY_KEY, MyActivityPageController
from .studies.slot3_a import OPT_TO_MOVE_KEY, OptToMovePageController
from .studies.slot3_b import FIT_FOR_SURGERY_KEY, FitForSurgeryPageController
from .studies.smarter import SmarterPageController
from .studies.uofk import UOfKPageController
from .studies.wells import WellsPageController

__all__ = ["PORTED", "STUDY_KEYS", "clear_cache", "controller_for", "study_ids"]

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
# the D-26 overflow slots 11-21..11-24) add entries; a name not here gets
# the base.
PORTED: dict[str, type[PageController]] = {}
# D-26 slot 1 (11-14): studies/slot1_a.py and studies/slot1_b.py.
PORTED[EVO_KEY] = EvoPageController
PORTED[STELLAR_KEY] = StellarPageController
# D-26 slot 2 (11-15): studies/slot2_a.py and studies/slot2_b.py.
PORTED[FITTOTHRIVEMIND_KEY] = FitToThriveMindPageController
PORTED[MY_ACTIVITY_KEY] = MyActivityPageController
# D-26 slot 3 (11-16): studies/slot3_a.py and studies/slot3_b.py.
PORTED[OPT_TO_MOVE_KEY] = OptToMovePageController
PORTED[FIT_FOR_SURGERY_KEY] = FitForSurgeryPageController
# D-26 overflow (11-21): studies/prove.py (its PROVE_KEY is "prove").
PORTED["prove"] = ProvePageController
# D-26 overflow (11-22): studies/uofk.py (its UOFK_KEY is "uOfK").
PORTED["uOfK"] = UOfKPageController
# D-26 overflow (11-22): studies/fit_for_treatment.py.
PORTED["fitForTreatment"] = FitForTreatmentPageController
# D-26 overflow (11-23): studies/wells.py and studies/wells_view.py (its WELLS_KEY is "wells").
PORTED["wells"] = WellsPageController
# D-26 overflow (11-24): studies/smarter.py (its SMARTER_KEY is "smarter").
PORTED["smarter"] = SmarterPageController
# D-26 overflow (11-24): studies/optin.py (its OPTIN_KEY is "optin", keyed by mPower2Id).
PORTED["optin"] = OptinPageController


@functools.cache
def _parsed_study_ids() -> dict[str, str]:
    """``STUDY_SPECIFIC`` parsed once per process (see :func:`study_ids`)."""
    raw = os.environ.get(ENV_KEY)
    try:
        parse_study_specific(raw)
    except LegacyStudyConfigError as exc:
        # The message names the key, never its value (legacy_studies).
        compat_logger.warning(
            "pages_registry %s: every study gets the base PageController", exc
        )
        return {}
    document: dict[str, Any] = json.loads(raw or "")
    ids: dict[str, str] = {}
    for name, key in STUDY_KEYS:
        value = document.get(key)
        if isinstance(value, str):
            ids[name] = value
    return ids


def study_ids() -> dict[str, str]:
    """``studyID`` name -> study id, for each key holding a string.

    ``parse_study_specific`` validates the key as the event handlers do; an
    unusable key yields no ids (every study gets the base). A key holding
    something other than a string can never ``===`` a study id string, so it
    is left out.
    """
    return dict(_parsed_study_ids())


def clear_cache() -> None:
    """Forget the parsed ``STUDY_SPECIFIC`` (tests change the environment)."""
    _parsed_study_ids.cache_clear()


def controller_for(study_id: str) -> PageController:
    """``PageController.forStudy(studyId)`` with D-26's base fallback."""
    ids = study_ids()
    for name, _key in STUDY_KEYS:
        if ids.get(name) == study_id:
            ported = PORTED.get(name)
            return ported(study_id) if ported is not None else PageController(study_id)
    return PageController(study_id)
