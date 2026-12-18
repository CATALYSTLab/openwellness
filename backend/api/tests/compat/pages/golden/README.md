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
| `pages_links_evo.json`, `pages_links_stellar.json` (11-14) | `new <Study>PageController(id).pages()` (`pageController.js:107-122`) over each study's `pageIDs`. |
| `evo_getters.json` (11-14) | The Moment-free `EVPageData` getters (`evPageData.js:29-159`) over five fixed sets of fetched objects (`evCases` in the script). |
| `stellar_getters.json` (11-14) | The Moment-free `stellarPageData` getters and helpers (`stellarPageData.js:58-276`: the totals, `weight`, `weightDelta`, `condition`, `percentGoalComplete`, `fitbitStatus`, `fetchGoalFor`, `smokingIntention`) over four fixed sets (`stellarCases`). |
| `pages_links_fitToThriveMind.json`, `pages_links_myActivity.json` (11-15) | `new <Study>PageController(id).pages()` (`pageController.js:107-122`) over each study's `pageIDs`. |
| `fitToThriveMind_getters.json` (11-15) | The Moment-free `fitToThriveMindPageData` getters and helpers (`fitToThriveMindPageData.js:65-330`: `latestCondition`, `fetchfitbitHRmins`, `weight`, `weightDelta`, `condition`, `shortCondition`, `wave`, `buddygroup`, `ecoachgroup`, the last-week totals, `lastMessageForConvo`, `convoHasUnread`, `daysLogged`, `fetchGoalFor`, `percentGoalComplete`) over four fixed sets (`fttmCases`: empty, full, a condition with no `spring`, a `spring` of `null`). A thrown error is recorded as its class name. |
| `myActivity_getters.json` (11-15) | The Moment-free `maPageData` getters (`maPageData.js`: `isInactive`, `location`, `percentGoalComplete`, `randomization`, `randomizationWeek`, `wave`) over four fixed sets (`maCases`: empty, full, responder, string values). |
| `pages_links_optToMove.json`, `pages_links_fitForSurgery.json` (11-16) | `new <Study>PageController(id).pages()` (`pageController.js:107-122`) over each study's `pageIDs`. |
| `optToMove_getters.json` (11-16) | The Moment-free `optToMovePageData` getters and helpers (`optToMovePageData.js:63-310`: `latestCondition`, `condition`, `shortCondition`, `wave`, `buddygroup`, `ecoachgroup`, `fetchfitbitHRmins`, `weight`, `weightDelta`, `lastWeeksfitbitSteps`, `lastWeeksfitbitHRmins`, `percentGoalComplete`, `lastMessageTs`, `calculateWeekNumber`) over four fixed sets (`o2mCases`: empty, full, no PA Mind, no `spring`). A thrown error is recorded as its class name. |
| `fitForSurgery_getters.json` (11-16) | The Moment-free `fitForSurgeryPageData` getters (`fitForSurgeryPageData.js:36-361`: the `maPageData` ones, `isSelfSelected`, `stepsBasedOn`, `stepsGoalOn`, `symptomRatingOn`, `goalTypeOn`, `numSurveys`, `averageSymptomRating`, `averageDailySteps`, `combinedSteps`) over four fixed sets with no activity (`f4sCases`: empty, full, seven days, odd values) and a `null` survey. `daysGoalMet` and `dateRangeArr` always call Moment and are tested by hand in `test_pages_slot3.py`. |
| `pages_links_prove.json` (11-21) | `new PAPageController(id).pages()` (`pageController.js:107-122`) over `paPageData`'s `pageIDs` (section 8). |
| `prove_getters.json` (11-21) | The Moment-free `paPageData` getters (`paPageData.js:28-280`: `calories`, `fat`, `protein`, `condition`, `group`, `goalHighIntensity`, `goalLowIntensity`, `highIntensityMinutes`, `lowIntensityMinutes`, `numSessions`, `shouldCall`, `totalConfirmedMinutes`, `totalConfirmedSteps`, `totalMinutes`, `totalSteps`, `wave`, `weight`, `weightType`, `weightDelta`, and the base `goalMinutes` and `fetchGoalFor`) over five fixed sets (`paCases`: empty, full, string values, unknown values, surveys never fetched). A survey is a plain object holding `highIntensityMins`; the `PASessionSurvey` getters are tested by hand in `test_pages_prove.py`. A thrown error is recorded as its class name. |
| `pages_links_uOfK.json` (11-22) | `new UKPageController(id).pages()` (`pageController.js:107-122`) over `ukPageData`'s `pageIDs` (section 9). |
| `uOfK_getters.json` (11-22) | The Moment-free `ukPageData` getters and helpers (`ukPageData.js:36-399`: `totalcalories`, `totalfat`, `totalsatfat`, `weight`, `weightDelta`, `condition`, `group`, `daysLogged`, `lowfruit`, `highfruit`, `avgfruit`, `avgFoodLogged`, `totalInactiveMinutes`, `inactiveHigh`, `inactiveLow`, `lowsleep`, `highsleep`, `avgsleep`, `totalsleep`, `totalManage`, `inactivePercentGoals`, `inacvtiveAverage`, `totalfvCredit`, `avgStress`, `minStress`, `maxStress`, and `fetchGoalFor`, `minsToString`, `convertToDuration`) over four fixed sets (`ukCases`: empty, full, string and null values, unknown values). A thrown error is recorded as its class name. |
| `pages_links_fitForTreatment.json` (11-22) | `new fitForTreatmentPageController(id).pages()` (`pageController.js:107-122`) over its `pageIDs` (section 10). |
| `fitForTreatment_getters.json` (11-22) | The Moment-free `fitForTreatmentPageData` getters (`isInactive`, `location`, `wave`, `percentGoalComplete`, `latestCondition`, `condition(type)`, `twentyoneDayAvgSteps`, `twentyoneDayProportion`, `fitbitStepsOnDay`, the survey and step getters, `numSurveys`, `averageSymptomRating`, `averageDailySteps`, `combinedSteps`, and `calculatedweek` with no settings) over five fixed sets (`fftCases`: empty, full, odd values, a row with no `spring`, falsy condition fields), conditions as raw rows newest first. `todaysSteps`, `daysGoalMet` and the other `calculatedweek` branch call Moment and are tested by hand in `test_pages_fit_for_treatment.py`. A thrown error is recorded as its class name. |
| `pages_links_wells.json` (11-23) | `new WellsPageController(id).pages()` (`pageController.js:107-122`) over `wellsPageData`'s `pageIDs` (section 11). |
| `wells_getters.json` (11-23) | The `wellsPageData` getters and helpers (`wellsPageData.js:61-842`: `appGroup`, `calories`, `fat`, `totalcalories`, `totalfat`, `weight`, `goalWeight`, `calculateWeekNumber`, `fetchGoalFor`, `surveyMetric`, the four-way `successStat`, `efficiencyStat`, `timeinbedStat`, `timeasleepStat` and `wasoStat`, `numSessions`, `inbedtimeforday`, `successforday`, `asleepforday`, `convertToHoursandMins`, and `weightDate` and `surveyDate` with no records) over seven fixed sets (`wellsCases`: empty, full, naps only, odd values, a condition with no `appGroup`, a `null` condition, a screening condition). `avgTime`, `minTime`, `maxTime` and the dated getters call Moment on records and are covered by the page goldens. A thrown error is recorded as its class name. |
| `pages_links_smarter.json` (11-24) | `new smarterPageController(id).pages()` (`pageController.js:107-122`) over `smarterPageData`'s `pageIDs` (section 12). |
| `smarter_getters.json` (11-24) | The `smarterPageData` getters and helpers (`smarterPageData.js:59-257`: `totalcalories`, `totalfat`, `totalProtein`, `totalsatfat` (defined twice, 98-109 and 111-122, the same body; the later wins), `weight`, `weightDelta`, `appGroup()`, `calculateWeekNumber` with no settings, `percentGoalComplete`, `fitbitStatus`, `fetchGoalFor('calories')` and `daysLogged`) over six fixed sets (`smarterCases`, section 12: empty, full, the other app groups, a string `appGroup`, a condition with no `appGroup`, a `null` condition). A thrown error is recorded as its class name. |
| `pages_links_optin.json` (11-24) | `new OPPageController(id).pages()` (`pageController.js:107-122`) over `OPPageData`'s `pageIDs` (section 13). |
| `optin_getters.json` (11-24) | The `OPPageData` getters (`opPageData.js:30-183`: `calories`, `fat`, `week`, `condition`, `group`, `weight`, `weightType`, `coaching`, `mealReplacements`, `notificationGroup`, `weightDelta`) over six fixed sets (`opCases`, section 13: empty, a run-in condition, an app condition after a failed run-in, `appGroup` 2 (no label in optin), a string `appGroup`, a `null` condition), and `unsetConditions`: the five getters that call `this.conditions.slice(-1).pop()` before any condition is fetched, each a `TypeError`. `<undefined>` stands for `undefined`; a thrown error is recorded as its class name. |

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

## D-26 slot 1: evo and stellar (11-14)

`GET /api/pages/{pageId}` for a participant of each study. Every page row
goes through Moment, which `generate_goldens.js` stubs, so the page goldens
are derived by hand from the fixtures in `test_pages_slot1.py`
(`seed_evo`, `seed_stellar`, `seed_stellar_empty`), process zone
America/Chicago (CST, UTC-6, in December 2019). UserSettings `startDate` is
Mon 2019-11-25 00:00 CST, so (`user-settings.js` 64-78) the window Mon
2019-12-02 to Sun 2019-12-08 covers condition weeks 2 to 3 and Mon 12-02 to
Sun 12-15 weeks 2 to 4. `week` (`pageData.js` 386-394) is the first fetched
condition's week; the latest condition (319-324) is the last. Daily pages
use `startDate=2019-12-02&endDate=2019-12-08`, the weekly pages
`2019-12-02` to `2019-12-15`.

### evo (`api/server/models/pages/evo/`)

- `evo_weekly.json`: one row per iso week (`_fetchWeekly`,
  `evPageData.js` 328-363). Week 2 row: conditions w2 and w3; calories
  `parseInt(500.4 + 250)` = 750, fat `parseInt(20 + 10.6)` = 30 (33-39,
  78-84); `weightDelta` the first condition's (-1.5, 153-159); PA minutes
  the MET >= 3 activities (Walking 30; Yoga MET 2 is not counted,
  `pageData.js` 212-216); coaching, MR and messages the latest condition's
  (w3: 1, 1, 2). Week 3 row: w3 and w4, Pasta 1000/40, -2.25, Running 45,
  w4's 0, 1, 0. The participant table (`evPageView.js` 298-311) has the
  Start Intervention button because the parent's latest condition (w4) has
  `appGroup` 0 (`Run In 0`).
- `evo_dailySummary.json`: latest condition w3 (`App 1`, group 1), so the
  goals table shows (56-81): start weight 200, the goal's weight 190,
  calories 1500, fat 50, `parseInt('150')`, then w3's 1, 1, 2. Per day
  (246-291): the day's last weight (else 0), calories, fat + ` g`, manual
  MVPA. The run-in test (12-09 to 12-15, latest condition w4) has no goals
  table.
- `evo_dailyNutrition.json`: the details row (106-127) subtracts from
  `latestWeight`, the weight **object**, so both differences are
  `NaN lbs`. Meals (132-169) `dddd L` and `hh:mm A`. The three charts
  (184-206) have a point per day labelled `ddd` of the row's start, the
  goal line from `fetchGoalFor`, and the average `parseInt(sum / 7)`:
  (500 + 250) / 7 = 107 cals, (20 + 10) / 7 = 4 grams; the weight chart has
  no average, its subtitle is `Current Weight - 197` (the last weight).
