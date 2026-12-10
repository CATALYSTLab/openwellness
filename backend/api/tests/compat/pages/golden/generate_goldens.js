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
}

main().catch((err) => { console.error(err); process.exit(1) })
