# `/api/pages` goldens

Golden response bodies for the `/api/pages` port (opserver Phase 11, plan
11-12). Frame source: `api/server/models/pages/` at the pinned `api` commit
`59dc146`.

## How they were produced

No frame image was available on the authoring host (no Docker daemon), and
frame's `node_modules` are not installed. So the goldens come from frame's
own pages classes, run in the host's Node (v26.13.1) by
`generate_goldens.js`. That script replaces every module a pages file
requires from outside `server/models/pages/` (mongoose, moment, config, the
Couchbase models) with an inert stub, so only frame's pages code runs. The
stubs are never called on the paths generated here: see the script's header.

From the opserver checkout, with `api` at `59dc146`:

```sh
node openwellness/backend/api/tests/compat/pages/golden/generate_goldens.js \
  api openwellness/backend/api/tests/compat/pages/golden
```

Rerunning it rewrites every file below; `git diff` must show no change.

| File | What frame code produced it |
|---|---|
| `base_<pageId>.json` (14 files) | `PageController.forStudy(id).pageFor(input, pageId)` for a study no `studyID` key matches, so `forStudy` returns the base controller (`pageController.js:80`). The base PageData fetches nothing (`pageData.js:402-404`) and the base PageView returns its empty `content` (`pageView.js:17-28`), so each is `[]`. The page ids are the 14 coachapp requested in production over 18 weeks (`11-LIVE-EVIDENCE.md` E3). |
| `pages_links_base.json` | `PageController.forStudy(id).pages()` (`pageController.js:107-122`): `self`, `curies`, and no page entries, since the base `pageIDs` is `{}`. |
| `components.json` | `generateDisplayed()` of each component class in `components/*.js` and of `link.js`, with the inputs written in the script; plus each class's `types`. |
| `page_view_fitbit_info.json` | `new PageView(data).generateFitbitInfo()` (`pageView.js:65-126`) for seven data objects: no credentials, valid Google, Google never received, stale Google, read-error placeholder, legacy with a device, legacy missing scopes. |
| `page_view_device_details.json` | `new PageView({}).generateDeviceDetails()` (`pageView.js:172-198`). |

## Derived by hand

These call Moment, which is stubbed, so their expected values are written
in `test_pages_base.py` from the JS, each test citing its lines:

- `generateParticipantInfo` (`pageView.js:128-170`): `Moment.unix(s).utc().format('L')`.
- `generateDailyActivityDetailsTable` (`pageView.js:34-63`) and
  `PageData.dateRange` (`pageData.js:454-461`).
- The PageData getters and helpers (`pageData.js:49-500`): `fitbitStatus`,
  `googleDataReceived`, `combinedActivity`, `combinedSleep`, `datesByDay`,
  the step, MVPA and goal getters, `latestGoal`, `week`, `roundIfDecimal`,
  `militaryToStandardTime`, `formatDate`, `formatTime`.

## For the slot plans (11-14 onward)

A study controller's goldens follow the same method: extend
`generate_goldens.js` with the study's PageData/PageView and a fixed data
object where the code path needs no stubbed module, else derive by hand and
cite the lines here.