- `evo_dailyNutrition_tz.json` (participant `tz` America/New_York,
  `evPageData.js` 247-288): the foods run from the zone's start of the
  first day to its end of the last (Mon 12-09 23:59:59.999 EST), so the
  Bagel at Mon 12-09 07:00 EST is listed; meal times print in the zone
  (one hour later); the chart rows start at EST midnight, which is 23:00
  CST the day before, so the `ddd` labels read Sun to Sat.
- `evo_dailyActivity.json`: every manual activity (346-381), `llll`, any
  MET.
- `evo_dailyNutrition_empty.json`, `evo_dailyActivity_empty.json`: settings
  only. `week` is `no condition`; start weight -1 (`pageData.js` 375-380);
  goal values 0; `No Food`, `No Activity Data`; the charts are seven 0
  points.

### stellar (`api/server/models/pages/stellar/`)

Fixture (`seed_stellar`): participant S100, start weight 210, coach Grace
Hopper, an active Google Health record synced at 2026-12-04 05:00 CST (an
hour before the fixed clock, every scope granted), so
`fitbitStatus` (`stellarPageData.js` 198-221) is the base Google status
`Data received Dec 4th 5:00 AM (Google Health)` (`pageData.js` 57-103).

- Participant table (`stellarPageView.js` 191-208): coach `last, first`,
  then `condition('PA'|'OB'|'SM')` (`stellarPageData.js` 157-172) of the
  latest condition: w3 (`High`, 0, `Reducing`) for the daily pages, w4
  (`Moderate`, 1, and `-` because w4 has no `smoking` key) for the weekly
  page; `Timezone` is `participant.tz` or `None`.
- `stellar_weekly.json` (315-341, 215-282): rows while `cur < end`:
  - week 2 (`calculateWeekNumber`, 181-188: whole weeks since the
    intervention start, + 1): weights 205.5 and 204, so `weightDelta`
    (149-151) `(204 - 210).toFixed(4)` = `-6.0000`; MVPA Fitbit 15 + 20 and
    manual 30 = 65; the kind 0 goal of Mon 12-02 (`fetchWeeklyGoals`,
    545-551, UTC day bounds) gives 150; `(65 / 150 * 100).toFixed(0)` =
    `43 %`; steps 4000 + 6500;
  - week 3: no weight, so `latestWeight` is -1 and `weightDelta` is
    `NaN`; Running 45; the Tue 12-10 goal 120; `37.5` rounds to `38 %`;
    no Fitbit steps;
  - averages (114-131): four cigarettes (kind 0, 12-02 to 12-15; the kind 1
    survey is not read) over `Math.round((1576475999 - 1574661600) /
    86400000 * 1000) - 1` = 20 days: `0.20`; 110 MVPA minutes over
    `calculateWeekNumber(start, end) - 1` = 3 weeks: `36.67`.
- `stellar_dailySummary.json` (381-421, 286-316): a row per day; a day
  with no weight shows `latestWeight.weight` of -1, `undefined` (`null`);
  calories, sat fat, fat and protein are `parseInt` of sums that skip a
  falsy sat fat or protein (82-108): Tue 300 / 2 / 10 / 12, Thu 250 / 0 /
  10 / 8; MVPA Tue 15 (Fitbit), Wed 30 (Walking), Thu 20 (Fitbit), Sat 0
  (Yoga, MET 2).
