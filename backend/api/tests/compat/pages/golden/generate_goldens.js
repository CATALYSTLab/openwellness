'use strict'
/*
 * Golden bodies for /api/pages, from frame's own classes (11-12).
 *
 * Usage (from the opserver checkout, frame `api` at 59dc146, Node >= 18):
 *
 *   node openwellness/backend/api/tests/compat/pages/golden/generate_goldens.js \
 *     api openwellness/backend/api/tests/compat/pages/golden
 *
 * No npm install: frame's node_modules are not needed. Every module a
 * pages file requires from outside `server/models/pages/` (mongoose, moment,
 * config, the Couchbase models) is replaced by an inert stub, so only
 * frame's own pages code runs. That is exact for what is generated here:
 * the base PageController/PageData/PageView never call a stubbed module on
 * these paths, the components and Link require nothing outside the
 * directory, and the PageView helpers chosen here never call Moment.
 * `PageController.forStudy` compares the study id with a stubbed
 * Config.get(...) value, which no string equals, so it returns the base
 * controller: frame's answer for a study with no controller.
 */
const fs = require('fs')
const path = require('path')
const Module = require('module')

const [apiDir, outDir] = process.argv.slice(2)
if (!apiDir || !outDir) {
  console.error('usage: generate_goldens.js <frame api dir> <golden dir>')
  process.exit(2)
}
const pagesDir = path.resolve(apiDir, 'server/models/pages')

function stub () {
  const fn = function () { return proxy }
  const proxy = new Proxy(fn, {
    get: (_t, key) => (key === Symbol.toPrimitive ? () => '[stub]' : proxy),
    apply: () => proxy,
    construct: () => proxy
  })
  return proxy
}

const realLoad = Module._load
Module._load = function (request, parent, isMain) {
  let resolved = null
  try {
    resolved = Module._resolveFilename(request, parent, isMain)
  } catch (_) {
    resolved = null
  }
  if (resolved && resolved.startsWith(pagesDir + path.sep)) {
    return realLoad.apply(this, arguments)
  }
  return stub()
}

const PageController = require(path.join(pagesDir, 'pageController.js'))
const Link = require(path.join(pagesDir, 'link.js'))
const C = (name) => require(path.join(pagesDir, 'components', name + '.js'))
const PageView = require(path.join(pagesDir, 'pageView.js'))

const write = (name, value) => {
  fs.writeFileSync(path.join(outDir, name), JSON.stringify(value, null, 2) + '\n')
  console.log('wrote ' + name)
}

