# compat/coachapp

## What lives here

frame's deprecated routes that only coachapp calls, served by ow at frame's
literal paths with frame's behavior (COMPAT-02, D-21). Each route depends on
frame's session (`require_frame_session`, D-06) or carries the
unauthenticated marker for frame's `auth: false` routes.

Coachapp-half routes so far (later plans append):

- `GET /api/studies` (R2, 11-08)
- `GET /api/studies/{id}`
- `GET /api/summary` (R2, 11-08)
- `GET /api/accounts/{id}` (R2, 11-08; `GET /api/accounts/my` answers the retired 404)
- `GET /api/admin-groups/{id}` (R2, 11-08)
- `GET /api/apps/{id}` (R2, 11-08)
- `GET /api/statuses/{id}` (R2, 11-08)
- `GET /api/studyComponents` (R2, 11-08)
- `GET /api/studyComponents/{id}` (R2, 11-08)
- `GET /api/pages/{pageId}` (R3, 11-12; `pages/`). The study controllers
  ported so far are listed in `pages/registry.py` `PORTED`; every other study
  gets frame's base `PageController` (D-26).
- `GET /api/pages/daily/ftmb` and `GET /api/pages/weeklyBreakdown/ftmb`
  (R3, 11-13; `pages/routes.py` over `pages/ftmb.py`): frame's FTMBDaily and
  FTMBWeekly rows.
- `GET /api/pages/weeklyBreakdown` (R3, 11-13; `pages/weekly_breakdown.py`):
  the goal and condition per week.
- `POST /api/participants`

A route that coachapp and the participant apps both call goes in
`compat/shared`, never here and in `compat/mobile` at once.

## Study controllers (D-26)

The study page controllers ported for `GET /api/pages/{pageId}`, each in
`pages/registry.py` `PORTED` (later slot plans append):

- `evo` (11-14; `pages/studies/slot1_a.py`): `weekly`, `dailySummary`,
  `dailyNutrition`, `dailyActivity`.
- `stellar` (11-14; `pages/studies/slot1_b.py`): `weekly`, `dailySummary`,
  `dailyActivity`, `dailyNutrition`, `dailySmoking`, `info`,
  `participants`.
- `fitToThriveMind` (11-15; `pages/studies/slot2_a.py`): `weekly`,
  `dailySummary`, `dailyActivity`, `dailyBuddy`, `info`, `participants`,
  `dailyMind`, `dailyPamind`, `ecoach`, `notifications`.
- `myActivity` (11-15; `pages/studies/slot2_b.py`): `weekly`,
  `dailySummary`, `participants`.
- `optToMove` (11-16; `pages/studies/slot3_a.py`): `weekly`,
  `dailySummary`, `dailyActivity`, `dailyBuddy`, `info`, `participants`,
  `dailyMind`, `dailyPamind`, `ecoach`, `notifications`.
- `fitForSurgery` (11-16; `pages/studies/slot3_b.py`): `weekly`,
  `dailySummary`. Its PageView also maps `participants`, which frame's
  PageData never fetches, so that page answers D-12's 400 on both sides.
- `prove` (11-21, D-26 overflow; `pages/studies/prove.py`, frame
  `api/server/models/pages/prove/`): `weekly`, `dailySummary`,
  `dailyNutrition`, `dailyActivity`. Its own read is
  `PASessionSurvey.fetchByConfirmedEndAndMinutes`, a view read
  (`session_surveys_between`); frame's `paData.js` and row classes are
  unreachable from the pages and are not ported.
- `uOfK` (11-22, D-26 overflow; `pages/studies/uofk.py`, frame
  `api/server/models/pages/uOfK/`): `weekly`, `dailySummary`,
  `dailyNutrition`, `dailyActivity`, `dailySleep`, `dailyStress`, `info`.
  Every read is a base reader; the summary page's columns follow the
  participant's group, then the admin's `mbcAssessor` group.
- `fitForTreatment` (11-22, D-26 overflow;
  `pages/studies/fit_for_treatment.py`, frame
  `api/server/models/pages/fitForTreatment/`): `participants`, `weekly`,
  `dailySummary`, `info`. It builds on fitForSurgery's PageData and view;
  the condition read is slot 2's `N1QL_CONDITIONS_FOR_PARTICIPANT`, and the
  participants page lists only the route's study.
- `wells` (11-23, D-26 overflow; `pages/studies/wells.py` and
  `pages/studies/wells_view.py`, frame `api/server/models/pages/wells/`):
  `weekly`, `dailySummary`, `dailyActivity`, `dailyNutrition`,
  `dailySleep`, `info`, `participants`. Its own reads add no statement:
  the weekly and sleep goals are slot 1's `N1QL_GOALS_BY_TYPE`, and
  `fetchWeights` overrides the base reader with `all_weights` (every weight
  of the window). Of each chart-data method frame defines twice, only the
  later definition is ported.
- `smarter` (11-24, D-26 overflow; `pages/studies/smarter.py`, frame
  `api/server/models/pages/smarter/`): `weekly`, `dailySummary`,
  `dailyActivity`, `dailyNutrition`, `info`, `participants`. smarter is
  frame's copy of stellar, so it subclasses `slot1_b.py`'s classes and
  overrides only frame's changes; its reads add no statement (the weekly
  goals are slot 1's `N1QL_GOALS_BY_TYPE`).
- `optin` (11-24, D-26 overflow; `pages/studies/optin.py`, frame
  `api/server/models/pages/optin/`), on the `mPower2Id` key: `weekly`,
  `dailySummary`, `dailyNutrition`, `dailyActivity`. optin is frame's copy
  of evo, so it subclasses `slot1_a.py`'s classes; every read is a base
  reader. A study on the legacy `mPowerId` key has no controller in frame
  and gets the base.

`cpap` stays on the base controller (D-26 accept-base): it is the only
study key with a frame controller that ow does not port. Every other study
key gets frame's base `PageController`, whose pages are empty.

## Demolition trigger

- **Armed by:** coaches moving to the OpenWellness dashboard (FUT-02).
  Before that event the trigger cannot fire, whatever the logs say.
- **Fires on:** 30 days of zero hits on the coachapp-half routes listed
  above, in stored logs.
- **How to check:** run opserver's `paste/route_hits.sh` (Phase 11,
  `.planning/phases/11-endpoint-group-migration-frame-reduction/paste/`)
  over stored logs and filter its output to the routes listed above. It
  counts frame's responses (`{service="api"}`). After a flip sends a prefix
  to ow, run the same windowed, grouped count over the edge access log
  (`{service="edge"}`) for these routes. Zero hits in every window of the
  last 30 days, on both, fires the trigger.

## How to delete

Delete this directory. `tests/compat/test_compat_boundary.py` proves
`create_app()` still imports without it: `compat/__init__.py` imports each
half optionally (D-22). Then remove this half's prefixes from
`CATCH_ALL_PREFIXES` and from `EXPECTED_EXEMPTIONS` in
`tests/test_write_routes_require_auth.py` if no other half uses them, drop
`("/api/participants", "POST")` from `EXPECTED_FRAME_SESSION_GUARDED`, and
delete the tests of the removed routes.

## Pinned by

`tests/compat/test_compat_boundary.py::test_readme_triggers`