- `stellar_dailyActivity.json` (428-451, 320-384): Fitbit 35, manual 30,
  65, goal 150, `43 %`. The sessions are `combinedActivity`
  (`pageData.js` 109-131) ordered by `sortDate` (a Fitbit date at UTC
  midnight, an activity's `date * 1000`); its spread copies drop the
  FitbitRecord class getter `mvpaMinutes`, so a Fitbit row's MVPA is
  `null`; a manual row prints `Moment.unix(date)` as `YYYY-MM-DD` and Yoga
  has no steps (`null`).
- `stellar_dailyNutrition.json` (465-486, 391-528): `_fetchDailyNutrition`
  never calls `fetchFitbit`, so the status cell is `No Fitbit credentials`.
  Goal 1800 cals, 60 g, 90 g; meals `dddd L` and `hh:mm a` with `parseInt`
  values (Oatmeal 300.7 is `300 cal`, 12.5 is `12 g`); weights: latest 204,
  `204 - 210` and `204 - 195` with ` lbs`; the two weight logs `dddd L
  hh:mm a`.
- `stellar_dailySmoking.json` (497-507, 532-639): the kind 1 goals in
  `createdAt` order: intention 0 `Preparing - -`, 1 `Reducing` with `max`
  10, 2 `Quitting "0"` with the quit date; `streakMax` as stored (1, 2, 0).
  Cigarettes: the three kind 0 surveys dated 12-03 to 12-07 (`surveyDate`
  local dates, `fetchCigarettes` 520-526). An unknown intention returns
  `'-'` for the whole table (630-631; tested, no golden).
- `stellar_dailyNutrition_tz.json`, `stellar_dailySmoking_tz.json`
  (participant `tz` Asia/Tokyo, CST + 15 h): the reads keep the CST window;
  only the printed times move: Tue 12:30 CST is Wed 03:30, Tue 09:00 is
  Wed 00:00, Sat 11:45 is Sun 02:45.
- `stellar_info.json` (343-352, 90-135): the base `generateParticipantInfo`
  (`pageView.js` 128-170: the user's location and `timeCreated`, the coach
  `first last`, the settings start `Moment.unix(s).utc()` as `L`
  = 11/25/2019, `googleId` and `deviceId` the schema's `null`), stellar's
  conditions table (w3), and the base `generateFitbitInfo` for a valid
  Google record (`googleHealthLinked` true).
- `stellar_participants.json` (282-308, 144-184): the fixed clock is Fri
  2026-12-04 06:00 CST, so every row is Mon 2026-11-30 to Sun 2026-12-06.
  S100: 2562 days since 2019-11-25 is 366 whole weeks, week 367; Fitbit 20
  plus a MET 5 activity of 25 = 45; 5000 steps. S101: no coach (`Unknown`),
  settings start Mon 2026-11-16, week 3; no Google record (`No Fitbit
  credentials`). The two Paging components read `this._data.pages` and
  `items`, which stellar never sets (its paging is `participantsPage`), so
  each has no content.
- `stellar_dailyActivity_empty.json`, `stellar_dailyNutrition_empty.json`,
  `stellar_dailySmoking_empty.json` (`seed_stellar_empty`: settings only):
  `No Condition` (latest condition `null`), `No Fitbit credentials`, goal
  minutes -1 so `% Goal Met` is `-`; start weight -1, `No weights this
  week`; `No Goals Created`, `No Cigarettes Logged`.

## D-26 slot 2: fitToThriveMind and myActivity (11-15)

`GET /api/pages/{pageId}` for a participant of each study. Every page
goes through Moment, so the tracer golden (`fitToThriveMind_weekly.json`)
was derived by hand before the port ran. The other page goldens were
rendered through the port and then checked by hand, cell by cell, against
each study's PageView and PageData and the fixtures in
`test_pages_slot2.py`. The lines are cited below. Zone and
window are the same as slot 1: America/Chicago; settings start Mon
2019-11-25; daily pages `2019-12-02` to `2019-12-08`, weekly `2019-12-02`
to `2019-12-15`.

### fitToThriveMind (`api/server/models/pages/fitToThriveMind/`)

Fixture (`seed_fttm`): T100, coach Ada Lovelace, location Evanston, a
Google record synced an hour before the fixed clock (so `Data received Dec
4th 5:00 AM (Google Health)`). Two conditions: `Condition.fetchForParticipant`
orders `createdAt DESC` and `latestCondition` (65-70) takes the **last**
row's `spring`, so the earliest one (Tue 11-26: buddy `pg-buddy`, eCoach
`pg-ecoach`, mind true, paMind false, wave 2) is read, not Mon 12-02's.
`condition(...)` prints `True`/`False` (`No Condition` without one). Heart
records (fatBurn, cardio, peak, zone) 12-03 (20, 10, 5, 40), 12-05 (15, 0,
0, 15), 12-10 (30, 12, 3, 48); Fitbit steps 12-03 4000, 12-05 6500, 12-11
3000; goals Mon 12-02 `"150"` and Tue 12-10 `"120"`.

- `fitToThriveMind_weekly.json` (`_fetchWeekly`, `_generateWeekly`): the
  participant table's `Last Message` is `lastMessageTs` (258-263), the
  newest Post in the eCoach channel by `createdAt` (Thu 12-05 16:40, `ddd
  MMM Do LT`). Week 2: moderate 20 + 15 = 35, vigorous 10 + 5 + 0 = 15,
  zone 40 + 15 = 55, goal 150, `toFixed(0)` of 55 / 150 = `37 %`, steps
  10500. Week 3: 30, 15, 48, goal 120, `40 %`, 3000. Each row links
  `dailySummary` for its week.
- `fitToThriveMind_dailySummary.json`: the daily pages do not fetch
  `latestPost`, so `Last Message` is `-`. `Week 2 - Day by Day Summary`,
  one row per day (`M/D/YYYY`), 0 where no record.
- `fitToThriveMind_dailyActivity.json` (499-540): 35, 15, the goal's 150,
  55; sessions are the heart records (`fitbitDate`, zone minutes,
  `Fitbit`). `_empty` (`seed_fttm_empty`, T101): `Unknown` coach, `No
  Condition`, `No Fitbit credentials`, `[0, 0, -1, 0]`, `No Fitbit Activity
  Data`.
- `fitToThriveMind_dailyBuddy.json` (547-602): the buddy is the last other
  id of ParticipantGroup `pg-buddy` (T200, `seed_fttm_buddy`): moderate 25,
  vigorous 8 + 2 = 10, `MVPA Goal` the literal `-`, zone 35; the sessions
  table has its Fitbit day 12-04: 7000 steps, MVPA 10 + 5 = 15, active 30 +
  10 + 5 = 45, type `FitbitRecord`. `_empty`: no buddy, so the title-only
  table, and the sessions method returns `undefined`, which `concat` keeps:
  the last element is `null`.
- `fitToThriveMind_info.json` (124-176): the base `generateParticipantInfo`
  and `generateFitbitInfo` (as in `stellar_info.json`), and the conditions
  table: `True`, `pg-buddy`, `True`, `pg-ecoach`, `True`, `False`.
- `fitToThriveMind_dailyMind.json`, `fitToThriveMind_dailyPamind.json`
  (340-432): `sessionsByType` from `Session.fetchBySessionType`, `createdAt
  DESC`. Audio rows (types 1 and 3) first, then video (0 and 2). Mind:
  Sitting Sat 12-07 06:15 (89999 ms rounds to `1 mins`, notes `Sleepy`),
  Body scan Tue 12-03 20:00 (`10 mins`, `Calm`), video Breathing Wed 07:30
  (450000 ms is 7.5, `Math.round` gives `8 mins`, reflection `-`). The
  session the week after is outside the window. PA Mind: Stretch with no
  intensity, duration or notes (`null`, `Moment.duration(undefined)` is
  `0 mins`, `null`), video Walk and breathe (20.5 rounds up to `21 mins`).
- `fitToThriveMind_ecoach.json` (437-492): conversations of the eCoach
  channel, `kind` then `createdAt` (conv-1, conv-2, then kind 1's conv-3).
  `lastMessageForConvo` (271-278) prints the newest post's **`updatedAt`**
  (a minute after `createdAt`: 4:41 PM, Wed 8:06 AM), `-` for conv-3.
  `convoHasUnread` (280-290) tests `in` on a Map, false for a
  conversation id, so `-`. Four cells under a three-column header; links
  `posts` to the channel id, then to the conversation id. `_empty` (T103,
  eCoach `pg-quiet` with no conversation): the one-cell header `There are
  no Conversations to display`. `_none` (T104, eCoach 0): `T104 is Not in
  the Ecoach Condition` with empty content.
- `fitToThriveMind_participants.json` (333-350, 185-230): fixed clock Fri
  2026-12-04, rows for Mon 2026-11-30 to Sun 12-06 (`seed_fttm_current_week`:
  zone 22 this week, 9 last week; steps 5000 and 1200). T100 week 367 (2562
  days since 2019-11-25, as for stellar), `Bd Ec Md -`, wave 2, last
  message Thu Dec 5th 4:40 PM. T200 has no settings, so week `error`. T101
  has settings but no condition: `- - - -`, wave `-`. `_empty`
  (`participantNumber=Z9`): `No participants to display`, Paging items 0.
- `fitToThriveMind_notifications.json` (544-600, 607-650), `wave=2`: only a
  row with an eCoach group whose latest condition's `wave == 2` (loose) is
  kept, T100. `_empty` (no `wave`): `waveFilter === null` is never true for
  `undefined`, and `2 == undefined` is false, so no row; the Paging items
  still count all three participants.

### myActivity (`api/server/models/pages/myActivity/`)

These were also rendered through the port and checked by hand. Every
value below was worked out from the JS before the render, and each matched.
`endDate` is
`Moment(input.endDate)` with no `endOf('day')` (`maPageData.js` 15-18).

Fixture (`seed_ma`): M100, coach Ada Lovelace, user location Chicago, not
dropped; settings start Mon 2019-11-25; base weekly-view conditions week 2
(wave 1, randomization 1, randomizationWeek 3) and week 3 (randomization
2, randomizationWeek 4), and week 367 (the fixed clock's week, as week 2);
goals (`Goal.fetchForParticipant`, a list) Mon 12-02 09:00 `"150"` and Tue
12-10 09:00 `"120"`; Fitbit days 12-03 (4000 steps, fairly 20, very 10),
12-05 (6500, 15, 0), 12-11 (3000, 30, 18), 2026-12-02 (5000, 20, 5).

- `myActivity_weekly.json` (145-165; `maPageView.js` 63-71, 127-206): the
  parent reads conditions weeks 2 to 4 (`endDate` 12-15 00:00 is week 4), so
  `wave` (the FIRST condition's) is 1 and `randomization` and
  `randomizationWeek` (the LAST one's) `Online Gym` and 4; site Chicago.
  Rows Mon 12-02 and Mon 12-09 (to `endOf('isoWeek')` of 12-15). Week
  column `calculatedweek(settings.startDate)` (89-100): 7 days is
  `Math.round(1)` + 1 = 2, 14 days 3. Row 1: 10500 steps, MVPA (20 + 10) +
  (15 + 0) = 45, goal 150 (the row's own `fetchGoals`), `toFixed(0)` of 30
  = `"30"`; row 2: 3000, 48, 120, `"40"`. Each row links `daily` to its
  week. Charts: subtitle, then `ChartData(d.week, [d.week, value])` where
  `d.week` is the row's first condition's week (2, then 3); `Line` for
  MVPA, `Bar` otherwise.
- `myActivity_dailySummary.json` (167-186; 73-80, 84-125): `datesByDay`
  runs Mon 12-02 to Sun 12-08 (its midnight end is included). Each day
  shares the parent's goals (goal 1 only, so 150); per day steps and MVPA,
  0 where no record. The title's week is the parent's first condition's
  (2). Chart labels `ddd`.
- `_empty` (`seed_ma_empty`: M101, settings only, dropped): `-`,
  `Unknown`, `Unknown`, `-`, `Unknown` (no user); goal minutes -1, so
  `(0 / -1) * 100` is `-0` and `toFixed(0)` is `"0"`; the weekly chart labels
  and the daily title's week are `no condition`.
- `myActivity_participants.json` (129-143; 32-61): rows for the fixed
  clock's iso week. Each row reads settings, conditions and Fitbit
  records only, so the coach is `Unknown`. M100: week 367, randomization
  week 3, `No`, `Coaching`, 5000, 25, wave 1. M101: `no condition`, `-`,
  `Yes`, `Unknown`, 0, 0, `-`. The content is the Table itself (not an
  array), and its title `''` is falsy, so it has no title key. `_empty`
  (`participantNumber=Z9`): the header only.

## D-26 slot 3: optToMove and fitForSurgery (11-16)

Same method as slot 2. The tracer golden (`optToMove_weekly.json`) was
derived by hand before the port ran. The other page goldens were rendered
through the port and then checked by hand, cell by cell, against each
study's PageView and PageData and the fixtures in `test_pages_slot3.py`.
Zone, window and settings start are the same as slots 1 and 2.

### optToMove (`api/server/models/pages/optToMove/`)

Frame's optToMove is a copy of fitToThriveMind. `diff -w` of the two
leaves only these differences, so the port subclasses slot 2's classes:

- `shortCondition` (173-199) prints `'Pa '` or `'- '` for PA Mind, with a
  trailing space (fitToThriveMind prints `'Pa'` or `'-'`).
- The getter for last week's zone minutes is `lastWeeksfitbitHRmins`
  (109-125). The body is the same as fitToThriveMind's.
- `_fetchParticipantRow` (334-350) has `fetchLatestPost` commented out, so
  a participants row never reads a Post.
- `generateParticipants` has no `Last Message` column and prints
  `lastWeeksfitbitHRmins`.

Fixture (`seed_o2m`): O100, coach Ada Lovelace, location Skokie, Google
record synced an hour before the fixed clock. Two conditions; the earliest
(Tue 11-26) is read: buddy `pg-o-buddy`, eCoach `pg-o-ecoach`, mind false,
paMind true, wave 1. Heart records (fatBurn, cardio, peak, zone) 12-02 (10,
4, 1, 25), 12-06 (12, 6, 0, 20), 12-12 (8, 2, 2, 30). Fitbit steps 12-02
3000, 12-06 7200, 12-14 2500. Goals Mon 12-02 `"100"` and Tue 12-10
`"90"`.

- `optToMove_weekly.json` (the tracer, derived by hand): `Last Message` is
  the newest eCoach-channel post, Fri 12-06 14:05. Week 2: moderate 10 + 12
  = 22, vigorous (4 + 1) + (6 + 0) = 11, zone 45, goal 100, `45 %`, steps
  10200. Week 3: 8, 4, 30, 90, `toFixed(0)` of 33.3 is `33 %`, 2500.
- `optToMove_dailySummary.json`: `Last Message` is `-` (daily pages fetch
  no post); a row per day, 0 where there is no record.
- `optToMove_dailyActivity.json`: 22, 11, 100, 45; the sessions are the two
  week-2 heart records. `_empty` (O101): `[0, 0, -1, 0]` and `No Fitbit
  Activity Data`.
- `optToMove_dailyBuddy.json`: the buddy O200 (Thu 12-05 heart record 18,
  5, 1, 24; Fitbit 5600 steps, fairly 12, very 3, lightly 40): `[18, 6, '-',
  24]`, then the Fitbit day: MVPA 15, active 55, `FitbitRecord`. `_empty`:
  the title-only table, then `null`.
- `optToMove_info.json`: the conditions table `True`, `pg-o-buddy`, `True`,
  `pg-o-ecoach`, `False`, `True`, then the Fitbit details.
- `optToMove_dailyMind.json`, `optToMove_dailyPamind.json`: audio rows
  first, then video. Mind: Evening scan (930000 ms rounds to `16 mins`),
  then Morning breath (`5 mins`, reflection `-`). PA Mind: Cool down (no
  intensity, `0 mins`), Stretch (`2 mins`), then video Walk (`25 mins`).
  The video the week after is outside the window.
- `optToMove_ecoach.json`: conv-o1 and conv-o2 (kind 0), then conv-o3
  (kind 1, no post, `-`). The last-message cell is the newest post's
  `updatedAt`, a minute after `createdAt`. `_empty` (O103) and `_none`
  (O104): as for fitToThriveMind.
- `optToMove_participants.json`: O100 `Bd Ec - Pa `, week 367, zone `14 /
  6`, steps `4100 / 900`, wave 1. O200 has no settings, so week `error`.
  O101 is `- - - - `. `_empty` (`participantNumber=Z9`): the header only,
  Paging items 0.
- `optToMove_notifications.json` (`wave=1`): only O100 is kept, with its
  last message Fri 12-06 2:05 PM. `_empty` (no `wave`): no row, and the
  Paging items still count all three participants.

### fitForSurgery (`api/server/models/pages/fitForSurgery/`)

Frame's fitForSurgery is a copy of myActivity's `maPageData.js`, with
these changes:

- `pageIDs` is `weekly` and `dailySummary` only (28-33).
- There is no `fetchGoals` override, so `this.goals` is the base
  `Goal.fetchObjectForParticipant` object, keyed by the goal's local
  start date.
- Getters 88-361 are added. `goalTypeOn` (252-361) has the same text as
  `ftmbDaily.js` 59-168, so the port shares `ftmb.goal_type_label`.
- The day row (465-471) fetches Fitbit records, activities and survey
  results. The week row (473-481) also fetches goals and conditions.

The PageView (`fitForSurgeryPageView.js` 15-19) also maps `participants`,
but the PageData never fetches it. `_generateParticipants` (32-61) then
reads `.map` of undefined, a TypeError in the view. So the page answers
D-12's 400 with one `step=page_view` line, and there is no golden for it.

`combinedSteps` (164-184) keys each activity by `Moment(act.date)`. That
call reads unix seconds as milliseconds, so every activity lands on
`1970-01-18`. Its steps count toward the week's total and day count, but
never toward `daysGoalMet` (186-205). `dateRangeArr` (207-220) excludes the
end date.

Fixture (`seed_f4s`): S100, coach Ada Lovelace, location Rockford, not
dropped. Week-view conditions for weeks 2 and 3. Goals by steps: Mon 12-02
5000, Thu 12-05 6000, Tue 12-10 4000. Fitbit records (steps, fairly,
very): 12-02 (5200, 10, 5), 12-03 (3000, 0, 0), 12-05 (6100, 20, 10),
12-10 (4500, 5, 5). Activities: Wed 12-04 07:00 (MET 4, MVPA 30, 2500
steps) and Wed 12-11 18:00 (MET 2, MVPA 10, 800 steps). Surveys: 12-02
(rating 2, met, type 2, 4800 steps), 12-05 (rating 4, not met, type 1,
5500), 12-10 (rating 3, not met, type 4, 4100).

- `fitForSurgery_weekly.json` (`fitForSurgeryPageView.js` 63-153): the
  info table is Participant Number, Coach and Site. Week 2:
  - days goal met 2 (5200 >= 5000 and 6100 >= 6000);
  - MVPA 45 from Fitbit plus 30 from the MET 4 activity, 75;
  - `4200 over 4 days`: 5200 + 3000 + 6100, plus the activity's 2500 on
    1970-01-18;
  - symptom `(2 + 4) / 2` is `3.00`.
  Week 3: 1, 10 (the MET 2 activity is not MVPA), `2650 over 2 days`,
  `3.00`. Charts: MVPA is a `Line` of the Fitbit minutes (45, 10); Steps is
  a `Bar` of the totals (16800, 5300).
- `fitForSurgery_dailySummary.json` (71-81, 154-205): the title is `Day By
  Day Breakdown - Week 2 (12/2/2019 - 12/8/2019)`. Each day shows:
  - the goal, or `-`;
  - `goalTypeOn`: `+10%` for type 2 met, `-20%` for type 1 not met, and
    `null` with no survey;
  - `Y` or `N`;
  - the Fitbit steps;
  - the day's manual steps (2500 on 12-04);
  - the steps the goal was based on;
  - the rating.
  The symptom chart is a `Line` (`2.00`, and `0.0` with no survey); Steps
  is a `Bar`; MVPA is a `Line`.
- `_empty` (`seed_f4s_empty`, S101: settings only, dropped): `Unknown`
  coach and site, `0 over 0 days`, `0.0`. The chart labels and the daily
  title's week are `no condition`.

## D-26 overflow: prove (11-21)

`api/server/models/pages/prove/` (`paPageController.js`, `paPageData.js`,
`paPageView.js`) and its model `couchbase/prove/paSessionSurvey.js`. Zone,
UserSettings start (Mon 2019-11-25) and the window are as for the slots:
weekly `2019-12-02` to `2019-12-15`, daily pages `2019-12-02` to
`2019-12-08`. Fixture `seed_prove` in `test_pages_prove.py`: P100, start
weight 210. Conditions (`appGroup`, `weightDelta`): week 2 (1, -1.5), week 3
(1, -2.25), week 4 (2, 0.5). Goals: Mon 12-02 09:00 (`activity` `"150"`,
`highIntensity` `"100"`, `lowIntensity` `"40"`) and Tue 12-10 09:00
(`"180"`, `"110"`, `"45"`). DailyStates: 12-05 (no flag), 12-12
(`inadequateMinutes`), 12-16 (no flag, past the window). Session surveys
(`SURVEYS`, `confirmedEndSessionTimestamp` in the view key, minutes logged,
high, low, steps): s1 Tue 12-03 07:40 (40, 12, 25, 3200); s2 Sun 12-08
23:59:59, the first week's last second (30, 5, 20, 2500); s3 Wed 12-11 18:45
(45, 15, 28, 4100); s4 Fri 12-13 07:30 (-5, `"7"`, -1, none). Outside: s5
confirmed Mon 12-16 00:00 (the window's end + 1), and s6, another owner's,
inside the window. Actigraph records (`ACTIGRAPH`, start, steps, intensity):
a1 Tue 12-03 07:05 (120, 2), a2 07:06 (95, 1), a3 Wed 12-11 18:10 (150, 3);
a4 Mon 12-16 00:00 (999) is outside.

- `prove_weekly.json` (the tracer, derived by hand before the port ran).
  `_fetchWeekly` (`paPageData.js` 415-435) makes a row per iso week while
  `curDate < endOf('isoWeek')`: Mon 12-02 to Sun 12-08 23:59:59 and Mon
  12-09 to Sun 12-15 23:59:59. The participant table (`paPageView.js`
  407-424): the latest condition of the whole window is week 4, `appGroup`
  2, so `Exercise + Nutrition` and the `Add Goal` button (`goals/add`,
  98-107), no Start Intervention; `Call?` is the last DailyState in
  `2019-12-02` to `2019-12-15` (12-12, `inadequateMinutes`), `Yes`
  (174-188). Week rows (477-495):
  - week 2: conditions 2 and 3 (`calculateWeekNumber` of the row's
    bounds), so `week` 2 (the first) and `weightDelta` -2.25 (the latest,
    273-280); logged 40 + 30 = 70, low 25 + 20 = 45, high 12 + 5 = 17
    (s2 at the row's last second is in: the end key is inclusive); goal
    `parseInt('150')`; Actigraph steps 120 + 95 = 215.
  - week 3: conditions 3 and 4, so 3 and 0.5; logged 45 + 0 = 45 (s4's -5
    counts 0, 194-205), low 28 (s4's -1 fails `>= 0`, 135-146), high 15 + 0
    = 15 (s4's `"7"` is 0 through the `highIntensityMins` getter,
    `paSessionSurvey.js` 45-48); goal `parseInt('180')`; steps 150.
  - s5, a4 and s6 appear nowhere.

  The golden is tied to the seeded window by two tests: one asserts every
  row behind the totals lies inside the window (s5 and a4 at its end + 1)
  and that each week's cells equal the totals of the seeded rows in that
  week, all non-zero; the other seeds the same rows two weeks later and
  gets a different body with every total 0.

The other page goldens were rendered through the port, then checked by
hand, cell by cell, against `paPageData.js`, `paPageView.js` and the
fixture (as slots 2 and 3). The daily window Mon 12-02 to Sun 12-08 covers
condition weeks 2 and 3, so `week` is 2, the latest condition is week 3
(`Exercise`), and the goal is Mon 12-02's (thresholds 100 and 40, weight
195, calories 1600, fat 55, protein 80). `Call?` is the 12-05 state, `No`.
The participant table on the daily pages has no button (`false, false`).
The daily pages also see the foods Oatmeal Tue 12-03 12:30 (300.7 cal, 10 g
fat, 12.5 g protein) and Salad Thu 12-05 08:15 (250, 10.6, 8); Pasta Wed
12-11 is outside. Weights: a manual 205.5 Tue 12-03 07:00 and an Aria 92.5
kg Thu 12-05 (`92.5 * 2.2046` = 203.9255 lbs).

- `prove_dailySummary.json` (`paPageData.js` 387-410, `paPageView.js`
  58-70, 316-400): a nutrition and an activity row per day of
  `datesByDay`. Nutrition: `weight + ' lbs' + weightType`, so `0 lbs` with
  no weight, `205.5 lbs (Manual)` on 12-03 and `203.9255 lbs (Aria)` on
  12-05; `parseInt` calories, fat and protein. Activity: s1 on 12-03 (1, 25,
  12, 40, 3200) and s2 on 12-08 (1, 20, 5, 30, 2500), s2 at the day's
  last second. Then a `24 Hour Actigraph` chart per day (a1 and a2 on
  12-03 at `07:05 am` and `07:06 am`, intensities 2 and 1), with the
  parent's goal lines. `[].concat([...], tabs, [a, b, charts])` flattens
  one level, so the seven charts are one nested array.
- `prove_dailyNutrition.json` (361-382; 72-90, 210-302): the details row
  subtracts from `latestWeight`, the weight object, so `NaN lbs` twice;
  meals `dddd L` and `hh:mm a`. Each chart appends (an object). Averages
  `parseInt(550 / 7)` = 78 cals, `parseInt(20 / 7)` = 2 grams of fat and
  of protein; the weight chart has no average and its subtitle is
  `Current Weight - 203.9255`, the parent's last weight.
- `prove_dailyActivity.json` (334-356; 44-56, 129-205): details `[40, 45,
  100, 17, 150, 70]`; sessions s1 `07:00 am - 07:40 am` and s2 `11:20 pm -
  11:59 pm` with the `lowIntensityMins`/`highIntensityMins` getters. A
  chart per session survey, titled with its start date: frame builds each
  row from `Moment.unix(createdAt)` to `Moment.unix(confirmedEnd)`, which
  the constructor moves to `endOf('day')`, so s1's chart reads a1 and a2
  and s2's (23:20 to 23:59:59) reads none. Nested as on `dailySummary`.
- `_empty` for each page id (`seed_prove_empty`, P101: settings only):
  `Unknown`, `ERROR` (no DailyState), `week` `no condition`, goals 0 and
  `goalMinutes` -1. `weekly_empty`: `group` 0, so the `Start Intervention`
  button (`device`, 430-434) and no Add Goal; two rows of 0. `dailyNutrition_empty`:
  `0 lbs`, `0 lbs` (-1 - -1), `-1 lbs` (-1 - 0), `No Food`, averages 0.
  `dailyActivity_empty`: `No Sessions` and an empty chart array.
  `dailySummary_empty`: seven rows of 0.

Not ported: `paData.js` and the eight row classes (`paSession*`,
`paFood*`, `paDailyActivity*`, `paDailyNutrition*`). Nothing in frame's
pages path requires them (only one another), so no page id reaches them.

## D-26 overflow: uOfK (11-22)

`api/server/models/pages/uOfK/` (`ukPageController.js`, `ukPageData.js`,
`ukPageView.js`). Zone, UserSettings start (Mon 2019-11-25) and the window
are as for the slots: weekly `2019-12-02` to `2019-12-15`, daily pages
`2019-12-02` to `2019-12-08`. Fixture `seed_uofk` in `test_pages_uofk.py`:
U100, `tz` `America/New_York`. Conditions (`appGroup`, `weightDelta`): week
2 (1, -1.5), week 3 (2, -2.25), week 4 (2, 0.5) by default, so the latest
condition of either window is `CV` (2). Goals: Mon 12-02 09:00 (`activity`
`"150"`, F&V 5, sleep 420, relaxation 3, inactive 600, stress 4, reward
10) and Tue 12-10 09:00 (`"180"`, 6, 450, 4, 550, 3, reward `null`).
Foods (`FOODS`, F&V credit): Oatmeal Tue 12-03 12:30 (4), Salad Thu 12-05
08:15 (5), Apple Sun 12-08 23:59:59, the first week's last second (6),
Pasta Wed 12-11 19:00 (1), Banana Fri 12-13 10:00 (2). Fitbit records
(`FITBIT`, sedentary, lightly, fairly, very): fr1 Tue 12-03 (600, 100, 20,
10), fr2 Thu 12-05 (500, 50, 30, 20), fr3 Tue 12-10 (700, 60, 25, 15).
Activities (`ACTIVITIES`, MET, MVPA): act1 Wed 12-04 07:00 (4, 30), act2
Sat 12-07 10:00 (2, 15), act3 Tue 12-10 18:00 (3.5, 45). Outside: Cake,
fr4 and act4 at the window's end + 1, and Soup, another owner's, inside
the window.

- `uOfK_weekly.json` (the tracer, derived by hand before the port ran).
  `_fetchWeekly` (`ukPageData.js` 427-447) makes a row per iso week: Mon
  12-02 to Sun 12-08 23:59:59 and Mon 12-09 to Sun 12-15 23:59:59. The
  participant table (`ukPageView.js` 115-132): `CV`, so no Start
  Intervention button; Incentive Earned is the latest goal's
  `rewardEarned`, and the whole window's latest goal (Tue 12-10) has
  `null`, so `-`. The CV columns (139-184), each row (191-226):
  - week 2: logged 4 (`combinedActivity`: fr1, fr2, act1, act2); F&V low 4
    and high 6 (Apple at the row's last second is in); MVPA 30 + 50
    (Fitbit fairly + very) + 30 (act1; act2's MET 2 is under 3) = 110;
    goal `parseInt("150")`; inactive high `floor(600 / 130)` = 4 and
    `floor(500 / 100)` = 5, so 5; inactive low 0 (frame's min starts at 0).
  - week 3: logged 2 (fr3, act3); F&V 1 and 2; MVPA 40 + 45 = 85; goal
    `parseInt("180")`; inactive high `floor(700 / 100)` = 7; low 0.
  - Cake, fr4, act4 and Soup appear nowhere. Each row links `dailySummary`
    over its own week.

  The golden is tied to the seeded window by two tests: one asserts every
  row behind the totals lies inside the window (the outside rows at its
  end + 1) and that each week's cells equal the totals of the seeded rows
  in that week, all non-zero; the other seeds the same rows two weeks
  later and gets a different body with every total 0.

The other page goldens were rendered through the port, then checked by
hand, cell by cell, against `ukPageData.js`, `ukPageView.js` and the fixture
(as prove). The daily window Mon 12-02 to Sun 12-08 covers condition weeks
2 and 3, so `week` is 2 and the latest condition is week 3 (`CV`); the
latest goal is Mon 12-02's, so Incentive Earned is 10. The daily pages'
participant table has no button (`false, false`), and five `DailyControl`
tabs follow it (Summary, Nutrition, Activity, Sleep, Stress; 676-754).
More of the fixture: UserSleep us1 `2019-12-03` (Mon 22:30 to Tue 06:15,
465 minutes, 12 awoken, 20 to sleep) and us2 `2019-12-11` (390.5 minutes);
FitbitSleep fs1 `2019-12-05` (`startTime` `2019-12-04T23:10:00.000`, 480 in
bed, 430 asleep, 35 awake, 15 to fall asleep); UserStress st1 Tue 12-03
20:00 (3), st2 Fri 12-06 21:15 (6), st3 Thu 12-12 (4); Sessions se1 Tue 12-03
21:00 (type 0, 605 s), se2 Thu 12-05 07:30 (type 2, 900 s), se3 Fri 12-06
12:00 (no `sessionType`), se4 Wed 12-11 20:00 (type 1).

- `uOfK_dailySummary.json` (485-522; 35-45, 230-322): a row per day; CV
  columns. Each day row reads no goal or condition. F&V, Fitbit fairly +
  very plus the day's MET-3 activities; `totalInactiveMinutes` is `null`
  (`NaN`) on a day with one Fitbit record (`reduce` with no initial value
  returns the record, and `parseInt` of it is `NaN`) and 0 on a day with
  none. The Apple at Sun 23:59:59 is on 12/8.
- `uOfK_dailySummary_ss.json` (groups 2, 1, 1, so the latest is SS):
  `avgsleep` per day (`7h 45 m` on 12/3, `7h 10 m` on 12/5), Sleep Goal
  `-` (a day row has no goal), relaxation sessions per day, the day's
  stress rating.
- `uOfK_dailySummary_assessor.json` (groups 0, 3, 3, so `Eligible`, and an
  admin whose `groups` hold `mbcAssessor`; `admin.js` 113-117): the eight
  columns with `Sat Fat Grams` (`2 g` on 12/3; a missing `satFat` is 0).
- `uOfK_dailyNutrition.json` (529-557; 47-57, 329-387): details `[5, 2, 0]`
  (`floor(parseInt(15) / 7)`, `floor(3 / 7)`); meals in the participant's
  zone (`America/New_York`, 365-368), so the Apple, Sun 23:59:59 CST, reads
  `Monday 12/09/2019` `12:59 am`. `fetchUserFoods` runs before the
  participant is fetched, so the window itself is the process zone's.
- `uOfK_dailyActivity.json` (565-593; 59-70, 391-458): details `[150, 110,
  '-', 550]`; the Fitbit rows (fr1, fr2), then every manual row whatever
  its MET (act1, act2).
- `uOfK_dailySleep.json` (595-618; 72-82, 462-532): details `[420,
  '7h 27 m']` (`(465 + 430) / 2`); us1 `11:30 pm - 07:15 am` in the
  participant's zone; fs1 `11:10 pm - 07:10 am` (`formatTime`, then
  `Moment(startTime).add(480, 'minutes')`, local).
- `uOfK_dailyStress.json` (628-645; 85-97, 535-619): details `[3, 4, 3, 6,
  5]` (`Math.round(4.5)`); ratings at `LT` of `createdAt`; the sessions
  holding a `sessionType` (se1 `Relax` `10 mins 5 secs`, se2 `Imagine`
  `15 mins 0 secs`), each at `LT` only.
- `uOfK_info.json` (449-458; 99-107): the base `generateParticipantInfo`
  and `generateFitbitInfo` tables (as stellar's, without its conditions).
- `uOfK_weekly_ss.json` (groups 2, 1, 1; 139-226): the SS columns. Week 2:
  shortest `7h 10m` (fs1), longest `7h 45m` (us1), Mon 12-02's goal 420, 2
  relaxation sessions, stress `Math.round(4.5)` = 5. Week 3: us2's 390.5
  is `parseInt` to 390, `6h 30m` twice; goal 450; se4; stress 4. The whole
  window's latest goal (Tue 12-10) has `rewardEarned` `null`, so `-`.
- `_empty` for each page id but `info` (`seed_uofk_empty`, U101: settings
  only): `Unknown`, `week` `no condition`, goals `-`, `goalMinutes` -1.
  `weekly_empty`: group 0, so the `Start Intervention` button (633-637)
  and three columns. `dailySummary_empty`: the plain seven columns (a root
  admin is no `mbcAssessor`). `No Food`, `No Fitbit Activity Data` and `No
  Manual Activity Data`, `No Sleep Data` (four cells), `No Stress Data`
  and `No Stress Managment Data` (frame's spelling).

`info` has no `_empty` golden: with no user, `generateParticipantInfo`
throws, a D-12 400 (`test_uofk_page_errors_are_d12s_400`).

Not ported: nothing. `ukPageController.js`, `ukPageData.js` and
`ukPageView.js` are uOfK's only files, and the pages path reaches all of
them.

## D-26 overflow: fitForTreatment (11-22)

`api/server/models/pages/fitForTreatment/` (`fitForTreatmentPageController.js`,
`fitForTreatmentPageData.js`, `fitForTreatmentPageView.js`). The goldens
were rendered through the port, then checked by hand, cell by cell, against
the two frame files and the fixtures (as prove). Two goldens are tied to
their seeded windows by a coverage test and a moved-seed test each:
`participants` (the first page id) and `weekly`.

The participants page reads the last 21 days before the fixed clock (Fri
2026-12-04 06:00 CST): Fitbit records dated `2026-11-13` to `2026-12-04`,
activities from `unix()` of Fri 11-13 06:00 to now (583-597). Fixture
`seed_roster` in `test_pages_fit_for_treatment.py`: T200 (settings start Mon
2026-11-09, coach Ada Lovelace, Google Health) with records 11-13 (5000),
11-20 (4000), 12-04 (6000), and activities at 11-13 06:00 exactly (1200
steps) and 12-04 05:00 (1500); outside are records 11-12 and 12-05, and
activities one second before the window and one after now. T201 (started
Mon 11-30, dropped, no coach, no data). X900, a uOfK participant with a
record today, is never listed (`fetch_participants_paged` reads the route's
`studyId`).

- `fitForTreatment_participants.json` (`fitForTreatmentPageView.js` 62-113):
  T200: `calculatedweek` 4 (UTC iso weeks Mon 11-09 to Mon 11-30, plus 1,
  419-430); `No`; today's steps 6000 + 1500 = 7500 (`combinedSteps` keyed
  by `Moment.unix(act.date)`); `(5000 + 4000 + 6000 + 1200 + 1500) / 21` =
  `842.86`; two records at 5000 or more, `2 of 21 : 0.10%`. T201: week 1,
  `Yes`, `-`, 0, `0 of 21 : 0.00%`, `No Fitbit credentials`. Then the
  `Pages` and `Items` paging objects.
- `fitForTreatment_participants_empty.json`: a study with no participant,
  `No participants to display` and the empty paging.

The 2019 pages use fixture `seed_fft`: T100 over Mon 2019-12-02 to Sun
2019-12-15, settings start Mon 2019-11-25. Conditions (raw rows, newest
first): c2 Mon 12-02 (appGroup 0, coaching false, hasEmr true, hasPartner
false) and c1 Mon 11-25 (1, true, false, 1); `latestCondition` is the LAST
row, c1 (445-450), so App `True`, Emr `-`, Coaching `True`, Partner `True`.
Goals at 09:00 (`steps`): 12-02 5000, 12-03 5500, 12-05 6000, 12-10 4000.
Fitbit records (steps, fairly + very): 12-02 5200 (15), 12-03 3000 (0),
12-05 6100 (30), 12-10 4500 (10). Activities (MET, MVPA, steps): Wed 12-04
07:00 (4, 30, 2500), Tue 12-03 18:00 (2, 15, 2500), Wed 12-11 18:00 (2, 10,
800). Surveys (rating, met, goalType, calculatedSteps): 12-02 (2, true, 2,
4800), 12-05 (4, false, 1, 5500), 12-10 (5, false, 4, 4100). Outside: a
goal, record, activity and survey on Mon 12-16.

- `fitForTreatment_weekly.json` (465-487, 473-481; view 44-50, 162-214):
  rows Mon 12-02 to Sun 12-08 and Mon 12-09 to Sun 12-15, each holding the
  parent's settings. Week 2: `calculatedweek` 2; goals met on 12-02 (5200),
  12-03 (3000 + 2500, the activity on its own day) and 12-05 (6100), so 3;
  MVPA 15 + 30 (Fitbit) + 30 (the MET 4 activity) = 75; `19300 / 4` =
  `4825 over 4 days` (Fitbit days 12-02, 12-03, 12-05 plus the activity
  day 12-04); ratings 2 and 4, `3.00`. Week 3: 3; 12-10's 4500 meets 4000,
  so 1; MVPA 10; `5300 / 2` = `2650 over 2 days`; `5.00`. The charts are
  labelled by `calculatedweek`; the MVPA chart is the Fitbit minutes only
  (45, 10), the steps chart `totalSteps` (19300, 5300).
- `fitForTreatment_dailySummary.json` (489-505; view 51-58, 216-270): a
  row per day sharing the parent's goals (12-02, 12-03, 12-05). 12-02:
  `Y`, `+10%` (rating 2, met, type 2), `Y`, 5000, 5200, 5200, 0, 4800, 2.
  12-03: the activity's 2500 is manual steps on 12-03, so 5500 meets 5500.
  12-04: 2500 manual steps, no goal (`-`), so `N` (`2500 >= '-'` is
  false). 12-05: `-20%` (rating 4, not met, type 1). Title `Week 2`.
- `fitForTreatment_info.json` (552-561; view 27-35, 115-133): the base
  participant and Fitbit tables around Condition Details.
- `fitForTreatment_weekly_empty.json` and
  `fitForTreatment_dailySummary_empty.json` (`seed_fft_empty`, T101:
  settings only): `No Condition` four times, `Unknown` coach and site,
  rows of 0, `0 over 0 days`, `0.0`, goals `-`.

`info` has no `_empty` golden: with no user, `generateParticipantInfo`
throws, a D-12 400. A participants row with no settings throws in the
view (`pData.settings.startDate`), also a D-12 400.

Not ported: nothing. The three files are fitForTreatment's only ones, and
the pages path reaches all of them.

## D-26 overflow: wells (11-23)

`api/server/models/pages/wells/` (`wellsPageController.js`,
`wellsPageData.js`, `wellsPageView.js`), frame `api` @ `59dc146`. wells is
not a copy of a ported study (`diff -w` against every other study's
PageData and PageView changes 940 to 1,520 lines), so it is ported from its
own files. Zone and the window are as for the slots: weekly `2019-12-02` to
`2019-12-15`, daily pages `2019-12-02` to `2019-12-08`. Fixture `seed_wells`
in `test_pages_wells.py`: W100, `tz` `America/New_York`, coach Grace
Hopper, `startWeight` 210, an active Google Health record synced an hour
before the fixed clock. UserSettings: `startDate` Mon 2019-11-25 00:00,
`runInStartDate` Mon 2019-12-02 00:00. Conditions (`appGroup`): week 2 (1),
week 3 (2), so the latest condition of either window is `Lifestyle + Sleep
Ex.` (`wellsPageData.js` 61-83). FitbitSleep sessions (`FITBIT_SLEEP`,
`dateOfSleep`, main or nap, `timeInBed`, `minutesAsleep`): fs1 Tue 12-03
(main, 480, 440), fs2 Thu 12-05 (main, 540, 500), fs3 Thu 12-05 (nap, 60,
45), fs4 Tue 12-10 (main, 420, 390), fs5 Sat 12-14 (main, 450, 400). Foods
(`FOODS`, calories): Oatmeal Tue 12-03 08:30 (300.7), Salad Thu 12-05 12:15
(250), Apple Sun 12-08 23:59:59, the first week's last second (95), Pasta
Wed 12-11 19:00 (1000), Banana Fri 12-13 10:00 (105). Fitbit records
(`FITBIT`, steps, fairly, very): fr1 Tue 12-03 (5000, 20, 10), fr2 Thu 12-05
(7000, 30, 20), fr3 Tue 12-10 (6000, 25, 15). Activities (`ACTIVITIES`,
MET, MVPA): act1 Wed 12-04 07:00 (4, 30), act2 Sat 12-07 10:00 (2, 15),
act3 Tue 12-10 18:00 (3.5, 45). Outside: fs6, Cake, fr4 and act4 one past
the window's end (Mon 12-16, or its 00:00), and fs7 and Soup, another
owner's, inside the window.

- `wells_weekly.json` (the tracer, derived by hand before the port ran).
  `_fetchWeekly` (`wellsPageData.js` 897-922) starts at
  `Moment.unix(settings.runInStartDate).startOf('isoWeek')` (906), not at
  `startDate`, and runs `while (curDate < end)` with `end` the end of
  `endDate`'s iso week (907): rows Mon 12-02 to Sun 12-08 23:59:59 and Mon
  12-09 to Sun 12-15 23:59:59. The participant table (`wellsPageView.js`
  205-234, `hasStartButt` true): the latest condition's `appGroup` is 2, not
  0, so no Start Intervention button; `Hopper, Grace`; the Google Health
  status `Data received Dec 4th 5:00 AM (Google Health)`. Each row
  (`generateWeekRowFrom`, 269-290):
  - week: `calculateWeekNumber` (`wellsPageData.js` 199-206),
    `floor((rowStart - settings.startDate) / 1 week) + 1`: 2, then 3;
  - `dateRange()`: `12/2/2019 - 12/8/2019`, `12/9/2019 - 12/15/2019`;
  - Avg Sleep Success % (`successStat('Avg')`, 284-297): each main sleep's
    `min(round(timeInBed / 510 * 100), 100)`, summed, `parseInt`, over the
    main sleeps. Week 2: fs1 94, fs2 106 capped to 100 (fs3 is a nap), 194 / 2
    = 97. Week 3: fs4 82, fs5 88, 170 / 2 = 85;
  - Calories (`calories`, 89-95): `parseInt` of the sum: 300.7 + 250 + 95 =
    645.7, so 645 (Apple at the row's last second is in); 1000 + 105 = 1105;
  - MVPA (`totalMVPAMinutes`, `pageData.js` 206-223): 30 + 50 (Fitbit
    fairly + very) + 30 (act1; act2's MET 2 is under 3) = 110; 40 + 45 = 85;
  - Steps (`fitbitSteps`, `pageData.js` 183-189): 5000 + 7000 = 12000; 6000;
  - fs6, Cake, fr4, act4, fs7 and Soup appear nowhere. Each row links
    `dailySummary` over its own week.

  The golden is tied to the seeded window by two tests: one asserts every
  row behind the totals lies inside the window (the outside rows one past
  its end, or another owner's) and that each week's cells equal the totals
  of the seeded rows in that week, all non-zero; the other seeds the same
  rows two weeks later and gets a different body, every row `No Sessions`,
  0, 0, 0.

The daily page goldens and the `_empty` and `_screening` variants were
rendered through the port, then checked by hand, cell by cell, against the
fixture and frame's source. The daily pages run over `2019-12-02` to
`2019-12-08`, so their week is 2. Further fixture rows: weekly goals
(`WEEKLY_GOALS`, kind 0; activity, weight, calories, fat): g1 Mon 11-25
(150, 190, 2000, 70) and g2 Mon 12-02 (180, 185, 1800, 60), g2 the latest; sleep goals (`SLEEP_GOALS`, kind
1, UTC instants): sg1 starting Wed 11-27 (sleep 22:00, wake 06:00) and sg2
starting Wed 12-04 (22:30, 06:30); a manual weight w1 Tue 12-03 13:15Z
(200.5 lbs); an Aria weight fw1 on 2019-12-05 at 13:30:00 (90 kg, 198.414
lbs, created 12-05 13:31Z); VAS surveys sv1 (`surveyDate` 2019-12-03,
created 12-04 02:00Z; 3, 2, 4) and sv2 (2019-12-06, created 12-07 03:30Z;
5, 1, 2).

- `wells_dailySummary.json`: the participant table with no button
  (`generateParticipantInformationTable(false, false)`), the four tabs
  (`DailyControl`, 1159-1233, Summary current), then `generateDailySummaryTable`
  (294-341), titled `Week 2 - Day by Day Summary`, one row per day from a
  child read over that day (`_fetchDailySummaryRow`, 980-997):
  - 12/3: `successStat('Avg')` 94 (fs1); weight time `08:15 AM` (w1's
    `createdAt` in `America/New_York`, since `participant.tz` is set) and
    weight `200.50` (`roundIfDecimal`); VAS time `09:00 PM` (sv1's
    `createdAt` in New York) with 3, 2, 4; MVPA 30 and steps 5000 (fr1);
    calories 300 and fat 10 (Oatmeal, `parseInt` of 300.7 and 10);
  - 12/4: MVPA 30 (act1, MET 4); everything else empty or 0;
  - 12/5: success 100 (fs2 capped; fs3 is a nap, adding 0, and
    `numSessions` counts main sleeps only); weight time `01:30 PM` (Aria: the
    UTC `time`) and `198.41`; MVPA 50, steps 7000 (fr2); 250 and 10 (Salad);
  - 12/6: only sv2: `10:30 PM`, 5, 1, 2;
  - 12/8: Apple (eaten at the day's last second): 95 calories, fat 0;
  - every day without a session shows `No Sessions`; without a weight `''`
    and `undefined` (`null`); without a survey `''`.
- `wells_dailyActivity.json`: `generateDailyActivitySummaryTable` (349-371):
  goal 180 (`goalMinutes`, `parseInt(g2.activity)`) and MVPA 110 (30 + 50 +
  30); `generateDailyActivityDetailsTable` (377-417): fr1 `2019-12-03` 5000
  `Fitbit` 30, act1 `2019-12-04` 1000 `Manual` 30 `Walking`, fr2
  `2019-12-05` 7000 `Fitbit` 50, act2 `2019-12-07` 2000 `Manual` 15 `Yoga`
  (by `sortDate`); both titled `Week 2  Details (12/2/2019 - 12/8/2019)`
  (two spaces, as frame writes it).
- `wells_dailyNutrition.json`: four tables after the tabs, and no chart:
  `_generateDailyNutrition` (72-90) closes `[].concat(...)` after the survey
  table, so the three nutrition charts are comma operands, evaluated and
  dropped. Details (424-468): start `210 lbs`, latest `198.41 lbs` (fw1, the
  last by date), change `-11.59 lbs`, goal `185 lbs` (wells' `goalWeight`,
  183-189), to go `13.41 lbs`, `1800 cals`, `60 g`. Weight logs (631-674),
  `2 weights logged this week`: `Manual`, `200.50 lbs`, no logged time
  (`undefined`, only an Aria weight has one), created `Tuesday 12/03/2019
  08:15 AM` (New York); `Aria`, `198.41 lbs`, logged `Thursday 12/05/2019
  01:30 PM` (UTC), created `Thursday 12/05/2019 08:31 AM` (New York). Meals
  (473-509, `hh:mm A` in New York): Oatmeal `Tuesday 12/03/2019` `09:30 AM`
  `300 cal` `10`; Salad `Thursday 12/05/2019` `01:15 PM` `250 cal` `10`;
  Apple `Monday 12/09/2019` `12:59 AM` `95 cal` `0` (05:59:59Z is past
  midnight in New York). Surveys (549-594): sv1 `2019-12-03` `09:00 PM` 3 2
  4 and sv2 `2019-12-06` `10:30 PM` 5 1 2.
- `wells_dailySleep.json`: the participant table with the `Add Sleep Goal`
  button (`hasAddButt` true; 1128-1132), the tabs, then:
  - Details (738-796), `Week 2 Details - 2 Sleep Sessions`. Minimum: bed
    `10:30 PM` (fs1), wake `8:00 AM`: `minTime('end')` compares with
    `earliest.endTime`, which is `undefined`, so `isBefore` compares with now
    and the last main sleep (fs2, 23:00 + 540 min) wins; `08:00`, `07:20`,
    WASO 40, `94 %`, efficiency 92. Maximum: bed `11:00 PM`, wake `6:30 AM`
    (`maxTime('end')` keeps the first, fs1); `09:00`, `08:20`, 40, `100 %`,
    93. Average: `avgTime` on UTC's wall clock, hours before noon + 1440:
    bed (1350 + 1380) / 2 = 1365, `10:45 PM`; wake (1830 + 1920) / 2 = 1875,
    less 1440 = 435, `7:15 AM`; `08:30`, `07:50`, 40, `97 %`, efficiency
    `parseInt(91.67 + 92.59) / 2` rounded, 92.
  - Sessions (680-736): fs1 `Main` `2019-12-03` `10:30 pm` `06:30 am`
    `08:00` `07:20` 40, 94, `92`; fs2 `Main` `2019-12-05` `11:00 pm` `08:00
    am` `09:00` `08:20` 40, 100, `93`; fs3 `Nap` `2019-12-05` `02:00 pm`
    `03:00 pm` `01:00` `00:45` 15, `N/A`, `75`.
  - Sleep goals (802-913), Monday to Sunday of `startDate`'s UTC iso week:
    Monday and Tuesday carry sg1 forward (`22:00 PM`, `06:00 AM`,
    `11/27/2019`: `HH:mm A` prints the 24-hour hour with a meridiem); sg2
    starts Wednesday and carries to Sunday (`22:30 PM`, `06:30 AM`,
    `12/4/2019`).
  - Charts (928-1066), one point per day (`formattedStartDate`) from a child
    read over that day: `Time In Bed` (bar, goal line of `'480'` strings) 0,
    480, 0, 540, 0, 0, 0; `Success %` (line, goal `'100'`) 0, 94, 0, 100, 0,
    0, 0; `Time Asleep` (bar, `'480'`) 0, 440, 0, 500, 0, 0, 0; each with
    frame's options object.
- `wells_<pageId>_empty.json` (W101: settings only; no coach, condition,
  Google record, goal or data): `Unknown`, `No Condition`, `No Fitbit
  credentials`, no button. Weekly: weeks 2 and 3, `No Sessions`, 0, 0, 0.
  Summary: every day `No Sessions`, `''`, `null`, `''`, 0s. Activity: goal
  -1 (`goalMinutes` with no goal), `No Activity Data` in both tables.
  Nutrition: `-1 lbs` (no `startWeight`), `No weight logged this week`,
  `null lbs` (wells' `goalWeight`), `0 cals`, `0 g`; `0 weights logged this
  week`; `No Food` with no header row; `No Survey Results`. Sleep: `No
  Sessions`, `No Fitbit Sleep Sessions Exists` (no header), `null` where the
  goals table would be (`generateDailySleepGoalsTable` returns `undefined`
  with no sleep goal), and the three charts at 0.
- `wells_weekly_screening.json` (W102: settings and a week 2 condition with
  `appGroup` 0): `Screening` and the `Start Intervention` button first
  (`wellsPageView.js` 211-213; the Randomize branch at 215 tests the same
  condition and is never reached); weeks 2 and 3 with no data.
- `wells_info.json` (W100, `seed_wells`; rendered through the port, checked
  by hand): `_generateParticipantInfo` (`wellsPageView.js` 112-121) is the
  base participant table and the base Fitbit table (no condition table:
  `generateConditionInfo` is commented out). Participant Info: `W100`, its
  id, `Chicago` (the user's `location`), `Grace Hopper`, `11/25/2019`
  (`settings.startDate` in UTC, `L`), the user's `timeCreated`, no Google or
  device id (`null`), `America/New_York`. Fitbit Details: `True (Google
  Health)`, `Dec 4th 5:00 AM`, `Google Health`, with `googleHealthLinked`.
- `wells_participants.json` (`seed_roster`, `seed_other_study`; rendered
  through the port, checked by hand): `_fetchParticipants`
  (`wellsPageData.js` 848-865) pages the study's participants (`_id`
  order) and reads each over now's iso week, Mon 2026-11-30 to Sun
  2026-12-06 (the fixed clock is Fri 12-04). `generateParticipants`
  (`wellsPageView.js` 162-188), `Select Participant`:
  - W200: `Lovelace, Ada`; week 4 (`calculateWeekNumber`: settings from Mon
    2026-11-09, three whole weeks before Mon 11-30, plus 1); the conditions
    read are weeks 4 to 5 (`UserSettings.calculateWeekNumber` of Mon 11-30
    00:00 and Sun 12-06 23:59:59.999), so the latest is week 5's appGroup
    2, `Lifestyle + Sleep Ex.`; weeks 3 (appGroup 3) and 6 (appGroup 0) lie
    just outside and do not count;
  - W201: `Unknown` (no coach), week 1 (settings from this Monday), `No
    Condition`;
  - X900 (uOfK) is absent. Each row links
    `/dashboard/participant/<couchId>/goals/list`. Paging: one page, items 1
    to 2 of 2.

  The golden is tied to the seeded window by two tests: one recomputes the
  week and the window from the seed constants and the fixed clock, checks
  W200's conditions lie inside it and the must-not-count ones just outside,
  and compares the cells; the other seeds the conditions three weeks later
  and gets `No Condition`.
- `wells_participants_empty.json` (only X900, of another study): the header
  alone (wells has no `No participants` row), one page, items 0 to 0 of 0.

## D-26 overflow: smarter (11-24)

`api/server/models/pages/smarter/` (`smarterPageController.js`,
`smarterPageData.js`, `smarterPageView.js`), frame `api` @ `59dc146`.
smarter is frame's copy of stellar with named changes (`diff -w`: 122
changed lines in the PageData, 241 in the PageView; the closest other study
changes 602 and 538), so `studies/smarter.py` subclasses `studies/slot1_b.py`'s
stellar classes. Zone and windows as for the slots: weekly `2019-12-02` to
`2019-12-15`, daily pages `2019-12-02` to `2019-12-08`. Fixture
`seed_smarter` in `test_pages_smarter.py`: M100, coach Grace Hopper,
`startWeight` 210, an active Google Health record synced an hour before the
fixed clock. UserSettings `startDate` Mon 2019-11-25 00:00. Conditions
(`appGroup`, `mealReplacements`): week 2 (0, 0), week 3 (2, 1), so the
latest condition of either window is week 3: `DPP` (`appGroup()`,
`smarterPageData.js` 148-172) with meal replacements. Fitbit records
(`FITBIT`, steps, fairly, very): fr1 Tue 12-03 (4000, 10, 5), fr2 Thu 12-05
(6500, 20, 0), fr3 Tue 12-10 (5000, 15, 10). Activities (`ACTIVITIES`, MET,
MVPA): act1 Wed 12-04 07:00 (4, 30, Walking, 3000 steps), act2 Sat 12-07
10:00 (2, 15, Yoga), act3 Tue 12-10 18:00 (3.5, 45, Running). Manual weights
(`WEIGHTS`): Tue 12-03 07:00 205.5, Fri 12-06 07:30 204, Thu 12-12 07:00
202.25. Weekly goals (`WEEKLY_GOALS`, kind 0, `startDate` = `createdAt`):
g1 Tue 12-03 09:00 (activity `"150"`, 1800 cal, 60 g fat, 90 g protein,
weight 195), g2 Wed 12-11 09:00 (`"120"`, 1700, 55, 85, 194). Foods: Oatmeal
Tue 12-03 12:30 (300.7 cal, 10 g fat, 12.5 g protein, 2 g sat fat), Salad
Thu 12-05 08:15 (250, 10.6, 8), Pasta Wed 12-11 19:00 (1000, 40, 30, 5).
Outside: fr4, act4 and the 150 weight one past the window's end (Mon 12-16,
or its 00:00), g3 one second past week 3's last UTC day (Tue 12-17
00:00:00Z); fr5 and g4, another owner's, inside the window.

- `smarter_weekly.json` (the tracer, derived by hand before the port ran).
  `_fetchWeekly` (`smarterPageData.js` 296-320) runs from `startDate`'s iso
  week `while (curDate < end)`, `end` the end of `endDate`'s iso week: rows
  Mon 12-02 to Sun 12-08 23:59:59 and Mon 12-09 to Sun 12-15 23:59:59. The
  parent reads the participant, conditions (weeks 2 to 4: w2, w3), coach and
  Fitbit record, and none of stellar's Fitbit records, activities or
  cigarettes (stellar 337-339). The participant table
  (`smarterPageView.js` 179-203, `hasStartButt` true): the latest
  condition's `appGroup` is 2, not 0, so no Start Intervention button; `M100`,
  `Hopper, Grace`, `DPP`, `True` (`c.mealReplacements ? "True" : "False"`
  with 1), the Google Health status `Data received Dec 4th 5:00 AM (Google
  Health)`. The table has no Timezone column and the page no Averages table
  (stellar's `generateAvgsTable`). Each row (`generateWeekRowFrom`,
  238-260; header `Activity Goal`, 220):
  - week: `calculateWeekNumber` (181-188), `floor((rowStart -
    settings.startDate) / 1 week) + 1`: 2, then 3;
  - `dateRange()`: `12/2/2019 - 12/8/2019`, `12/9/2019 - 12/15/2019`;
  - weight delta (140-142): `(latestWeight.weight - startWeight).toFixed(4)`;
    the row's weights are the base `fetchWeights` (latest per day): week 2
    205.5 and 204, `(204 - 210)` = `-6.0000`; week 3 202.25, `-7.7500`;
  - MVPA (`pageData.js` 206-223): Fitbit fairly + very plus the MET >= 3
    activities: week 2 15 + 20 + 30 = 65 (Yoga, MET 2, not counted); week 3
    25 + 45 = 70;
  - Activity Goal (`goalMinutes`, `pageData.js` 241-247): `parseInt` of the
    latest goal's `activity`. `fetchWeeklyGoals` (507-513) reads kind 0 over
    the row's UTC days, `startDate.clone().utc().startOf('day')` to
    `endDate.clone().utc().endOf('day')`: week 2 Mon 12-02 00:00:00Z to Mon
    12-09 23:59:59Z holds g1 (Tue 12-03 15:00Z), so 150; week 3 Mon 12-09
    00:00:00Z to Mon 12-16 23:59:59Z holds g2, so 120;
  - % Goal Met (252-257): `((actual / goal) * 100).toFixed(0) + " %"`: 65 /
    150 is 43.3, `43 %`; 70 / 120 is 58.3, `58 %`;
  - Steps (`fitbitSteps`, `pageData.js` 183-189): 4000 + 6500 = 10500, then
    5000;
  - each row links `/pages/dailySummary?owner=<pid>&startDate=...&endDate=...`.

  The golden is tied to the seeded window by two tests: one recomputes each
  row's delta, MVPA, goal, percentage and steps from the seed constants
  (without the port), checks every one is non-zero and equal to the golden,
  and that the must-not-count rows sit exactly one past the window or belong
  to another owner; the other seeds the same rows two weeks later and gets
  `NaN`, 0, -1, `-`, 0 in both rows.

The other goldens were rendered through the port with a temporary test (not
committed) and then checked by hand against the frame lines below.

- `smarter_weekly_empty.json`: M101 (`seed_smarter_empty`, settings only).
  No condition, so the participant table (179-203) prints `No Condition`
  (`appGroup()`, `c === null`) and `mr` stays `""`; no button. Each row: no
  weights, so `(undefined - undefined).toFixed(4)` is `NaN`; MVPA 0; no goal,
  so `goalMinutes` is -1 and `percentGoalComplete` (252-257) `-`; steps 0.
- `smarter_weekly_runin.json`: M102 (`seed_smarter_runin`), a week 2
  condition with `appGroup` 0 and no meal replacements: the Start
  Intervention button (`hasStartButt && c.appGroup === 0`, 187-189), `Run
  In`, `False`. The rows are as for the empty body.
- `smarter_dailySummary.json` (`_fetchDailySummary`, 359-378; rows
  `_fetchDailySummaryRow`, 386-397, one per day of `datesByDay`, each
  `startOf('day')` to `endOf('day')`): the participant table with Google
  Health status, the three tabs (`DailyControl`, 551-571), then `Week 2 - Day by Day
  Summary` (264-294): per day the latest weight (`null` with none, from the
  `undefined` property), `totalcalories`, `totalsatfat g`, `totalfat g`,
  `totalProtein g` (each `parseInt` of the sum), `totalMVPAMinutes` and
  `fitbitSteps`. 12/3: 205.5, Oatmeal 300 / 2 / 10 / 12, fr1 15 MVPA and
  4000 steps; 12/4: act1 30 MVPA, steps from Fitbit only so 0; 12/5: Salad
  250 / 0 / 10 / 8, fr2 20 and 6500; 12/6: 204; 12/7: Yoga is MET 2, so 0.
- `smarter_dailyActivity.json` (`_fetchDailyActivity`, 404-427): `Week 2
  Activity Summary` (298-318): Fitbit 15 + 20 = 35, manual 30 (MET >= 3),
  total 65, goal 150 (g1), `43 %`; `Week 2 Activity Details` (323-362), the
  combined activity in date order: `Fitbit` rows print `fitbitDate`, steps
  and the record's `mvpaMinutes` (`null`, the property is not on the record)
  and `-`; `Manual` rows print `Moment.unix(date).format('YYYY-MM-DD')`,
  steps (`null` for Yoga), `mvpa` (15 for Yoga, the raw value) and the name.
- `smarter_dailyNutrition.json` (`_fetchDailyNutrition`, 441-462; no
  `fetchFitbit`, so `No Fitbit credentials`): `Week 2 Details` with only `Cal
  Goal` and `Fat Goal` (369-382): `1800 cals`, `60 g`; `Week 2 Meals by Day`
  (387-426), six columns, `dddd L` and `hh:mm a` in the process zone,
  `parseInt` of calories, fat and protein; the weight details (430-464):
  start 210, latest 204, change -6, goal 195, 9 to go; the weights logged
  table (466-500): two manual weights, `dddd L hh:mm a`.
- `smarter_dailyNutrition_tz.json`: the same seed for a participant with
  `tz` `Asia/Tokyo`: the meal and weight times print in that zone (405-413,
  483-489): Oatmeal Tue 12:30 CST is `Wednesday 12/04/2019 03:30 am`; the
  reads keep the process zone's window.
- `smarter_dailySummary_empty.json`, `smarter_dailyActivity_empty.json`,
  `smarter_dailyNutrition_empty.json`: M101. Seven zero rows; a 0 / 0 / 0 /
  -1 / `-` summary and the four-cell `No Activity Data` row (335-337);
  `0 cals`, `0 g`, the six-cell `No Food` row (391-393), `-1 lbs` start,
  `No weights this week`, `0 lbs` goal and the one-cell `No weights Logged
  this week` row.
- `smarter_info.json` (`_fetchInfo`, 322-331): the base participant info
  table; `Participant Current Conditions` (100-123): `fetchConditions` reads
  the weeks of the default window (now's iso week, week 367 for a 2019
  start), which holds none of M100's conditions, so `No Condition`; the
  meal replacements cell is the literal `"True"` (frame prints it whatever
  the condition holds; `test_smarter_info_meal_replacements_is_always_true`
  pins it). Then the base Fitbit details.
- `smarter_participants.json` (`_fetchParticipants`, 263-278; rows
  `_fetchParticipantRow`, 280-289, each `Moment().startOf('isoWeek')` to
  `endOf('isoWeek')`; table `generateParticipants`, 132-162). Fixture
  `seed_roster`: M200, coach Ada Lovelace, settings from Mon 2026-11-09;
  Fitbit records rf1 Mon 11-30 (3000, 10, 5) and rf2 Sun 12-06 (2000, 5, 5);
  activities ra1 Wed 12-02 07:00 (MET 4, 20) and ra2 at the week's last
  second (MET 3, 10). Outside: rf3 Sun 11-29 and rf4 Mon 12-07, ra3 one
  second before the week and ra4 one second after it. M201: no coach,
  settings from Mon 11-30. `seed_other_study`: X900 in uOfK with a record in
  the week, never listed (T-11-73). Rows: `M200`, `Lovelace, Ada`, week
  `floor((11-30 - 11-09) / 1 week) + 1` = 4, MVPA 15 + 10 + 20 + 10 = 55,
  steps 5000, `No Fitbit credentials`, linking
  `/dashboard/participant/<pid>/goals/list`; `M201`, `Unknown`, 1, 0, 0.
  smarter never sets `pages` or `items`, so both Paging items carry only
  their type. Two tests tie it to the window as for the weekly golden: one
  recomputes week, MVPA and steps from the constants and checks the outside
  rows sit one day or one second past either edge; the other moves M200's
  rows two weeks later and gets 4, 0, 0.
- `smarter_participants_empty.json`: only X900 seeded: the header alone and
  the two Paging items.

## D-26 overflow: optin (11-24)

`api/server/models/pages/optin/` (`opPageController.js`, `opPageData.js`,
`opPageView.js`), frame `api` @ `59dc146`, keyed by `STUDY_SPECIFIC.mPower2Id`
(`pageController.js` 27-80: `/studyID/optin`, `config.js` 119). optin is
frame's copy of evo with named changes (`diff -w`: 190 changed lines in the
PageData, 126 in the PageView), so `studies/optin.py` subclasses
`studies/slot1_a.py`'s evo classes. Zone and windows as for evo: weekly
`2019-12-02` to `2019-12-15`, daily pages `2019-12-02` to `2019-12-08`.
`UserSettings.calculateWeekNumber` (`user-settings.js` 64-78) rounds, so a
Sunday-ending window reaches the next week: the weekly parent reads weeks 2
to 4, its rows weeks 2-3 and 3-4, a daily week weeks 2-3.

Fixture `seed_optin` in `test_pages_optin.py`: O100, `startWeight` 200,
UserSettings `startDate` Mon 2019-11-25 00:00. Conditions (`CONDITIONS`:
week, `appGroup`, coaching, meal replacements, messages, weight delta): w2
(1, 1, 0, 2, -1.5), w3 (3, 0, 1, 1, -2.25), w4 (1, 1, 1, 0, 0.5). Foods
(`FOODS`): Oatmeal Tue 12-03 12:30 (500.4 cal, 20 g fat), Salad Thu 12-05
08:15 (250, 10.6), Pasta Wed 12-11 19:00 (1000, 40). Fitbit records
(`FITBIT`, steps, fairly, very): fr1 Tue 12-03 (4000, 10, 5), fr2 Thu 12-05
(6500, 20, 0), fr3 Tue 12-10 (5000, 15, 10). Activities (`ACTIVITIES`, MET,
MVPA): act1 Wed 12-04 07:00 (4, 30, Walking, 3000 steps), act2 Sat 12-07
10:00 (2, 15, Yoga), act3 Tue 12-10 18:00 (3.5, 45, Running). Weights: w1 a
manual 198.4 Tue 12-03 07:00, w2 an Aria FitbitWeight of 89.5 kg Fri 12-06
07:30 (read as `89.5 * 2.2046` = 197.3117), w3 a manual 196 Thu 12-12. Goals
(the base `fetchGoals`, `pageData.js` 691-698, `Goal.fetchObjectForParticipant`
over the unix window): g1 Mon 12-02 09:00 (1500 cal, 50 g fat, weight 190,
activity `"150"`), g2 Wed 12-11 09:00 (1400, 45, 188, `"160"`). Outside: the
week 5 condition (past every window's last week), a food, fr4, act4 and a
weight one past the window's end (Mon 12-16, or its 00:00); a food and fr5,
another owner's, inside the window.

- `optin_weekly.json` (the tracer, derived by hand before the port ran).
  `_fetchWeekly` (`opPageData.js` 301-321) runs from `startDate`'s iso week
  `while (curDate < end)`, `end` the end of `endDate`'s iso week: rows Mon
  12-02 to Sun 12-08 23:59:59 and Mon 12-09 to Sun 12-15 23:59:59, each
  `_fetchWeekRow` (361-371). The parent reads the participant and the
  conditions (weeks 2 to 4); the participant table (339-352) prints `O100`
  and `condition` (58-74) of the last, w4: `App 1`; group 1, so no Start
  Intervention button. Each row (`generateWeekRowFrom`, 406-425):
  - week: the first condition's `week` (42-51; the base's text): 2, then 3;
  - `dateRange()`: `12/2/2019 - 12/8/2019`, `12/9/2019 - 12/15/2019`;
  - calories and fat (30-36, 93-99), `parseInt` of the sums: week 2
    500.4 + 250 = 750 and 20 + 10.6 = 30; week 3 1000 and 40;
  - weight delta (177-183): the first condition's, w2 -1.5, then w3 -2.25;
  - PA minutes: `totalMVPAMinutes` (`pageData.js` 206-223; evo prints the
    manual minutes): week 2 15 + 20 + 30 = 65 (Yoga, MET 2, not counted);
    week 3 25 + 45 = 70;
  - coach, MR., messages: the last condition's (138-171): w3 (0, 1, 1), then
    w4 (1, 1, 0);
  - each row links `/pages/dailySummary?owner=<pid>&startDate=...&endDate=...`.

  The golden is tied to the seeded window by two tests: one recomputes each
  row's calories, fat and PA minutes from the seed constants (without the
  port), checks each is non-zero and equal to the golden, that the condition
  cells are each row's weeks, and that the must-not-count rows sit exactly
  one past the window or belong to another owner; the other seeds the same
  foods, records and activities two weeks later and gets 0, 0, 0 in both
  rows.

The other goldens were rendered through the port with a temporary test (not
committed) and then checked by hand against the frame lines below.

- `optin_weekly_empty.json`: O101 (`seed_optin_empty`, settings only). No
  condition: `condition` is `Unknown` and `group` 0, so the Start
  Intervention button (341-343); each row's week is `no condition`, the
  totals 0, the weight delta 0 and coach, MR. and messages `-`.
- `optin_dailySummary.json` (`_fetchDailySummary`, 274-296; per day of
  `datesByDay`, `Moment(day).startOf('day')` to `endOf('day')`, a nutrition
  row reading weights and foods, 350-355, and an activity row reading
  Fitbit records and activities, 343-348): the parent's conditions are w2
  and w3, so `Failed Run In 3`, group 3, and the goals table (245-273): 200,
  190, 1500, 50, `parseInt('150')`, then w3's 0, 1, 1, titled with `week`
  2. The nutrition table (279-303): `formattedStartDate` (105-107), the
  day's last weight (`weight`, 113-119; 0 with none),
  `weightType` (125-131; the readers set `Manual` or `Aria`, `-` with none),
  calories and `fat + ' g'`: 12/3 198.4 `Manual` 500 `20 g`; 12/5 250 `10
  g`; 12/6 197.3117 `Aria`. The activity table (309-332): total, then
  frame's Fitbit minutes under `Manual Mins` and the manual minutes under
  `Fitbit Mins` (kept), then Fitbit steps: 12/3 15, 15, 0, 4000; 12/4 30, 0,
  30, 0; 12/5 20, 20, 0, 6500; Yoga (MET 2) adds nothing on 12/7.
- `optin_dailySummary_runin.json`: O102 (`seed_optin_runin`), a week 2
  condition with `appGroup` 0: `Run In 0`, group 0, so no goals table
  (56-81); seven zero rows in each table.
- `optin_dailyNutrition.json` (`_fetchDailyNutrition`, 249-269): the details
  table (106-125, no Starting Weight): `190 lbs`; `latestWeight` is the
  weight object, so both differences are `NaN lbs`; `1500 cals`, `50 g`. The
  meals table (130-157), no participant zone, `dddd L` and `hh:mm a`: two
  rows, `parseInt` of calories and fat. The three charts (172-194; evo's
  text): goal lines of `fetchGoalFor` (1500, 50, 190), one point per day
  labelled `ddd`, calories 500 and 250 averaging `parseInt(750 / 7)` = 107,
  fat 20 and 10 averaging 4, and the weight chart `Current Weight -
  197.3117` with 198.4 on Tuesday and 197.3117 on Friday.
- `optin_dailyActivity.json` (`_fetchDailyActivity`, 223-244): the details
  table (200-239) over `combinedActivity` (`pageData.js` 109-131) by date:
  a Fitbit row is four cells (`fitbitDate`, steps, `Fitbit`, and
  `mvpaMinutes`, which the spread drops, so `null`); a manual row five
  (`YYYY-MM-DD`, steps, `Manual`, `mvpa`, `paName`): Yoga's steps are
  `null`. Titled `Week 2 Details (12/2/2019 - 12/8/2019)`.
- `optin_dailySummary_empty.json`, `optin_dailyNutrition_empty.json`,
  `optin_dailyActivity_empty.json`: O101. `week` is `no condition` in every
  title; group 0, so no goals table; zero rows. Nutrition: no goal and no
  start weight, so `0 lbs`, `-1 - -1` = `0 lbs`, `-1 - 0` = `-1 lbs`, `0
  cals`, `0 g`; the six-cell `No Food` row; charts of zeros with
  `Current Weight - 0`. Activity: the four-cell `No Activity Data` row.
