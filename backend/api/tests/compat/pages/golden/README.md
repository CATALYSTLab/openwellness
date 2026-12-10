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

## The literal page routes (11-13)

`GET /api/pages/daily/ftmb`, `GET /api/pages/weeklyBreakdown/ftmb` and
`GET /api/pages/weeklyBreakdown` (`api/server/api/pages.js` 32-159 and
196-451). Every row they answer goes through Moment (week bounds, date
keys, formats), which `generate_goldens.js` stubs, so the route goldens are
derived by hand from the fixture in `test_pages_ftmb.py`
(`seed_fit2thrive`) and `test_pages_weekly_breakdown.py`, with the process
zone America/Chicago (CST, UTC-6, in December 2019).

### `ftmb_daily.json`

`GET /api/pages/daily/ftmb?owner=O&start=S&end=S` with `S` = Wed
2019-12-04 12:00 CST.

- Window (`pages.js` 153-159): `Moment.unix(S).startOf('isoweek')` = Mon
  2019-12-02 00:00; `Moment.unix(S).endOf('isoweek')` = Sun 2019-12-08
  23:59:59.999.
- `dateRange` (`ftmbDatum.js` 41-50): from the start while `cur < end`, one
  day at a time: 2019-12-02 to 2019-12-08, seven rows.
- Fitbit (`ftmbDatum.js` 207-216): each summary is filed under the **UTC**
  date of its `date` (`Moment(Moment.utc(Moment.unix(fr.date)))`). The
  2019-12-05 22:00 CST summary (1849 steps) is 2019-12-06 04:00 UTC, so it
  lands on 12/6, not 12/5.
- Manual activities (`physical-activity.js` 127-143): summed per UTC date of
  `date`: 500 + 300 on 2019-12-06; the Sat 18:30 CST activity (700) is
  2019-12-08 00:30 UTC, so it lands on 12/8.
- Goals (`goal.js` 87-95): filed under the **local** date of `startDate`:
  12/2 1664, 12/4 1479, 12/7 3210. Only the day a goal starts has it
  (`stepsGoalOn`, `ftmbDatum.js` 339-342).
- Surveys (`ftmbDatum.js` 246-255): filed under `Moment(surveyDate)`.
  `goalTypeOn` (`ftmbDaily.js` 54-169):
  - 12/2: met, rating 3, type 1: `'-10%'` (line 89);
  - 12/4: not met, rating 4, type 1: `'-20%'` (line 151);
  - 12/7: not met but type 4, so the met table: rating 2, type 4:
    `'Edge Case'` (line 84);
  - 12/8: met, rating 1, type 5: no case matches in the rating 1 switch,
    and with no `break` it falls through the switches of ratings 2 to 5,
    none of which has a type 5, so `undefined`, written `null`.
- Each row (`ftmbDaily.js` 37-52): `M/D/YYYY`, `stepsGoalOn` (`null` with no
  goal), `goalTypeOn` (`null` with no survey), `isSelfSelected` (a survey
  exists), Fitbit steps (`0` with none), manual steps (`0` with none),
  `calculatedSteps` and `symptomRating` (`null` with no survey).
