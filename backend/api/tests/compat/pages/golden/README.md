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