async function main () {
  // 1. Base pages: every page id coachapp requested in production
  //    (11-LIVE-EVIDENCE.md E3), for a study with no controller.
  const pageIds = [
    'participants', 'weekly', 'dailySummary', 'dailyActivity', 'dailyNutrition',
    'dailySleep', 'info', 'dailyStress', 'ecoach', 'notifications',
    'dailySmoking', 'dailyBuddy', 'dailyMind', 'dailyPamind'
  ]
  const studyId = '5f0000000000000000000001'
  for (const pageId of pageIds) {
    const controller = PageController.forStudy(studyId)
    if (controller.constructor !== PageController) throw new Error('not the base controller')
    const input = { studyId, sort: '_id', order: 1, limit: 20, page: 1, excludeInactive: false }
    write('base_' + pageId + '.json', await controller.pageFor(input, pageId))
  }
  write('pages_links_base.json', PageController.forStudy(studyId).pages())

  // 2. Components and Link, as a study PageView builds them.
  const Table = C('table')
  const TableHeader = C('tableHeader')
  const TableRow = C('tableRow')
  const Button = C('button')
  const Chart = C('chart')
  const ChartData = C('chartData')
  const ChartGoalLine = C('chartGoalLine')
  const ChartOptions = C('chartOptions')
  const ChartSubtitle = C('chartSubtitle')
  const TabbedControl = C('tabbedControl')
  const Paging = C('paging')
  const link = new Link('participant', 'GET', '/api/pages/info?owner=abc', ['application/json'])
  const components = {
    table: new Table('Participants', [
      new TableHeader(['Name', 'Steps', 'Zero', 'Empty']),
      new TableRow(['P1', 0, '', null], [link]),
      new TableRow([], null)
    ], [link]).generateDisplayed(),
    tableNoTitle: new Table('', null, null).generateDisplayed(),
    button: new Button('Open', [link]).generateDisplayed(),
    chart: new Chart('Steps', [
      new ChartData('Mon', [1, 2]),
      new ChartGoalLine('Goal', [10000]),
      new ChartOptions('axis', { min: 0, max: 10 }),
      new ChartSubtitle('Weekly'),
      0,
      null
    ], Chart.types.bar).generateDisplayed(),
    chartEmpty: new Chart().generateDisplayed(),
    goalLineDefault: new ChartGoalLine().generateDisplayed(),
    tabbedControl: new TabbedControl('Week', [link]).generateDisplayed(),
    paging: new Paging({ current: 1, total: 3 }, Paging.types.pages).generateDisplayed(),
    pagingItems: new Paging([1, 2], Paging.types.items).generateDisplayed(),
    linkDefault: new Link().generateDisplayed(),
    types: {
      component: C('component').types,
      chart: Chart.types,
      paging: Paging.types
    }
  }
  write('components.json', components)

  // 3. PageView helpers that never call Moment.
  const fitbitCases = {
    noCredentials: { isFitbitValid: 'No Fitbit credentials', fitbit: undefined },
    googleValid: {
      isFitbitValid: null,
      fitbit: { provider: 'googleHealth', devices: [], googleHealthReason: null },
      googleDataReceived: 'Dec 1st 3:04 PM'
    },
    googleNeverReceived: {
      isFitbitValid: null,
      fitbit: { provider: 'googleHealth', devices: [], googleHealthReason: null },
      googleDataReceived: null
    },
    googleStale: {
      isFitbitValid: 'Google Health sync stale',
      fitbit: { provider: 'googleHealth', devices: [], googleHealthReason: 'Google Health sync stale' },
      googleDataReceived: 'Nov 2nd 9:00 AM'
    },
    unavailable: {
      isFitbitValid: 'Fitbit status unavailable (read error)',
      fitbit: { devices: [], missingScopes: '', googleHealthReason: 'Fitbit status unavailable (read error)' }
    },
    legacyWithDevice: {
      isFitbitValid: null,
      fitbit: {
        subscriptionId: 'sub-1',
        devices: [{ deviceVersion: 'Inspire HR', type: 'TRACKER', lastSyncTime: '2022-02-13T23:40:47.000', battery: 'Empty', batteryLevel: 6 }]
      }
    },
    legacyMissingScopes: {
      isFitbitValid: 'Missing Fitbit scopes: SLEEP=READ',
      fitbit: { devices: { error: { status: 401 } } }
    }
  }
  const fitbitInfo = {}
  for (const [name, data] of Object.entries(fitbitCases)) {
    fitbitInfo[name] = new PageView(data).generateFitbitInfo()
  }
  write('page_view_fitbit_info.json', fitbitInfo)
  write('page_view_device_details.json', new PageView({}).generateDeviceDetails())

  // 4. FTMB (11-13): the parts of ftmbDatum.js, ftmbDaily.js, ftmbWeekly.js
  //    and ftmbParticipantList.js that never call Moment or a model. The
  //    constructor's Moment(...) and new CouchbaseAdmin() return stubs no
  //    path below reads; the fetched objects are set directly.
  const FTMBDaily = require(path.join(pagesDir, 'ftmbDaily.js'))
  const FTMBWeekly = require(path.join(pagesDir, 'ftmbWeekly.js'))
  const FTMBParticipantList = require(path.join(pagesDir, 'ftmbParticipantList.js'))
  const U = '<undefined>'
  const show = (v) => (v === undefined ? U : v)

  // goalTypeOn over every symptom rating and goal type, met or not.
  const daily = new FTMBDaily('owner', -1, null, null)
  const goalTypes = []
  for (const met of [true, false, 1, 0, '', U]) {
    for (const rating of [1, 2, 3, 4, 5, 6, 0, '3', null, U]) {
      for (const goalType of [1, 2, 3, 4, 5, '1', null, U]) {
        const survey = {}
        if (met !== U) survey.goalWasMet = met
        if (rating !== U) survey.symptomRating = rating
        if (goalType !== U) survey.goalType = goalType
        daily.surveyResults = { '2019-12-02': survey }
        goalTypes.push([met, rating, goalType, show(daily.goalTypeOn('2019-12-02'))])
      }
    }
  }
  daily.surveyResults = {}
  goalTypes.push(['<no survey>', U, U, show(daily.goalTypeOn('2019-12-02'))])
  write('ftmb_goal_types.json', goalTypes)

  // The Moment-free getters and accessors over fixed fetched objects.
  const datasets = {
    empty: { fitbitRecords: {}, activities: {}, surveyResults: {}, goals: {} },
    numbers: {
      fitbitRecords: {
        '2019-12-02': { steps: 4000, mvpa: 20 },
        '2019-12-06': { steps: 1849, mvpa: 15 },
        '2019-12-07': { steps: 2500, mvpa: 30 }
      },
      activities: { '2019-12-06': { steps: 800, mvpa: 15 }, '2019-12-08': { steps: 700, mvpa: 12 } },
      surveyResults: {
        '2019-12-02': { symptomRating: 3, calculatedSteps: 1849 },
        '2019-12-04': { symptomRating: 4, calculatedSteps: 1700 },
        '2019-12-07': { symptomRating: 2, calculatedSteps: 3210 }
      },
      goals: { '2019-12-02': { steps: 1664 }, '2019-12-04': { steps: 0 } }
    },
    roundingAndGaps: {
      fitbitRecords: { a: { steps: 1, mvpa: 1 }, b: { steps: 2 }, c: null },
      activities: { a: { steps: 0.125, mvpa: 2 } },
      surveyResults: { a: { symptomRating: 1 }, b: { symptomRating: 2 }, c: {} },
      goals: { a: { steps: 3 } }
    },
    strings: {
      fitbitRecords: { a: { steps: '10', mvpa: '5' } },
      activities: { a: { steps: 2, mvpa: 1 } },
      surveyResults: { a: { symptomRating: '4' } },
      goals: {}
    }
  }
  const getters = {}
  for (const [name, data] of Object.entries(datasets)) {
    const datum = new FTMBWeekly('owner', 3, null, null)
    Object.assign(datum, data)
    const perDate = {}
    for (const d of ['2019-12-02', '2019-12-04', '2019-12-06', '2019-12-08', 'a', 'b', 'c']) {
      perDate[d] = [
        datum.isSelfSelected(d),
        show(datum.fitbitStepsOn(d)),
        show(datum.manualStepsOn(d)),
        show(datum.totalStepsOn(d)),
        show(datum.stepsBasedOn(d)),
        show(datum.stepsGoalOn(d)),
        show(datum.symptomRatingOn(d))
      ]
    }
    getters[name] = {
      mvpa: show(datum.mvpa),
      fitbitSteps: show(datum.fitbitSteps),
      manualSteps: show(datum.manualSteps),
      totalSteps: show(datum.totalSteps),
      averageDailySteps: show(datum.averageDailySteps),
      averageSymptomRating: show(datum.averageSymptomRating),
      numSurveys: datum.numSurveys,
      perDate
    }
  }
  write('ftmb_getters.json', getters)

  // FTMBParticipantList.generateDisplayed and every generateHeader.
  const groups = {
    named: { info: { groupname: 'Walkers' } },
    unnamed: { info: { groupname: 7 } },
    noInfo: {},
    none: null
  }
  const participantList = {}
  for (const [name, group] of Object.entries(groups)) {
    const datum = new FTMBParticipantList('owner', null, null)
    Object.assign(datum, datasets.numbers)
    datum.participantGroup = group
    participantList[name] = datum.generateDisplayed()
  }
  write('ftmb_participant_list.json', {
    rows: participantList,
    headers: {
      daily: FTMBDaily.generateHeader(),
      weekly: FTMBWeekly.generateHeader(),
      participantList: FTMBParticipantList.generateHeader()
    }
  })

  // 5. D-26 slot 1 (11-14): evo and stellar. pages() for each controller
  //    (its PageData constructor's Moment(...) returns a stub pages() never
  //    reads), and the Moment-free getters over fixed fetched objects set
  //    directly on a PageData. JSON.stringify drops undefined values and
  //    writes NaN and Infinity as null.
  const EVPageController = require(path.join(pagesDir, 'evo', 'evPageController.js'))
  const EVPageData = require(path.join(pagesDir, 'evo', 'evPageData.js'))
  const StellarPageController = require(path.join(pagesDir, 'stellar', 'stellarPageController.js'))
  const StellarPageData = require(path.join(pagesDir, 'stellar', 'stellarPageData.js'))
  write('pages_links_evo.json', new EVPageController(studyId).pages())
  write('pages_links_stellar.json', new StellarPageController(studyId).pages())

  const evCases = {
    empty: { conditions: [], foods: [], weights: [] },
    runIn: {
      conditions: [{ week: 2, appGroup: 0, coaching: 0, mealReplacements: 0, notificationGroup: 1, weightDelta: -1.5 }],
      foods: [{ calories: 500.4, fat: 20 }, { calories: 250, fat: 10.6 }],
      weights: [{ weight: 180.2 }, { weight: 179.6 }]
    },
    app: {
      conditions: [{ week: 2, appGroup: 3, weightDelta: 2 }, { week: 3, appGroup: 1, coaching: 1, mealReplacements: 1, notificationGroup: 2 }],
      foods: [{ calories: '12', fat: 1 }],
      weights: []
    },
    unknown: {
      conditions: [{ week: 4, appGroup: 2 }, { week: 5, appGroup: 9 }],
      foods: [{ name: 'no numbers' }],
      weights: [{}]
    },
    noGroup: { conditions: [{ week: 6, appGroup: '1' }], foods: [], weights: [{ weight: 0 }] }
  }
  const evGetters = {}
  for (const [name, fetched] of Object.entries(evCases)) {
    const d = new EVPageData({})
    Object.assign(d, fetched)
    evGetters[name] = {
      calories: d.calories,
      fat: d.fat,
      condition: d.condition,
      group: d.group,
      weight: d.weight,
      coaching: d.coaching,
      mealReplacements: d.mealReplacements,
      notificationGroup: d.notificationGroup,
      weightDelta: d.weightDelta
    }
  }
  write('evo_getters.json', evGetters)

  const stellarCases = {
    empty: { conditions: [], foods: [], weights: [], goals: [], fitbitRecords: [], activities: [] },
    full: {
      conditions: [{ week: 1 }, { week: 2, activity: 'High', obesity: 0, smoking: 'Quitting' }],
      foods: [{ calories: 300.7, fat: 10, protein: 20.5, satFat: 3 }, { calories: 200, fat: 5.5, protein: 0, satFat: 0 }],
      weights: [{ weight: 182.4 }, { weight: 180.1 }],
      participant: { startWeight: 175 },
      goals: [{ activity: '60' }, { activity: '150' }],
      fitbitRecords: [{ fairlyActiveMinutes: 10, veryActiveMinutes: 5, steps: 4000 }],
      activities: [{ met: 4, mvpa: 20, steps: 100 }, { met: 2, mvpa: 30 }],
      fitbit: { provider: 'googleHealth', googleHealthReason: 'Google Health sync stale', missingScopes: '', devices: [] }
    },
    zeroGoal: {
      conditions: [{ week: 3, activity: 'Low' }],
      foods: [{ calories: '5', fat: 1, protein: 2, satFat: 1 }],
      weights: [],
      participant: { startWeight: 0 },
      goals: [{ activity: '0' }],
      fitbitRecords: [],
      activities: [{ met: 3, mvpa: 12 }],
      fitbit: { devices: [], missingScopes: [] }
    },
    nullCondition: {
      conditions: [null],
      foods: [{}],
      weights: [{ weight: 'x' }],
      participant: null,
      goals: [{}],
      fitbitRecords: [{ fairlyActiveMinutes: 1, veryActiveMinutes: 1 }],
      activities: [],
      fitbit: { provider: 'googleHealth', missingScopes: '', devices: [], lastSyncAt: null }
    }
  }
  const stellarGetters = {}
  for (const [name, fetched] of Object.entries(stellarCases)) {
    const d = new StellarPageData({})
    Object.assign(d, fetched)
    stellarGetters[name] = {
      totalcalories: d.totalcalories,
      totalfat: d.totalfat,
      totalProtein: d.totalProtein,
      totalsatfat: d.totalsatfat,
      weight: d.weight,
      weightDelta: d.weightDelta,
      conditionPA: d.condition('PA'),
      conditionOB: d.condition('OB'),
      conditionSM: d.condition('SM'),
      conditionOther: d.condition('X'),
      percentGoalComplete: d.percentGoalComplete,
      fitbitStatus: d.fitbitStatus,
      goalFor: d.fetchGoalFor('calories'),
      smokingIntention: [0, 1, 2, 3, '1'].map((t) => d.smokingIntention(t))
    }
  }
  write('stellar_getters.json', stellarGetters)

  // 6. D-26 slot 2 (11-15): fitToThriveMind and myActivity. pages() for
  //    each controller and the Moment-free getters over fixed fetched
  //    objects, as section 5 does. A getter that throws records the error's
  //    class name.
  const FttmPageController = require(path.join(pagesDir, 'fitToThriveMind', 'fitToThriveMindPageController.js'))
  const FttmPageData = require(path.join(pagesDir, 'fitToThriveMind', 'fitToThriveMindPageData.js'))
  const MAPageController = require(path.join(pagesDir, 'myActivity', 'maPageController.js'))
  const MAPageData = require(path.join(pagesDir, 'myActivity', 'maPageData.js'))
  write('pages_links_fitToThriveMind.json', new FttmPageController(studyId).pages())
  write('pages_links_myActivity.json', new MAPageController(studyId).pages())

  const attempt = (f) => {
    try {
      return f()
    } catch (err) {
      return { error: err.constructor.name }
    }
  }
  const heart = (fatBurn, cardio, peak, zone) => ({
    spring: { fatBurn: { zoneMinutes: fatBurn }, cardio: { zoneMinutes: cardio }, peak: { zoneMinutes: peak }, zoneMinutes: zone }
  })
  const fttmCases = {
    empty: {
      conditions: [], fitbitHeartRecords: [], weights: [], goals: {},
      lastWeeksfitbitRecords: [], lastWeeksfitbitHeartRecords: []
    },
    full: {
      conditions: [
        { spring: { buddy: 0, eCoach: 0, mind: false, paMind: true, wave: 3 }, weightDelta: 1.5 },
        { spring: { buddy: 'pg-b', eCoach: 'pg-e', mind: true, paMind: false, wave: 2 } }
      ],
      fitbitHeartRecords: [heart(20, 10, 5, 40), heart(15, 0, 0, 15)],
      buddy: { fitbitHeartRecords: [heart(25, 8, 2, 35)] },
      weights: [{ weight: 182.5 }, { weight: 180 }],
      goals: { '2019-12-02': { activity: '150' } },
      lastWeeksfitbitRecords: [{ steps: 100 }, { steps: 250 }],
      lastWeeksfitbitHeartRecords: [{ spring: { zoneMinutes: 7 } }, { spring: { zoneMinutes: 3 } }],
      latestPost: []
    },
    noSpring: {
      conditions: [{ id: 'cond-1' }],
      fitbitHeartRecords: null,
      weights: [{}],
      goals: { a: { activity: '0' } },
      lastWeeksfitbitRecords: null,
      lastWeeksfitbitHeartRecords: null
    },
    nullSpring: {
      conditions: [{ spring: null }],
      fitbitHeartRecords: [heart('5', 1, 1, '2')],
      weights: [],
      goals: {},
      lastWeeksfitbitRecords: [{ steps: '9' }],
      lastWeeksfitbitHeartRecords: [{ spring: {} }]
    }
  }
  const fttmGetters = {}
  for (const [name, fetched] of Object.entries(fttmCases)) {
    const d = new FttmPageData({})
    Object.assign(d, fetched)
    fttmGetters[name] = {
      latestCondition: attempt(() => d.latestCondition),
      conditionBuddy: attempt(() => d.condition('Buddy')),
      conditionECoach: attempt(() => d.condition('eCoach')),
      conditionMind: attempt(() => d.condition('Mind')),
      conditionPAMind: attempt(() => d.condition('PAMind')),
      conditionOther: attempt(() => d.condition('X')),
      shortCondition: attempt(() => d.shortCondition),
      wave: attempt(() => d.wave),
      buddygroup: attempt(() => d.buddygroup),
      ecoachgroup: attempt(() => d.ecoachgroup),
      hrModerate: attempt(() => d.fetchfitbitHRmins('moderate')),
      hrVigorous: attempt(() => d.fetchfitbitHRmins('vigorous')),
      hrMvpa: attempt(() => d.fetchfitbitHRmins('mvpa')),
      hrOther: attempt(() => d.fetchfitbitHRmins('steps')),
      buddyHrMvpa: attempt(() => d.fetchfitbitHRmins('mvpa', 'buddy')),
      weight: attempt(() => d.weight),
      weightDelta: attempt(() => d.weightDelta),
      lastWeeksfitbitSteps: attempt(() => d.lastWeeksfitbitSteps),
      lastWeeksHRmins: attempt(() => d.fetchLastWeeksfitbitHRmins),
      percentGoalComplete: attempt(() => d.percentGoalComplete),
      goalFor: attempt(() => d.fetchGoalFor('steps')),
      lastMessageTs: attempt(() => d.lastMessageTs),
      weekNumber: attempt(() => d.calculateWeekNumber()),
      convoHasUnread: ['conv-1', 'size', 'get'].map((id) => attempt(() => d.convoHasUnread(id)))
    }
  }
  write('fitToThriveMind_getters.json', fttmGetters)

  const maCases = {
    empty: { conditions: [], fitbitRecords: [], goals: [] },
    full: {
      conditions: [
        { week: 2, wave: 1, randomization: 1, randomizationWeek: 4 },
        { week: 3, randomization: 2, randomizationWeek: 5 }
      ],
      participant: { isDropped: true },
      user: { location: 'Evanston' },
      fitbitRecords: [{ fairlyActiveMinutes: 10, veryActiveMinutes: 5 }],
      goals: [{ activity: '60' }, { activity: '30' }]
    },
    responder: {
      conditions: [{ wave: 0, randomization: 0, randomizationWeek: 0 }],
      participant: { isDropped: false },
      user: {},
      fitbitRecords: [],
      goals: [{ activity: '0' }]
    },
    strings: {
      conditions: [{ randomization: '1', wave: '2', randomizationWeek: '3' }],
      participant: null,
      user: null,
      fitbitRecords: [{ fairlyActiveMinutes: '3', veryActiveMinutes: 2 }],
      goals: [{ activity: '8' }]
    }
  }
  const maGetters = {}
  for (const [name, fetched] of Object.entries(maCases)) {
    const d = new MAPageData({})
    Object.assign(d, fetched)
    maGetters[name] = {
      isInactive: attempt(() => d.isInactive),
      location: attempt(() => d.location),
      percentGoalComplete: attempt(() => d.percentGoalComplete),
      randomization: attempt(() => d.randomization),
      randomizationWeek: attempt(() => d.randomizationWeek),
      wave: attempt(() => d.wave),
      week: attempt(() => d.week)
    }
  }
  write('myActivity_getters.json', maGetters)

  // 7. D-26 slot 3 (11-16): optToMove and fitForSurgery. pages() for each
  //    controller and the Moment-free getters over fixed fetched objects,
  //    as section 6 does. optToMove's getter for last week's zone minutes is
  //    `lastWeeksfitbitHRmins` (fitToThriveMind's is
  //    `fetchLastWeeksfitbitHRmins`).
  const O2MPageController = require(path.join(pagesDir, 'optToMove', 'optToMovePageController.js'))
  const O2MPageData = require(path.join(pagesDir, 'optToMove', 'optToMovePageData.js'))
  write('pages_links_optToMove.json', new O2MPageController(studyId).pages())

  const o2mCases = {
    empty: {
      conditions: [], fitbitHeartRecords: [], weights: [], goals: {},
      lastWeeksfitbitRecords: [], lastWeeksfitbitHeartRecords: []
    },
    full: {
      conditions: [
        { spring: { buddy: 0, eCoach: 0, mind: true, paMind: false, wave: 4 }, weightDelta: -0.5 },
        { spring: { buddy: 'pg-b', eCoach: 'pg-e', mind: false, paMind: true, wave: 1 } }
      ],
      fitbitHeartRecords: [heart(10, 4, 1, 25), heart(12, 6, 0, 20)],
      buddy: { fitbitHeartRecords: [heart(18, 5, 1, 24)] },
      weights: [{ weight: 150 }, { weight: 148.5 }],
      goals: { '2019-12-02': { activity: '100' } },
      lastWeeksfitbitRecords: [{ steps: 400 }, { steps: 500 }],
      lastWeeksfitbitHeartRecords: [{ spring: { zoneMinutes: 6 } }, { spring: { zoneMinutes: 2 } }],
      latestPost: []
    },
    noPaMind: {
      conditions: [{ spring: { buddy: 'pg-b', eCoach: 0, mind: true, paMind: 0 } }],
      fitbitHeartRecords: [heart('5', 1, 1, '2')],
      weights: [],
      goals: {},
      lastWeeksfitbitRecords: null,
      lastWeeksfitbitHeartRecords: null
    },
    noSpring: {
      conditions: [{ id: 'cond-1' }],
      fitbitHeartRecords: null,
      weights: [{}],
      goals: { a: { activity: '0' } },
      lastWeeksfitbitRecords: [{ steps: '9' }],
      lastWeeksfitbitHeartRecords: [{ spring: {} }]
    }
  }
  const o2mGetters = {}
  for (const [name, fetched] of Object.entries(o2mCases)) {
    const d = new O2MPageData({})
    Object.assign(d, fetched)
    o2mGetters[name] = {
      latestCondition: attempt(() => d.latestCondition),
      conditionBuddy: attempt(() => d.condition('Buddy')),
      conditionECoach: attempt(() => d.condition('eCoach')),
      conditionMind: attempt(() => d.condition('Mind')),
      conditionPAMind: attempt(() => d.condition('PAMind')),
      shortCondition: attempt(() => d.shortCondition),
      wave: attempt(() => d.wave),
      buddygroup: attempt(() => d.buddygroup),
      ecoachgroup: attempt(() => d.ecoachgroup),
      hrModerate: attempt(() => d.fetchfitbitHRmins('moderate')),
      hrVigorous: attempt(() => d.fetchfitbitHRmins('vigorous')),
      hrMvpa: attempt(() => d.fetchfitbitHRmins('mvpa')),
      buddyHrMvpa: attempt(() => d.fetchfitbitHRmins('mvpa', 'buddy')),
      weight: attempt(() => d.weight),
      weightDelta: attempt(() => d.weightDelta),
      lastWeeksfitbitSteps: attempt(() => d.lastWeeksfitbitSteps),
      lastWeeksfitbitHRmins: attempt(() => d.lastWeeksfitbitHRmins),
      percentGoalComplete: attempt(() => d.percentGoalComplete),
      lastMessageTs: attempt(() => d.lastMessageTs),
      weekNumber: attempt(() => d.calculateWeekNumber())
    }
  }
  write('optToMove_getters.json', o2mGetters)

  // fitForSurgery: pages() and the Moment-free getters. averageDailySteps
  // and combinedSteps call Moment only per activity, so the cases have no
  // activity; daysGoalMet (dateRangeArr) always calls Moment and is derived
  // by hand. goalTypeOn is ftmbDaily.js's text (ftmb_goal_types.json covers
  // every combination); here a few surveys, a null one and none.
  const F4SPageController = require(path.join(pagesDir, 'fitForSurgery', 'fitForSurgeryPageContoller.js'))
  const F4SPageData = require(path.join(pagesDir, 'fitForSurgery', 'fitForSurgeryPageData.js'))
  write('pages_links_fitForSurgery.json', new F4SPageController(studyId).pages())

  const day = '2019-12-02'
  const f4sCases = {
    empty: { conditions: [], fitbitRecords: [], activities: [], goals: {}, surveyResults: {} },
    full: {
      conditions: [
        { week: 2, wave: 1, randomization: 2, randomizationWeek: 3 },
        { week: 3, randomization: 1, randomizationWeek: 4 }
      ],
      participant: { isDropped: false },
      user: { location: 'Rockford' },
      fitbitRecords: [
        { fitbitDate: '2019-12-02', steps: 5200, fairlyActiveMinutes: 10, veryActiveMinutes: 5 },
        { fitbitDate: '2019-12-02', steps: 300, fairlyActiveMinutes: 1, veryActiveMinutes: 0 },
        { fitbitDate: '2019-12-03', steps: 3000, fairlyActiveMinutes: 0, veryActiveMinutes: 0 }
      ],
      activities: [],
      goals: { [day]: { steps: 5000, activity: '30' } },
      surveyResults: {
        [day]: { symptomRating: 2, goalWasMet: true, goalType: 2, calculatedSteps: 4800 },
        '2019-12-05': { symptomRating: 5, goalWasMet: false, goalType: 1, calculatedSteps: 5500 }
      }
    },
    sevenDays: {
      conditions: [{ week: 4 }],
      participant: { isDropped: 1 },
      user: {},
      fitbitRecords: ['01', '02', '03', '04', '05', '06', '07', '08'].map((d) => ({ fitbitDate: '2019-12-' + d, steps: 1000 })),
      activities: [{ date: 1575464400, steps: 2500, met: 4, mvpa: 30 }],
      goals: { [day]: null },
      surveyResults: { [day]: { symptomRating: '3', goalWasMet: 0, goalType: 4 } }
    },
    odd: {
      conditions: [{ wave: 0, randomization: '1' }],
      participant: null,
      user: null,
      fitbitRecords: [{ fitbitDate: '2019-12-02', steps: '7' }],
      activities: [],
      goals: { [day]: { steps: 0 } },
      surveyResults: { [day]: { symptomRating: 1, goalWasMet: '', goalType: 4, calculatedSteps: 0 }, '2019-12-04': { goalType: 2 } }
    }
  }
  const f4sGetters = {}
  for (const [name, fetched] of Object.entries(f4sCases)) {
    const d = new F4SPageData({})
    Object.assign(d, fetched)
    f4sGetters[name] = {
      isInactive: attempt(() => d.isInactive),
      location: attempt(() => d.location),
      randomization: attempt(() => d.randomization),
      randomizationWeek: attempt(() => d.randomizationWeek),
      wave: attempt(() => d.wave),
      week: attempt(() => d.week),
      percentGoalComplete: attempt(() => d.percentGoalComplete),
      isSelfSelected: [day, '2019-12-04', '2019-12-09'].map((x) => attempt(() => d.isSelfSelected(x))),
      stepsBasedOn: [day, '2019-12-04', '2019-12-09'].map((x) => attempt(() => d.stepsBasedOn(x))),
      stepsGoalOn: [day, '2019-12-09'].map((x) => attempt(() => d.stepsGoalOn(x))),
      symptomRatingOn: [day, '2019-12-04', '2019-12-09'].map((x) => attempt(() => d.symptomRatingOn(x))),
      goalTypeOn: [day, '2019-12-04', '2019-12-05', '2019-12-09'].map((x) => show(attempt(() => d.goalTypeOn(x)))),
      numSurveys: attempt(() => d.numSurveys),
      averageSymptomRating: attempt(() => d.averageSymptomRating),
      averageDailySteps: attempt(() => d.averageDailySteps),
      combinedSteps: name === 'sevenDays' ? '<Moment>' : attempt(() => d.combinedSteps)
    }
  }
  const nullSurvey = new F4SPageData({})
  nullSurvey.surveyResults = { [day]: null }
  f4sGetters.nullSurvey = {
    isSelfSelected: attempt(() => nullSurvey.isSelfSelected(day)),
    goalTypeOn: attempt(() => nullSurvey.goalTypeOn(day)),
    averageSymptomRating: attempt(() => nullSurvey.averageSymptomRating)
  }
  write('fitForSurgery_getters.json', f4sGetters)

  // 8. D-26 overflow (11-21): prove. pages() for its controller and the
  //    Moment-free paPageData getters over fixed fetched objects, as
  //    section 7 does. A survey here is a plain object holding
  //    `highIntensityMins` (PASessionSurvey's getter lives in a stubbed
  //    model; the port's getter is tested by hand).
  const PAPageController = require(path.join(pagesDir, 'prove', 'paPageController.js'))
  const PAPageData = require(path.join(pagesDir, 'prove', 'paPageData.js'))
  write('pages_links_prove.json', new PAPageController(studyId).pages())

  const paCases = {
    empty: { conditions: [], goals: {}, foods: [], surveys: [], aRecords: [], dailyStates: [], weights: [] },
    full: {
      conditions: [
        { week: 2, appGroup: 1, wave: 1, weightDelta: -1.5 },
        { week: 3, appGroup: 2, wave: 2, weightDelta: -2.25 }
      ],
      goals: {
        '2019-12-02': { activity: '150', highIntensity: '100', lowIntensity: '40', calories: 1600 },
        '2019-12-10': { activity: '180', highIntensity: '110.7', lowIntensity: 45, calories: 1500 }
      },
      foods: [{ calories: 300.7, fat: 10, protein: 12.5 }, { calories: 250, fat: 10.6, protein: 8 }],
      surveys: [
        { minutesWalkingSession: 40, highIntensityMins: 12, lowIntensityMinutes: 25, steps: 3200 },
        { minutesWalkingSession: -5, highIntensityMins: 0, lowIntensityMinutes: -1 }
      ],
      aRecords: [{ steps: 120 }, { steps: 95 }, {}],
      dailyStates: [{ inadequateMinutes: true }, { noMinutes: false, noSessions: 0 }],
      weights: [{ weight: 205.5, type: 'Weight' }, { weight: 203.9, type: 'FitbitWeight' }]
    },
    strings: {
      conditions: [{ appGroup: 3, wave: '4', weightDelta: '1' }],
      goals: { a: {} },
      foods: [{ calories: '12', fat: 'x', protein: 1 }],
      surveys: [{ minutesWalkingSession: '5', highIntensityMins: 3, lowIntensityMinutes: '4', steps: '7' }],
      aRecords: [{ steps: '9' }],
      dailyStates: [{ excessiveWeightLoss: 1 }],
      weights: [{}]
    },
    unknown: {
      conditions: [{ appGroup: 0 }, { appGroup: '1' }],
      goals: [{ activity: 'x', highIntensity: null }],
      foods: [],
      surveys: [{ highIntensityMins: -2, lowIntensityMinutes: null, minutesWalkingSession: null }],
      aRecords: [],
      dailyStates: [null],
      weights: [{ weight: 0, type: 'FitbitWeight' }]
    },
    unfetched: { conditions: [], goals: {}, foods: [], aRecords: [], weights: [] }
  }
  const paGetters = {}
  for (const [name, fetched] of Object.entries(paCases)) {
    const d = new PAPageData({})
    Object.assign(d, fetched)
    paGetters[name] = {
      calories: attempt(() => d.calories),
      fat: attempt(() => d.fat),
      protein: attempt(() => d.protein),
      condition: attempt(() => d.condition),
      group: attempt(() => d.group),
      goalHighIntensity: attempt(() => d.goalHighIntensity),
      goalLowIntensity: attempt(() => d.goalLowIntensity),
      goalMinutes: attempt(() => d.goalMinutes),
      highIntensityMinutes: attempt(() => d.highIntensityMinutes),
      lowIntensityMinutes: attempt(() => d.lowIntensityMinutes),
      numSessions: attempt(() => d.numSessions),
      shouldCall: attempt(() => d.shouldCall),
      totalConfirmedMinutes: attempt(() => d.totalConfirmedMinutes),
      totalConfirmedSteps: attempt(() => d.totalConfirmedSteps),
      totalMinutes: attempt(() => d.totalMinutes),
      totalSteps: attempt(() => d.totalSteps),
      wave: attempt(() => d.wave),
      weight: attempt(() => d.weight),
      weightType: attempt(() => d.weightType),
      weightDelta: attempt(() => d.weightDelta),
      goalFor: attempt(() => d.fetchGoalFor('calories'))
    }
  }
  write('prove_getters.json', paGetters)

  // 9. D-26 overflow (11-22): uOfK. pages() for its controller and the
  //    Moment-free ukPageData getters and helpers over fixed fetched
  //    objects, as section 8 does (formattedStartDate calls Moment and is
  //    tested by hand).
  const UKPageController = require(path.join(pagesDir, 'uOfK', 'ukPageController.js'))
  const UKPageData = require(path.join(pagesDir, 'uOfK', 'ukPageData.js'))
  write('pages_links_uOfK.json', new UKPageController(studyId).pages())

  const ukCases = {
    empty: {
      foods: [], weights: [], conditions: [], fitbitRecords: [], activities: [],
      userSleep: [], fitbitSleepSessions: [], sessions: [], userStress: [], goals: {}
    },
    full: {
      foods: [
        { calories: 300.7, fat: 10, satFat: 2, fvCredit: 4 },
        { calories: 250, fat: 10.6, fvCredit: 5 },
        { calories: 95, fat: 0.3, fvCredit: 6 }
      ],
      weights: [{ weight: 200 }, { weight: 198.5 }],
      conditions: [{ week: 2, appGroup: 1, weightDelta: -1.5 }, { week: 3, appGroup: 2, weightDelta: -2.25 }],
      fitbitRecords: [
        { fitbitDate: '2019-12-03', sedentaryMinutes: 600, lightlyActiveMinutes: 100, fairlyActiveMinutes: 20, veryActiveMinutes: 10 },
        { fitbitDate: '2019-12-05', sedentaryMinutes: 500, lightlyActiveMinutes: 50, fairlyActiveMinutes: 30, veryActiveMinutes: 20 }
      ],
      activities: [{ date: 1575464400, mvpa: 30, met: 4 }, { date: 1575734400, mvpa: 15, met: 2 }],
      userSleep: [{ type: 'UserSleep', sleepDate: '2019-12-03', inBedTime: 1575347400, outOfBedTime: 1575375300 }],
      fitbitSleepSessions: [{ type: 'FitbitSleep', dateOfSleep: '2019-12-05', minutesAsleep: 430 }],
      sessions: [{ sessionType: 0 }, { sessionType: 2 }, { durationInMS: 1 }],
      userStress: [{ rating: 3 }, { rating: 6 }],
      goals: {
        '2019-12-02': {
          fruitVegCredit: 5, sleepMinutes: 420, relaxationExercises: 3, inactiveMinutes: 600, stressRating: 4, rewardEarned: 10
        }
      }
    },
    odd: {
      foods: [{ calories: '12', fat: 'x', satFat: '1', fvCredit: '2' }, { calories: 3, fvCredit: null }],
      weights: [{}],
      conditions: [{ appGroup: 4, weightDelta: '1' }, { appGroup: 3 }],
      fitbitRecords: [
        { fitbitDate: '2019-12-03', sedentaryMinutes: 600, lightlyActiveMinutes: 0, fairlyActiveMinutes: 0, veryActiveMinutes: 0 }
      ],
      activities: [],
      userSleep: [
        { type: 'UserSleep', sleepDate: '2019-12-04', inBedTime: 1575440000, outOfBedTime: 1575463430 },
        { type: 'Other', sleepDate: '2019-12-02' }
      ],
      fitbitSleepSessions: [{ type: 'FitbitSleep', dateOfSleep: '2019-12-05', minutesAsleep: '430' }],
      sessions: [{ sessionType: null }],
      userStress: [{ rating: '3' }, { rating: null }, {}],
      goals: [{ rewardEarned: null }]
    },
    unknown: {
      foods: [{ fvCredit: 7 }],
      weights: [],
      conditions: [{ appGroup: '1' }, { appGroup: 0 }],
      fitbitRecords: [
        { sedentaryMinutes: 10, lightlyActiveMinutes: 1, fairlyActiveMinutes: 1, veryActiveMinutes: 1 },
        { sedentaryMinutes: 20, lightlyActiveMinutes: 1, fairlyActiveMinutes: 1, veryActiveMinutes: 1 }
      ],
      activities: [],
      userSleep: [],
      fitbitSleepSessions: [{ type: 'Other', dateOfSleep: '2019-12-05' }],
      sessions: [],
      userStress: [{ rating: 2 }],
      goals: { a: {} }
    }
  }
  const ukGetterNames = [
    'totalcalories', 'totalfat', 'totalsatfat', 'weight', 'weightDelta', 'condition', 'group',
    'daysLogged', 'lowfruit', 'highfruit', 'avgfruit', 'avgFoodLogged', 'totalInactiveMinutes',
    'inactiveHigh', 'inactiveLow', 'lowsleep', 'highsleep', 'avgsleep', 'totalsleep', 'totalManage',
    'inactivePercentGoals', 'inacvtiveAverage', 'totalfvCredit', 'avgStress', 'minStress', 'maxStress'
  ]
  const ukGetters = {}
  for (const [name, fetched] of Object.entries(ukCases)) {
    const d = new UKPageData({})
    Object.assign(d, fetched)
    const got = {}
    for (const getter of ukGetterNames) got[getter] = attempt(() => d[getter])
    got.goalFor = ['fv', 'sleep', 'relaxation', 'inactive', 'stress', 'incentive', 'calories']
      .map((m) => attempt(() => d.fetchGoalFor(m)))
    got.minsToString = [430, 465, 390.5, 0, -30, 59.99, '12'].map((x) => d.minsToString(x))
    got.convertToDuration = [605, 900, 1201.5, 59.5, -61, 0].map((x) => d.convertToDuration(x))
    ukGetters[name] = got
  }
  write('uOfK_getters.json', ukGetters)

  // 10. D-26 overflow (11-22): fitForTreatment. pages() for its controller
  //     and the Moment-free fitForTreatmentPageData getters over fixed
  //     fetched objects. Conditions are raw rows ({spring: body, id}),
  //     newest first, as Condition.fetchForParticipant returns them. No case
  //     sets settings, so calculatedweek returns "error" before any Moment;
  //     averageDailySteps and combinedSteps call Moment only per activity,
  //     so no case has one. todaysSteps, daysGoalMet and the other
  //     calculatedweek branch call Moment and are derived by hand.
  const FFTPageController = require(path.join(pagesDir, 'fitForTreatment', 'fitForTreatmentPageController.js'))
  const FFTPageData = require(path.join(pagesDir, 'fitForTreatment', 'fitForTreatmentPageData.js'))
  write('pages_links_fitForTreatment.json', new FFTPageController(studyId).pages())

  const fftCases = {
    empty: { conditions: [], fitbitRecords: [], activities: [], goals: {}, surveyResults: {} },
    full: {
      conditions: [
        { spring: { appGroup: 0, coaching: false, hasEmr: true, hasPartner: false }, id: 'c2' },
        { spring: { appGroup: 1, coaching: true, hasEmr: 0, hasPartner: 'yes' }, id: 'c1' }
      ],
      participant: { isDropped: true },
      user: { location: 'Lexington' },
      fitbitRecords: [
        { fitbitDate: '2019-12-02', steps: 5200, fairlyActiveMinutes: 10, veryActiveMinutes: 5 },
        { fitbitDate: '2019-12-03', steps: 4999, fairlyActiveMinutes: 0, veryActiveMinutes: 0 },
        { fitbitDate: '2019-12-02', steps: 300, fairlyActiveMinutes: 1, veryActiveMinutes: 0 }
      ],
      activities: [],
      goals: { [day]: { steps: 5000, activity: '30' } },
      surveyResults: {
        [day]: { symptomRating: 2, goalWasMet: true, goalType: 2, calculatedSteps: 4800 },
        '2019-12-05': { symptomRating: 5, goalWasMet: false, goalType: 1, calculatedSteps: 5500 }
      }
    },
    odd: {
      conditions: [{ wave: 7, spring: null }],
      participant: null,
      user: null,
      fitbitRecords: [{ fitbitDate: '2019-12-02', steps: '7' }, { fitbitDate: '2019-12-03', steps: null }],
      activities: [],
      goals: { [day]: { steps: 0 } },
      surveyResults: { [day]: { symptomRating: 1, goalWasMet: '', goalType: 4, calculatedSteps: 0 } }
    },
    springless: {
      conditions: [{ id: 'c3' }],
      participant: {},
      user: {},
      fitbitRecords: [{ fitbitDate: '2019-12-04', steps: 5000 }],
      activities: [],
      goals: {},
      surveyResults: {}
    },
    falsy: {
      conditions: [{ spring: { appGroup: 0, coaching: 0, hasEmr: '', hasPartner: null } }],
      fitbitRecords: [],
      activities: [],
      goals: {},
      surveyResults: {}
    }
  }
  const fftDays = [day, '2019-12-04', '2019-12-05', '2019-12-09']
  const fftGetters = {}
  for (const [name, fetched] of Object.entries(fftCases)) {
    const d = new FFTPageData({})
    delete d.settings
    Object.assign(d, fetched)
    fftGetters[name] = {
      isInactive: attempt(() => d.isInactive),
      location: show(attempt(() => d.location)),
      wave: attempt(() => d.wave),
      percentGoalComplete: attempt(() => d.percentGoalComplete),
      latestCondition: show(attempt(() => d.latestCondition)),
      condition: ['appGroup', 'hasEmr', 'coaching', 'hasPartner', 'other'].map((t) => attempt(() => d.condition(t))),
      twentyoneDayAvgSteps: attempt(() => d.twentyoneDayAvgSteps),
      twentyoneDayProportion: attempt(() => d.twentyoneDayProportion),
      fitbitStepsOnDay: attempt(() => d.fitbitStepsOnDay),
      isSelfSelected: fftDays.map((x) => attempt(() => d.isSelfSelected(x))),
      stepsBasedOn: fftDays.map((x) => attempt(() => d.stepsBasedOn(x))),
      stepsGoalOn: fftDays.map((x) => attempt(() => d.stepsGoalOn(x))),
      symptomRatingOn: fftDays.map((x) => attempt(() => d.symptomRatingOn(x))),
      goalTypeOn: fftDays.map((x) => show(attempt(() => d.goalTypeOn(x)))),
      numSurveys: attempt(() => d.numSurveys),
      averageSymptomRating: attempt(() => d.averageSymptomRating),
      averageDailySteps: attempt(() => d.averageDailySteps),
      combinedSteps: attempt(() => d.combinedSteps),
      calculatedweek: attempt(() => d.calculatedweek(1574661600))
    }
  }
  write('fitForTreatment_getters.json', fftGetters)

  // 11. D-26 overflow (11-23): wells. pages() for its controller and the
  //     Moment-free wellsPageData getters and helpers over fixed fetched
  //     objects. No case sets settings, so calculateWeekNumber returns
  //     "error" before any Moment. weightDate and surveyDate reach Moment
  //     only when there is a weight or a survey, so only the empty case
  //     calls them. avgTime, minTime and maxTime always call Moment and are
  //     derived by hand (golden/README.md, wells_dailySleep.json).
  const WellsPageController = require(path.join(pagesDir, 'wells', 'wellsPageController.js'))
  const WellsPageData = require(path.join(pagesDir, 'wells', 'wellsPageData.js'))
  write('pages_links_wells.json', new WellsPageController(studyId).pages())

  const wellsCases = {
    empty: { foods: [], weights: [], conditions: [], fitbitSleepSessions: [], goals: [], surveyResults: {} },
    full: {
      foods: [{ calories: 300.7, fat: 10 }, { calories: 250, fat: 10.6 }, { calories: 95, fat: 0.3 }],
      weights: [{ weight: 200.5 }, { weight: 198.414 }],
      conditions: [{ week: 2, appGroup: 1 }, { week: 3, appGroup: 2 }],
      fitbitSleepSessions: [
        { isMainSleep: true, timeInBed: 480, minutesAsleep: 440 },
        { isMainSleep: true, timeInBed: 540, minutesAsleep: 500 },
        { isMainSleep: false, timeInBed: 60, minutesAsleep: 45 }
      ],
      goals: [{ weight: 185, activity: '180' }],
      surveyResults: {
        '2019-12-03': { full: 3, hungry: 2, strong: 4 },
        '2019-12-06': { full: 5, hungry: 1, strong: 2 }
      }
    },
    napsOnly: {
      foods: [{ calories: '12', fat: 'x' }],
      weights: [{}],
      conditions: [{ appGroup: 0 }],
      fitbitSleepSessions: [{ isMainSleep: false, timeInBed: 60, minutesAsleep: 45 }],
      goals: [{ weight: 0 }],
      surveyResults: { a: {} }
    },
    odd: {
      foods: [{ calories: 1 }],
      weights: [{ weight: '190' }],
      conditions: [{ appGroup: '1' }],
      fitbitSleepSessions: [
        { isMainSleep: true, timeInBed: 600, minutesAsleep: '500' },
        { isMainSleep: 1, timeInBed: null, minutesAsleep: 0 }
      ],
      goals: {},
      surveyResults: {}
    },
    missingGroup: { foods: [], weights: [], conditions: [{ week: 2 }], fitbitSleepSessions: [], goals: null, surveyResults: {} },
    nullCondition: { foods: [], weights: [], conditions: [null], fitbitSleepSessions: [], goals: [], surveyResults: {} },
    screening: { foods: [], weights: [], conditions: [{ appGroup: 3 }, { appGroup: 7 }], fitbitSleepSessions: [], goals: [], surveyResults: {} }
  }
  const wellsGetterNames = [
    'calories', 'fat', 'totalcalories', 'totalfat', 'weight', 'goalWeight', 'numSessions',
    'inbedtimeforday', 'successforday', 'asleepforday'
  ]
  const wellsStats = ['successStat', 'efficiencyStat', 'timeinbedStat', 'timeasleepStat', 'wasoStat']
  const wellsGetters = {}
  for (const [name, fetched] of Object.entries(wellsCases)) {
    const d = new WellsPageData({})
    Object.assign(d, fetched)
    const got = { appGroup: attempt(() => d.appGroup()) }
    for (const getter of wellsGetterNames) got[getter] = show(attempt(() => d[getter]))
    for (const stat of wellsStats) got[stat] = ['Avg', 'Max', 'Min', 'x'].map((t) => show(attempt(() => d[stat](t))))
    got.calculateWeekNumber = attempt(() => d.calculateWeekNumber())
    got.goalFor = ['calories', 'fat', 'weight', 'sleep'].map((m) => attempt(() => d.fetchGoalFor(m)))
    got.surveyMetric = ['full', 'hungry', 'strong', 'x'].map((t) => show(attempt(() => d.surveyMetric(t))))
    if (name === 'empty') {
      got.weightDate = d.weightDate('America/New_York')
      got.surveyDate = d.surveyDate('America/New_York')
    }
    got.convertToHoursandMins = [480, 440, 0, 59, 61.5, -30, '125', NaN, Infinity].map((x) => d.convertToHoursandMins(x))
    wellsGetters[name] = got
  }
  write('wells_getters.json', wellsGetters)

  // 12. D-26 overflow (11-24): smarter. pages() for its controller and the
  //     Moment-free smarterPageData getters over fixed fetched objects, as
  //     section 5 does for stellar (smarter is stellar's copy). No case sets
  //     settings, so calculateWeekNumber returns "error" before any Moment.
  const SmarterPageController = require(path.join(pagesDir, 'smarter', 'smarterPageController.js'))
  const SmarterPageData = require(path.join(pagesDir, 'smarter', 'smarterPageData.js'))
  write('pages_links_smarter.json', new SmarterPageController(studyId).pages())

  const smarterCases = {
    empty: { conditions: [], foods: [], weights: [], goals: [], fitbitRecords: [], activities: [] },
    full: {
      conditions: [{ week: 2, appGroup: 0 }, { week: 3, appGroup: 2, mealReplacements: 1 }],
      foods: [{ calories: 300.7, fat: 10, protein: 20.5, satFat: 3 }, { calories: 200, fat: 5.5, protein: 0, satFat: 0 }],
      weights: [{ weight: 182.4 }, { weight: 180.1 }],
      participant: { startWeight: 175 },
      goals: [{ activity: '60' }, { activity: '150' }],
      fitbitRecords: [{ fairlyActiveMinutes: 10, veryActiveMinutes: 5, steps: 4000 }],
      activities: [{ met: 4, mvpa: 20, steps: 100 }, { met: 2, mvpa: 30 }],
      fitbit: { provider: 'googleHealth', googleHealthReason: 'Google Health sync stale', missingScopes: '', devices: [] }
    },
    groups: {
      conditions: [{ appGroup: 1 }, { appGroup: 3 }, { appGroup: 4 }],
      foods: [{ calories: '5', fat: 1, protein: 2, satFat: 1 }],
      weights: [],
      participant: { startWeight: 0 },
      goals: [{ activity: '0' }],
      fitbitRecords: [],
      activities: [{ met: 3, mvpa: 12 }],
      fitbit: { devices: [], missingScopes: [] }
    },
    unknownGroup: {
      conditions: [{ appGroup: '2' }],
      foods: [{}],
      weights: [{ weight: 'x' }],
      participant: null,
      goals: [{}],
      fitbitRecords: [{ fairlyActiveMinutes: 1, veryActiveMinutes: 1 }],
      activities: [],
      fitbit: { provider: 'googleHealth', missingScopes: '', devices: [], lastSyncAt: null }
    },
    missingGroup: {
      conditions: [{ week: 2, mealReplacements: 1 }], foods: [], weights: [], goals: [], fitbitRecords: [], activities: []
    },
    nullCondition: { conditions: [null], foods: [], weights: [], goals: [], fitbitRecords: [], activities: [] }
  }
  const smarterGetters = {}
  for (const [name, fetched] of Object.entries(smarterCases)) {
    const d = new SmarterPageData({})
    Object.assign(d, fetched)
    smarterGetters[name] = {
      totalcalories: d.totalcalories,
      totalfat: d.totalfat,
      totalProtein: d.totalProtein,
      totalsatfat: d.totalsatfat,
      weight: d.weight,
      weightDelta: d.weightDelta,
      appGroup: d.appGroup(),
      calculateWeekNumber: d.calculateWeekNumber(),
      percentGoalComplete: d.percentGoalComplete,
      fitbitStatus: attempt(() => d.fitbitStatus),
      goalFor: d.fetchGoalFor('calories'),
      daysLogged: d.daysLogged
    }
  }
  write('smarter_getters.json', smarterGetters)

  // 13. D-26 overflow (11-24): optin (STUDY_SPECIFIC.mPower2Id). pages() for
  //     its controller and the Moment-free OPPageData getters over fixed
  //     fetched objects, as section 5 does for evo (optin is evo's copy).
  //     unsetConditions reads the getters that call this.conditions.slice()
  //     before any condition is fetched.
  const OPPageController = require(path.join(pagesDir, 'optin', 'opPageController.js'))
  const OPPageData = require(path.join(pagesDir, 'optin', 'opPageData.js'))
  write('pages_links_optin.json', new OPPageController(studyId).pages())

  const opCases = {
    empty: { conditions: [], foods: [], weights: [] },
    runIn: {
      conditions: [{ week: 2, appGroup: 0, coaching: 0, mealReplacements: 0, notificationGroup: 1, weightDelta: -1.5 }],
      foods: [{ calories: 500.4, fat: 20 }, { calories: 250, fat: 10.6 }],
      weights: [{ weight: 180.2, weightType: 'Manual' }, { weight: 179.6, weightType: 'Aria' }]
    },
    app: {
      conditions: [{ week: 2, appGroup: 3, weightDelta: 2 }, { week: 3, appGroup: 1, coaching: 1, mealReplacements: 1, notificationGroup: 2 }],
      foods: [{ calories: '12', fat: 1 }],
      weights: [{ weight: 181 }]
    },
    noApp: {
      conditions: [{ appGroup: 3 }, { week: 4, appGroup: 2 }],
      foods: [{ name: 'no numbers' }],
      weights: [{}]
    },
    noGroup: { conditions: [{ week: 6, appGroup: '1' }], foods: [], weights: [{ weight: 0, weightType: '' }] },
    nullCondition: { conditions: [null], foods: [], weights: [] }
  }
  const opGetters = {}
  for (const [name, fetched] of Object.entries(opCases)) {
    const d = new OPPageData({})
    Object.assign(d, fetched)
    opGetters[name] = {
      calories: d.calories,
      fat: d.fat,
      week: attempt(() => d.week),
      condition: d.condition,
      group: show(d.group),
      weight: show(d.weight),
      weightType: show(d.weightType),
      coaching: show(d.coaching),
      mealReplacements: show(d.mealReplacements),
      notificationGroup: show(d.notificationGroup),
      weightDelta: show(d.weightDelta)
    }
  }
  const unset = new OPPageData({})
  opGetters.unsetConditions = {}
  for (const getter of ['condition', 'group', 'coaching', 'mealReplacements', 'notificationGroup']) {
    opGetters.unsetConditions[getter] = attempt(() => unset[getter])
  }
  write('optin_getters.json', opGetters)
}

main().catch((err) => { console.error(err); process.exit(1) })
