# compat/shared

## What lives here

What both compat halves use (D-21):

- `frame_session.py`: frame's `simple` session strategy
  (`require_frame_session`, `frame_scope`, `check_scope`,
  `require_admin_group`, `check_admin_group`; D-01, D-03, D-05, D-06);
- `session_tool.py`: mint and revoke a frame session for ops checks;
- `routing.py`, `js_json.py`, `ids.py`, `errors.py`, `deps.py`: hapi
  routing and 404s, `JSON.stringify` output, frame's id casts, the D-12
  `compat_error` line, and `app.state.compat_deps`;
- `sync_rev.py`: drops Sync Gateway's old-revision copies from N1QL rows,
  the filter frame writes into its statements (D-11);
- routes that neither half owns alone.

Shared routes so far:

- `GET /api/api` (`welcome.py`, `auth: false`): frame's welcome body. Its
  permanent caller is an ops probe (`scripts/smoke_edge.sh`, frame's
  container health check), not a client of either half (11-07, D-21).

Retired here (D-09): groups with no compat routes at all, whose every
request answers frame's 404 from their prefix in `CATCH_ALL_PREFIXES`
(`compat/__init__.py`), with or without a frame session. So far
`/api/contact` (R1, 11-07: `POST /api/contact`, inventory row 40). Retired
routes of groups that also have ported routes answer the same 404 from
their own group's catch-all.

`shared` imports neither half.

## Demolition trigger

- **Armed by:** both halves' triggers having fired and both halves being
  deleted (`compat/coachapp/README.md`, `compat/mobile/README.md`).
- **Fires on:** zero hits on the shared routes in stored logs over the
  longer of the two halves' windows (about 90 days), checked the same way
  as the halves: opserver's `paste/route_hits.sh` (frame's
  `{service="api"}` responses) and the same windowed count over the edge
  access log (`{service="edge"}`), filtered to the shared routes.

This package goes only when both halves are gone.

## How to delete

Delete the whole `compat/` package, remove `build_compat_router()`,
`install_compat_deps()` and `install_compat_logger()` from `main.py`, the
`HapiReply` handler if nothing else raises it, the compat entries in
`tests/test_write_routes_require_auth.py`, and `tests/compat/`.

## Pinned by

`tests/compat/test_compat_boundary.py::test_readme_triggers`
