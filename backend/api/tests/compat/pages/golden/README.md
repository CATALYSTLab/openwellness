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
| `ftmb_goal_types.json` (11-13) | `FTMBDaily#goalTypeOn` (`ftmbDaily.js:54-169`) for every combination of `goalWasMet` (true, false, 1, 0, '', absent), `symptomRating` (1-6, 0, '3', null, absent) and `goalType` (1-5, '1', null, absent), plus no survey. `<undefined>` stands for `undefined`. |
| `ftmb_getters.json` (11-13) | The Moment-free `FTMBDatum` getters and per-date accessors (`ftmbDatum.js:89-178, 292-351`) over four fixed sets of fetched objects (`datasets` in the script). |
| `ftmb_participant_list.json` (11-13) | `FTMBParticipantList#generateDisplayed` (`ftmbParticipantList.js:35-50`) for four participant groups, and the three classes' `generateHeader`. |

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

### `ftmb_weekly.json` and `ftmb_weekly_empty.json`

`GET /api/pages/weeklyBreakdown/ftmb` (`pages.js` 120-151, 196-224). The
owner's newest UserSettings has `startDate` = Mon 2019-12-02 00:00 CST.
`calculateWeekNumber` (`user-settings.js` 64-78) is
`Math.round(days / 7) + 1`, except `Math.round(days / 7)` on a Sunday whose
`days % 7` is 0, with `days = compare.diff(start, 'days')` (wall clock,
truncated).

`ftmb_weekly.json`: `start` = Wed 2019-12-04 12:00, `end` = Tue 2019-12-10
12:00.

- Window: Mon 2019-12-02 00:00 to Sun 2019-12-15 23:59:59.999.
- Start week: 0 days, a Monday: week 1. End week: 13 days (13.99
  truncated), `Math.round(1.857) = 2`, `13 % 7 = 6`: week 3.
- Rows for `week < 3` (`pages.js` 139): weeks 1 and 2, each an `FTMBWeekly`
  over `[Monday 00:00, Sunday 23:59:59.999]`.
- Week 1 (same data as `ftmb_daily.json`):
  - `daysGoalMet` (`ftmbDatum.js` 70-83): Fitbit plus manual steps against
    the goal starting that day (0 with none): 12/2 4000 >= 1664, 12/3 0 >= 0,
    12/4 0 < 1479, 12/5 0 >= 0, 12/6 2649 >= 0, 12/7 2500 < 3210, 12/8
    700 >= 0: 5.
  - `mvpa` (89-101): manual 15 + 12, Fitbit 20 + 15 + 30: 92.
  - `averageDailySteps` (144-149): (4000 + 1849 + 2500 + 800 + 700) / max(3
    Fitbit days, 2 manual days) = 3283: `'3283.00'`.
  - `averageSymptomRating` (155-170): (3 + 4 + 2 + 1) / 4: `'2.50'`.
- Week 2: one Fitbit summary (12/10, 7001 steps, 40 MVPA minutes),
  the 12/9 goal of 5000, no survey, no manual activity: 12/9 fails, the
  other six days meet 0: 6; MVPA 40; `'7001.00'`; no survey: `'0.0'`.

`ftmb_weekly_empty.json`: `start` = `end` = Wed 2020-01-08 12:00. Window
Mon 2020-01-06 to Sun 2020-01-12. Start week: 35 days, a Monday: week 6.
End week: 41 days, `Math.round(5.857) = 6`, `41 % 7 = 6`: week 7. One row,
week 6, with no data: every day meets the 0 goal (7), MVPA 0,
`averageDailySteps` the number `0` (no Fitbit or manual day, line 148),
`averageSymptomRating` `'0.0'`.

### `weekly_breakdown.json` and `weekly_breakdown_empty.json`

`GET /api/pages/weeklyBreakdown` (`pages.js` 32-111, 311-338), fixture in
`test_pages_weekly_breakdown.py`. UserSettings `startDate` = Mon 2019-12-02
00:00 CST.

`weekly_breakdown.json`: `start` = Wed 2019-12-04 12:00, `end` = Tue
2019-12-10 12:00.

- Window Mon 2019-12-02 00:00 to Sun 2019-12-15 23:59:59.999; start week 1,
  end week 3 (as for `ftmb_weekly.json`).
- `Condition.fetch(owner, 1, 3, true)` (`condition.js` 78-111): the week 1
  and week 2 values; the week 0 value is outside the range.
- `Goal.fetchForParticipant(owner, window)` (`goal.js` 31-51): goal-a (Mon
  12/2), goal-b (Wed 12/4) and goal-c (Wed 12/11), each the document read
  by id with `_sync: {rev}` and `id` (`couchbase-admin.js` 213-231,
  `goal.js` 46-50); goal-d (Mon 12/16) is after the window and not read.
- The loop (`pages.js` 71-106) runs while `curWeek <= endWeek`, so it covers
  weeks 1, 2 **and 3**, one past the requested end week's Monday:
  - week 1 (`date` Mon 12/2): the first `startDateToGoal` key inside the
    week, in `Object.keys` order (integer keys ascending): goal-a, not
    goal-b; the week 1 condition;
  - week 2 (Mon 12/9): goal-c; the week 2 condition;
  - week 3 (Mon 12/16): no goal fetched, no condition: both `null`.

`weekly_breakdown_empty.json`: no goal and no condition, `start` = `end` =
Wed 2019-12-04 12:00: start week 1, end week 2 (Sun 12/8 23:59:59 is 6
days: `Math.round(0.857) = 1`, `6 % 7 = 6`, so 2), so two weeks (Mon 12/2
and Mon 12/9), each `{goal: null, condition: null, date}`.
