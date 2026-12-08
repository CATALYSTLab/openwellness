# compat/mobile

## What lives here

frame's deprecated routes that only the participant apps call, served by ow
at frame's literal paths with frame's behavior (COMPAT-02, D-20, D-21).
Each route depends on frame's session (`require_frame_session`, D-06) or
carries the unauthenticated marker for frame's `auth: false` routes.

Mobile-half routes so far (later plans append here):

- `GET /api/platformInformations` (`platform_informations.py`, `auth:
  false`): the `platformInformations` collection in natural order, as
  frame's `PlatformInformation.find()` (11-07, inventory row 140).
- `GET /api/fitbit/webhook`, `GET /api/fitbit/webhook-receiver`,
  `POST /api/fitbit/webhook-receiver` (`fitbit_gone.py`, `auth: false`):
  410 Gone, `Legacy Fitbit is retired.`, reading nothing (11-07, D-10,
  inventory rows 91-93).

A route that the participant apps and coachapp both call goes in
`compat/shared`, never here and in `compat/coachapp` at once.

## Demolition trigger

- **Armed by:** replacement participant apps shipping (FUT-04). Before that
  event the trigger cannot fire, whatever the logs say.
- **Fires on:** about 90 days of zero hits on the mobile-half routes, in
  stored logs. The window is longer than coachapp's because installed apps
  update slowly.
- **How to check:** run opserver's `paste/route_hits.sh` (Phase 11,
  `.planning/phases/11-endpoint-group-migration-frame-reduction/paste/`)
  over stored logs and filter its output to this half's routes. It counts
  frame's responses (`{service="api"}`). After a flip sends a prefix to ow,
  run the same windowed, grouped count over the edge access log
  (`{service="edge"}`) for these routes. Zero hits in every window of the
  last 90 days, on both, fires the trigger.

## How to delete

Delete this directory. `tests/compat/test_compat_boundary.py` proves
`create_app()` still imports without it: `compat/__init__.py` imports each
half optionally (D-22). Then remove this half's prefixes from
`CATCH_ALL_PREFIXES` and from `EXPECTED_EXEMPTIONS` in
`tests/test_write_routes_require_auth.py` if no other half uses them, and
delete the tests of the removed routes.

## Pinned by

`tests/compat/test_compat_boundary.py::test_readme_triggers`
