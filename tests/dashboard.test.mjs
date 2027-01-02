// The dashboard page's calculations. Run with: node --test tests/dashboard.test.mjs
import { readdirSync, readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import * as logic from '../openbb_vahan/openbb_vahan/static/logic.js'
import * as figures from '../openbb_vahan/openbb_vahan/static/figures.js'
import * as strategy from '../openbb_vahan/openbb_vahan/static/strategy/pages.js'

const month = (name, value, complete = true) => ({ month: name, value, complete })

// The feed's own description, the same file the server sends to the page.
const vahan = JSON.parse(readFileSync(new URL('../openbb_vahan/openbb_vahan/feed_pages/vahan.json', import.meta.url), 'utf8'))
const ppac = JSON.parse(readFileSync(new URL('../openbb_vahan/openbb_vahan/feed_pages/ppac.json', import.meta.url), 'utf8'))
const fuelFamily = logic.familyIn(vahan.breakdowns.fuel.families)
const vehicleFamily = logic.familyIn(vahan.breakdowns.vehicle_category.families)

test('numbers use Indian commas, and unknown is a dash, not zero', () => {
  assert.equal(logic.number(4205268), '42,05,268')
  assert.equal(logic.number(0), '0')
  assert.equal(logic.number(null), '–')
})

test('percentages show the asked digits, and unknown is a dash', () => {
  assert.equal(logic.percent(0.0007, 2), '0.07%')
  assert.equal(logic.percent(null), '–')
})

test('a change carries its sign', () => {
  assert.equal(logic.signed(0.164), '+16.4%')
  assert.equal(logic.signed(-0.109), '-10.9%')
  assert.equal(logic.signed(0), '0.0%')
  assert.equal(logic.signed(null), '–')
})

test('months are named', () => {
  assert.equal(logic.monthName('2026-11'), 'Nov 2026')
  assert.equal(logic.monthName(null), '–')
})

test('the same month last year', () => {
  assert.equal(logic.yearBefore('2026-11'), '2025-11')
})

test('times are shown in IST wherever the reader is', () => {
  assert.equal(logic.time('2026-12-13T10:52:00+00:00'), '13 Dec 2026, 16:22 IST')
})

test('an axis from zero ends on a round number above the data', () => {
  assert.deepEqual(logic.axisRange([197017, 126026], true), [0, 200000])
  assert.deepEqual(logic.axisRange([0], true), [0, 1])
})

test('an axis not from zero leaves room on both sides, in whole numbers', () => {
  const [low, high] = logic.axisRange([196543, 197017], false)
  assert.ok(low < 196543 && high > 197017)
  assert.ok(Number.isInteger(low) && Number.isInteger(high))
})

test('an axis for decimals fits the data, not whole numbers', () => {
  const [low, high] = logic.axisRange([0.51, 0.53], false)
  assert.ok(low < 0.51 && low > 0.4 && high > 0.53 && high < 0.6)
  const [under, over] = logic.axisRange([0.5, 0.5], false)
  assert.ok(under < 0.5 && over > 0.5)
})

test('an axis works when every value is the same', () => {
  const [low, high] = logic.axisRange([50, 50], false)
  assert.ok(low < 50 && high > 50)
})

test('year lines put each month in its own place and mark the unfinished one', () => {
  const [before, now] = logic.yearLines([month('2025-11', 160), month('2026-10', 100), month('2026-11', 200), month('2026-12', 50, false)], (m) => m.value)
  assert.equal(before.name, '2025')
  assert.equal(before.values[10], 160)
  assert.equal(before.values[9], null)
  assert.equal(now.name, '2026')
  assert.deepEqual(now.values.slice(9), [100, 200, 50])
  assert.equal(now.open, 11)
})

test('there is no line for a year with no data', () => {
  assert.equal(logic.yearLines([month('2026-01', 5)], (m) => m.value).length, 1)
})

test('sorting puts the biggest first and the unknown last', () => {
  const rows = [{ symbol: 'A', share: null }, { symbol: 'B', share: -1 }, { symbol: 'C', share: 2 }]
  assert.deepEqual(logic.sortCompanies(rows, 'share').map((r) => r.symbol), ['C', 'B', 'A'])
})

test('sorting by name goes from A to Z and leaves the original order alone', () => {
  const rows = [{ symbol: 'M&M' }, { symbol: 'ASHOKLEY' }]
  assert.deepEqual(logic.sortCompanies(rows, 'symbol').map((r) => r.symbol), ['ASHOKLEY', 'M&M'])
  assert.equal(rows[0].symbol, 'M&M')
})

test('a run is complete only when nothing failed and nothing was left out', () => {
  assert.deepEqual(logic.runStatus({ saved: 10, failures: [], missing: [] }), { ok: true, text: '10 of 10 tables', problems: [] })
  assert.deepEqual(logic.runStatus({ saved: 8, failures: ['fuel 2026: slow'], missing: ['norms 2026'] }),
    { ok: false, text: '8 of 10 tables', problems: ['fuel 2026: slow', 'norms 2026: not collected'] })
})

// ---- Workbench ----

test('fuel names become plain families', () => {
  const families = {
    'PETROL': 'Petrol', 'PETROL(E20)': 'Petrol', 'PURE EV': 'Electric', 'ELECTRIC(BOV)': 'Electric', 'DIESEL': 'Diesel',
    'PETROL(E20)/CNG': 'CNG and LPG', 'CNG ONLY': 'CNG and LPG', 'LPG ONLY': 'CNG and LPG', 'DUAL DIESEL/LNG': 'CNG and LPG',
    'PETROL(E20)/HYBRID/CNG': 'Hybrid', 'STRONG HYBRID EV': 'Hybrid', 'FLEX-FUEL (ETHANOL)/SH EV': 'Hybrid',
    'FLEX-FUEL(BIO-DIESEL)': 'Other', 'NOT APPLICABLE': 'Other', 'A NEW NAME': 'Other',
  }
  for (const [name, family] of Object.entries(families)) assert.equal(fuelFamily(name), family, name)
})

test('vehicle names become plain families', () => {
  const families = {
    'TWO WHEELER(NT)': 'Two-wheelers', 'THREE WHEELER(T)': 'Three-wheelers', 'LIGHT MOTOR VEHICLE': 'Cars and light vehicles',
    'HEAVY GOODS VEHICLE': 'Goods vehicles', 'LIGHT PASSENGER VEHICLE': 'Taxis and buses', 'HEAVY MOTOR VEHICLE': 'Other',
  }
  for (const [name, family] of Object.entries(families)) assert.equal(vehicleFamily(name), family, name)
})

const series = (...values) => values.map((value, i) => ({ month: `2026-0${i + 1}`, value }))

test('family shares add up each month, biggest first with Other last', () => {
  const { months, families } = logic.familyShares([
    { name: 'NOT APPLICABLE', series: series(50, 60) }, { name: 'PURE EV', series: series(10, 20) },
    { name: 'PETROL', series: series(30, 10) }, { name: 'PETROL(E20)', series: series(10, 10) },
  ], fuelFamily)
  assert.deepEqual(months, ['2026-01', '2026-02'])
  assert.deepEqual(families.map((f) => f.name), ['Petrol', 'Electric', 'Other'])
  assert.deepEqual(families.find((f) => f.name === 'Petrol').shares, [0.4, 0.2])
})

test('a name with no count in a month adds nothing to its family', () => {
  const { families } = logic.familyShares([{ name: 'DIESEL', series: series(null, 5) }, { name: 'PETROL', series: series(5, 5) }], fuelFamily)
  assert.deepEqual(families.find((f) => f.name === 'Diesel').shares, [0, 0.5])
})

test('growth by month compares finished months with the same month last year', () => {
  const growth = logic.growthByMonth([month('2025-10', 100), month('2025-11', 200), month('2025-12', 100), month('2026-10', 150), month('2026-11', 100), month('2026-12', 10, false)])
  assert.equal(growth.length, 12)
  assert.deepEqual(growth.slice(8), [null, 0.5, -0.5, null])
})

test('growth by month is unknown without last year', () => {
  assert.deepEqual(new Set(logic.growthByMonth([month('2026-01', 5)])), new Set([null]))
})

test('map tiles fill the box, each as big as its share', () => {
  const tiles = logic.treemap([60, 25, 10, 5].map((value, i) => ({ name: `c${i}`, value })), 400, 200)
  assert.equal(tiles.length, 4)
  for (const t of tiles) {
    assert.ok(Math.abs(t.width * t.height - t.value * 800) < 0.01, t.name)
    assert.ok(t.x >= 0 && t.y >= 0 && t.x + t.width <= 400.01 && t.y + t.height <= 200.01, t.name)
  }
  const overlap = (a, b) => Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x) > 0.01 && Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y) > 0.01
  assert.ok(!tiles.some((a, i) => tiles.slice(i + 1).some((b) => overlap(a, b))))
})

test('map leaves out companies with nothing registered', () => {
  assert.deepEqual(logic.treemap([{ name: 'a', value: 0 }, { name: 'b', value: null }], 400, 200), [])
})

const moved = {
  start: '2026-12-13T10:00:00+00:00', end: '2026-12-23T10:00:00+00:00',
  changes: [
    { symbol: 'A', month: '2026-12', before: 100, after: 300, was_complete: false },
    { symbol: 'B', month: '2026-12', before: 100, after: 1100, was_complete: false },
    { symbol: 'A', month: '2026-11', before: 50, after: 60, was_complete: true },
    { symbol: 'A', month: '2026-10', before: 50, after: 48, was_complete: true },
  ],
}

test('daily pace is what the running month gained per day between two collections', () => {
  assert.deepEqual(logic.dailyPace(moved), [{ symbol: 'B', perDay: 100 }, { symbol: 'A', perDay: 20 }])
})

test('late changes add up what moved after a month was over', () => {
  assert.deepEqual(logic.lateChanges(moved), [{ symbol: 'A', added: 8 }])
})

test('colour strength runs from -1 to 1 and stops at the limit', () => {
  assert.equal(logic.strength(0.2, 0.4), 0.5)
  assert.equal(logic.strength(-3, 0.4), -1)
  assert.equal(logic.strength(null, 0.4), 0)
})

// ---- Choosing a period ----

test('a period is one month, three months, or the financial year from April', () => {
  assert.deepEqual(logic.periodMonths('2026-11', '1'), ['2026-11'])
  assert.deepEqual(logic.periodMonths('2026-01', '3'), ['2025-11', '2025-12', '2026-01'])
  assert.deepEqual(logic.periodMonths('2026-06', 'fy'), ['2026-04', '2026-05', '2026-06'])
  assert.equal(logic.periodMonths('2026-02', 'fy')[0], '2025-04')
})

test('a period is named by its first and last month', () => {
  assert.equal(logic.periodName(['2026-11']), 'Nov 2026')
  assert.equal(logic.periodName(['2026-09', '2026-10', '2026-11']), 'Sep to Nov 2026')
  assert.equal(logic.periodName(['2025-12', '2026-01']), 'Dec 2025 to Jan 2026')
})

// Two years of months: 100 a month in 2025, 120 in 2026 up to November.
const everyMonth = (value2025, value2026) => [
  ...Array.from({ length: 12 }, (_, i) => month(`2025-${String(i + 1).padStart(2, '0')}`, value2025(i))),
  ...Array.from({ length: 11 }, (_, i) => month(`2026-${String(i + 1).padStart(2, '0')}`, value2026(i))),
]
const flat = everyMonth(() => 100, () => 120)

test('a period is measured against the same months last year and the period just before', () => {
  const months = [...flat.slice(0, -1), month('2026-11', 180)]
  const one = logic.measure(months, '2026-11', '1')
  assert.deepEqual([one.value, one.before], [180, 100])
  assert.ok(Math.abs(one.on_year - 0.8) < 1e-9 && Math.abs(one.on_previous - 0.5) < 1e-9)
  const three = logic.measure(months, '2026-11', '3')
  assert.deepEqual([three.value, three.before], [420, 300])
  assert.ok(Math.abs(three.on_previous - (420 / 360 - 1)) < 1e-9)
})

test('a financial year has no period just before to compare with', () => {
  const measured = logic.measure(flat, '2026-11', 'fy')
  assert.equal(measured.value, 960)
  assert.equal(measured.on_previous, null)
})

test('a period with a month missing is unknown, not smaller', () => {
  const months = flat.map((m) => (m.month === '2026-10' ? { ...m, value: null } : m))
  assert.equal(logic.measure(months, '2026-11', '3').value, null)
  assert.equal(logic.measure(flat, '2025-06', '1').on_year, null)
})

const firm = (symbol, months) => ({ symbol, name: symbol, trend: months.map((m) => m.value) })
const india = {
  month: '2026-11', months: [...everyMonth(() => 1000, () => 1200), month('2026-12', 10, false)],
  sectors: [{ name: 'Autos', companies: [firm('UP', everyMonth(() => 100, () => 180)), firm('DOWN', everyMonth(() => 300, () => 240))] }],
}

test('each company gets its share, its share gained and its part of the market growth', () => {
  const { name, total, companies: [up, down] } = logic.standing(india, '2026-11', '1')
  assert.equal(name, 'Nov 2026')
  assert.equal(total.value, 1200)
  assert.ok(Math.abs(up.share - 0.15) < 1e-9 && Math.abs(up.share_gained - 0.05) < 1e-9 && Math.abs(up.contribution - 0.08) < 1e-9)
  assert.ok(Math.abs(down.share_gained + 0.1) < 1e-9 && Math.abs(down.contribution + 0.06) < 1e-9)
  assert.equal(up.sector, 'Autos')
})

test('a company without last year has no share gained', () => {
  const fresh = { ...india, sectors: [{ name: 'Autos', companies: [firm('NEW', everyMonth(() => null, () => 5))] }] }
  const [only] = logic.standing(fresh, '2026-11', '1').companies
  assert.deepEqual([only.value, only.year_on_year, only.share_gained, only.contribution], [5, null, null, null])
})

test('the headlines say the market, the biggest rise and fall in vehicles, and electric', () => {
  const lines = logic.headlines(logic.standing(india, '2026-11', '3'), { name: 'Electric', share: 0.08, before: 0.05 }, vahan)
  assert.deepEqual(lines, [
    { text: 'India registered 3,600 vehicles in Sep to Nov 2026, +20.0% on last year' },
    { symbol: 'UP', text: 'UP added the most: +240 vehicles (+80.0%)' },
    { symbol: 'DOWN', text: 'DOWN lost the most: -180 vehicles (-20.0%)' },
    { text: 'Electric is 8.0% of registrations, up from 5.0% a year ago' },
  ])
})

test('headlines leave out what is not known', () => {
  const lines = logic.headlines(logic.standing(india, '2025-11', '1'), null, vahan)
  assert.deepEqual(lines, [{ text: 'India registered 1,000 vehicles in Nov 2025' }])
})

test('Diwali in a different month from last year is pointed out, unless the period holds both', () => {
  assert.match(logic.festivalNote('2026-11', '1'), /Diwali was in Oct 2025 and Nov 2026/)
  assert.match(logic.festivalNote('2026-10', '1'), /Diwali/)
  assert.equal(logic.festivalNote('2026-11', '3'), null)
  assert.match(logic.festivalNote('2026-10', '3'), /Diwali/)
  assert.equal(logic.festivalNote('2026-06', '1'), null)
  assert.equal(logic.festivalNote('2026-11', 'fy'), null)
})

test('family shares can be taken for a period and the year before it', () => {
  const rows = [{ name: 'PURE EV', series: flat.map((m) => ({ ...m, value: m.month < '2026' ? 10 : 30 })) }, { name: 'PETROL', series: flat.map((m) => ({ ...m, value: 90 })) }]
  const [petrol, electric] = logic.familyStanding(rows, fuelFamily, '2026-11', '3')
  assert.equal(petrol.name, 'Petrol')
  assert.deepEqual([electric.share, electric.before], [0.25, 0.1])
  assert.equal(logic.familyStanding(rows, fuelFamily, '2025-11', '3')[0].before, null)
})

const kinds = (months) => logic.standouts({ ...india, sectors: [{ name: 'Autos', companies: [firm('X', months)] }] }, '2026-11', 'India').map((s) => s.text)

test('a first fall after many rises stands out', () => {
  assert.ok(kinds(everyMonth(() => 100, (i) => (i === 10 ? 90 : 120))).includes('First fall on last year after 10 rises'))
})

test('a first rise after many falls stands out', () => {
  assert.ok(kinds(everyMonth(() => 100, (i) => (i === 10 ? 110 : 80))).includes('First rise on last year after 10 falls'))
})

test('a long run of falls stands out, and a short one does not', () => {
  assert.ok(kinds(everyMonth(() => 100, (i) => (i > 5 ? 80 : 120))).includes('Down on last year 5 months running'))
  assert.ok(!kinds(everyMonth(() => 100, (i) => (i > 8 ? 80 : 120))).some((text) => text.includes('running')))
})

test('the highest and lowest share of all months held stand out', () => {
  assert.ok(kinds(everyMonth(() => 100, (i) => (i === 10 ? 300 : 120))).includes('Highest share of India in 23 months: 25.00%'))
  assert.ok(kinds(everyMonth(() => 100, (i) => (i === 10 ? 60 : 120))).includes('Lowest share of India in 23 months: 5.00%'))
})

test('nothing stands out from a short history', () => {
  const short = { month: '2026-02', months: [month('2026-01', 10), month('2026-02', 20)], sectors: [{ name: 'Autos', companies: [{ symbol: 'X', trend: [1, 9] }] }] }
  assert.deepEqual(logic.standouts(short, '2026-02', 'India'), [])
})

test('comparing sets both lines to 100 at the first month they share', () => {
  const { months, lines } = logic.indexed([[month('2026-01', null), month('2026-02', 50), month('2026-03', 100)], [month('2026-01', 5), month('2026-02', 10), month('2026-03', 5)]])
  assert.deepEqual(months, ['2026-02', '2026-03'])
  assert.deepEqual(lines, [[100, 200], [100, 50]])
})

test('comparing leaves out the month still running', () => {
  assert.deepEqual(logic.indexed([[month('2026-01', 5), month('2026-02', 1, false)]]).months, ['2026-01'])
})

// ---- More than one feed ----

test('headlines use the words of the feed on show', () => {
  const flights = { market_short: 'India', done: 'flew', unit: 'passengers', measure: 'Passengers' }
  const lines = logic.headlines(logic.standing(india, '2026-11', '1'), null, flights).map((line) => line.text)
  assert.equal(lines[0], 'India flew 1,200 passengers in Nov 2026, +20.0% on last year')
  assert.equal(lines[1], 'UP added the most: +80 passengers (+80.0%)')
})

const feeds = [
  { id: 'a', name: 'Vehicle registrations', category: 'Autos', source: 'VAHAN', status: { companies: [{ symbol: 'MARUTI', name: 'Maruti Suzuki' }] } },
  { id: 'b', name: 'Air passengers', category: 'Travel', source: 'DGCA', status: null },
]
const found = (words) => logic.searchFeeds(feeds, words).map((feed) => feed.id)

test('feeds can be found by name, category, source or a company they cover', () => {
  assert.deepEqual(found(''), ['a', 'b'])
  assert.deepEqual(found('air'), ['b'])
  assert.deepEqual(found('TRAVEL'), ['b'])
  assert.deepEqual(found('vahan'), ['a'])
  assert.deepEqual(found('maruti'), ['a'])
  assert.deepEqual(found('nothing like it'), [])
})

test('every word of a search has to match', () => {
  assert.deepEqual(found('autos maruti'), ['a'])
  assert.deepEqual(found('travel maruti'), [])
})

test('a number finds its feed, and only that one', () => {
  const list = [{ id: 'a', number: 1, name: 'Autos', about: 'Form 5 filings' }, { id: 'b', number: 5, name: 'US filings' }, { id: 'c', number: 15, name: 'Trade' }]
  const ids = (words) => logic.searchFeeds(list, words).map((f) => f.id)
  assert.deepEqual(ids('5'), ['b'])
  assert.deepEqual(ids('feed 5'), ['b'])
  assert.deepEqual(ids('15 trade'), ['c'])
  assert.deepEqual(ids('5 autos'), [])
  assert.deepEqual(ids('99'), [])
})

test('a feed is named with its number', () => {
  assert.equal(logic.feedName({ number: 5, name: 'SEC filings' }), '5 · SEC filings')
})

test('a view that shows another feed names both', () => {
  const ppac = { id: 'ppac', number: 4, name: 'Oil and gas' }
  const list = [{ id: 'filings', number: 2, name: 'Company filings', part_of: { feed: 'ppac', view: 'company' } }, ppac]
  assert.equal(logic.shownFeeds(list, ppac, 'desk'), '4 · Oil and gas')
  assert.equal(logic.shownFeeds(list, ppac, 'company'), '4 · Oil and gas / 2 · Company filings')
})

test('moving to another feed keeps the replay time, or opens at the first collection if it starts later', () => {
  const runs = ['2026-12-10T20:00:00+05:30', '2026-12-12T20:00:00+05:30', '2026-12-20T20:00:00+05:30'].map((as_of) => ({ as_of }))
  assert.equal(logic.runAt(runs, '2026-12-13T20:00:00+05:30'), 1)
  assert.equal(logic.runAt(runs, '2026-12-12T20:00:00+05:30'), 1)
  assert.equal(logic.runAt(runs, null), 2)
  assert.equal(logic.runAt(runs, '2026-12-01T20:00:00+05:30'), 0)
})

// ---- The page as a whole ----

test('every name one page file takes from another is really there', async () => {
  const folder = new URL('../openbb_vahan/openbb_vahan/static/', import.meta.url)
  for (const file of readdirSync(folder).filter((name) => name.endsWith('.js'))) {
    for (const [, names, from] of readFileSync(new URL(file, folder), 'utf8').matchAll(/^import \{([^}]*)\} from '(.*)'/gm)) {
      const given = await import(new URL(from, folder))
      for (const name of names.split(',').map((text) => text.trim()).filter(Boolean)) assert.ok(name in given, `${file} needs ${name} from ${from}`)
    }
  }
})

// ---- Strategy Analytics: our gold paper trading -------------------------------------------------

const none = { trades: 0, wins: 0, win_rate: null, gross: null, fees: null, net: null, average: null, best: null, worst: null, profit_factor: null, max_drawdown: null }
const nothing = { dataset: 'someone/gold', version: null, read_at: '2026-12-28 12:02:00', problem: null, stale: false, last_candle: '2026-12-28 12:00:00',
  account: null, trades: [], not_counted: [], signals: [], total: none, by_setup: [], curve: [], backtest: null, missing: [] }
const trade = { trade_id: 'k1', setup: 'Elephant', side: 'long', status: 'filled', grade: 'F', entry_time: '2026-12-28 09:05:00', exit_time: '2026-12-28 09:30:00', qty: 0.2,
  entry: 3600, exit: 3620, initial_stop: 3590, exit_reason: 'ma8', reason: '', funding: 0.01, gross: 4, fees: 0.8, net: 3.2 }
const total = { trades: 2, wins: 1, win_rate: 0.5, gross: 2, fees: 1.6, net: 0.4, average: 0.2, best: 3.2, worst: -2.8, profit_factor: 1.142857, max_drawdown: 2.8 }
const results = { ...nothing, total, trades: [{ ...trade, trade_id: 'k2', setup: 'Colour Change', side: 'short', grade: null, exit_time: '2026-12-28 10:40:00', net: -2.8, gross: -2, funding: null, initial_stop: null }, trade],
  not_counted: [{ ...trade, trade_id: '2026-12-28 11:00:00|long', status: 'not_filled', entry_time: '', reason: 'daily loss limit reached' }],
  signals: [{ time: '2026-12-28 09:05:02', event: 'ENTRY', side: 'long', setup: 'Elephant', reason: '', detail: '', price: 3600, stop: 3590 }],
  by_setup: [{ ...total, setup: 'Elephant', trades: 1, net: 3.2, win_rate: 1, average: 3.2 }],
  curve: [{ time: '2026-12-28 09:30:00', net: 3.2, drawdown: 0 }, { time: '2026-12-28 10:40:00', net: 0.4, drawdown: -2.8 }],
  account: { time: '2026-12-28 12:00:20', side: 'long', status: 'ok', qty: 0.2, avg_entry: 3600, price: 3610, stop: 3590, open_pnl: 2, today_pnl: 1.6, at_stop: -2 },
  backtest: { ...total, trades: 53, wins: 15, win_rate: 15 / 53, gross: 11.87, fees: 48.45, net: -36.58, average: -0.69, first: '2026-08-01', last: '2026-08-08', by_setup: [] } }

const strategyPage = (address, data = results) => strategy.render(strategy.open(address), data)
const words = (html) => html.replace(/<title>.*?<\/title>/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')
const shows = (html, ...texts) => texts.forEach((text) => assert.ok(words(html).includes(text), `missing: ${text}\nin: ${words(html)}`))
const VIEWS = ['#live/open-position', '#live/closed-trades', '#live/not-counted', '#live/signals', '#analytics/profit', '#analytics/by-setup', '#analytics/against-backtest', '#risk/drawdown']

test('strategy: it opens on the open position, also for an unknown address', () => {
  for (const address of ['', '#nowhere', '#live/nowhere', '#constructor', '#live/constructor']) assert.deepEqual(strategy.open(address), { page: 'live', view: 'open-position' })
})

test('strategy: money and numbers carry their sign, and unknown is a dash', () => {
  assert.equal(strategy.money(3.2), '+3.20')
  assert.equal(strategy.money(-2804.5), '−2,804.50')
  assert.equal(strategy.money(0), '0.00')
  assert.equal(strategy.money(-0.001), '0.00')
  assert.equal(strategy.money(null), '–')
  assert.equal(strategy.plain(null), '–')
  assert.equal(strategy.plain(3600), '3,600')
})

test('strategy: every page says it is a demo and what the numbers are', () => {
  for (const view of VIEWS) shows(strategyPage(view), 'Demo account', 'Net after fees +0.40 USDT', 'Finished trades 2', 'Win rate 50%', 'Today +1.60 USDT', 'Last candle 28 Dec, 12:00 IST')
})

test('strategy: the open position', () => {
  shows(strategyPage('#live'), 'Long 0.2 PAXG', 'Entry 3,600', 'Price 3,610', 'Stop 3,590', 'Open profit or loss +2.00 USDT', 'If the stop is hit −2.00 USDT', 'As of 28 Dec, 12:00 IST')
  shows(strategyPage('#live', { ...results, account: { ...results.account, side: 'flat', qty: 0 } }), 'No open position')
  shows(strategyPage('#live', nothing), 'No account data yet')
  shows(strategyPage('#live', { ...results, account: { ...results.account, side: null, status: 'partial' } }), 'Bybit did not give the position')
})

test('strategy: a partly read account says so', () => {
  shows(strategyPage('#live', { ...results, account: { ...results.account, status: 'partial', today_pnl: null } }), 'Today –', 'Some values could not be read')
})

test('strategy: finished trades with their real prices and costs', () => {
  shows(strategyPage('#live/closed-trades'), '28 Dec, 09:05 28 Dec, 09:30 Elephant Long F 0.2 3,600 3,620 ma8 +4.00 0.80 +3.20 −0.01', 'Colour Change Short –')
  shows(strategyPage('#live/closed-trades', nothing), 'No finished trades yet')
})

test('strategy: entries that are not counted say why', () => {
  shows(strategyPage('#live/not-counted'), '2026-12-28 11:00:00|long', 'Not filled', 'daily loss limit reached')
})

test('strategy: signals', () => {
  shows(strategyPage('#live/signals'), '28 Dec, 09:05 ENTRY Elephant Long 3,600 3,590')
  shows(strategyPage('#live/signals', nothing), 'No signals yet')
})

test('strategy: profit is drawn trade by trade from zero', () => {
  const html = strategyPage('#analytics')
  shows(html, 'Profit after fees', 'Gross +2.00 USDT', 'Fees 1.60 USDT', 'Average trade +0.20 USDT', 'Best trade +3.20', 'Worst trade −2.80', 'Profit factor 1.14')
  assert.equal(html.match(/<polyline[^>]+points="([^"]+)"/)[1], '0,100 200,0 400,87.5')
  assert.match(html, /<title>28 Dec, 10:40: \+0\.40 USDT<\/title>/)
  shows(strategyPage('#analytics', nothing), 'No finished trades yet')
  assert.doesNotMatch(strategyPage('#analytics', nothing), /<svg/)
})

test('strategy: a flat line is still drawn', () => {
  assert.doesNotMatch(strategyPage('#analytics', { ...results, curve: [{ time: '2026-12-28 09:30:00', net: 0, drawdown: 0 }] }), /NaN|Infinity/)
})

test('strategy: results by setup', () => shows(strategyPage('#analytics/by-setup'), 'Elephant 1 100% +3.20 +3.20'))

test('strategy: demo beside the backtest, compared per trade, with a warning while there are few', () => {
  const html = strategyPage('#analytics/against-backtest')
  shows(html, 'Backtest 1 Aug to 8 Aug 2026', 'Net per trade +0.20 −0.69', 'Fees per trade 0.80 0.91', 'Win rate 50% 28%', 'Trades 2 53', 'Too few demo trades to compare')
  assert.ok(!words(strategyPage('#analytics/against-backtest', { ...results, total: { ...total, trades: 30 } })).includes('Too few'))
  shows(strategyPage('#analytics/against-backtest', { ...results, backtest: null }), 'No backtest file yet')
})

test('strategy: drawdown', () => {
  const html = strategyPage('#risk')
  shows(html, 'Largest fall 2.80 USDT', 'Now below best by 2.80 USDT', 'Worst trade −2.80')
  assert.equal(html.match(/<polyline[^>]+points="([^"]+)"/)[1], '0,0 200,0 400,100')
})

test('strategy: old data and problems are said on every page', () => {
  for (const view of VIEWS) {
    shows(strategyPage(view, { ...results, stale: true }), 'No new candle for more than 15 minutes')
    shows(strategyPage(view, { ...results, problem: 'Hugging Face could not be read' }), 'Hugging Face could not be read', 'Showing data from 28 Dec, 12:02 IST')
    assert.ok(!words(strategyPage(view)).includes('Showing data from'))
  }
  shows(strategyPage('#live', { ...nothing, read_at: null, problem: 'no token' }), 'no token', 'Nothing has been read yet')
})

test('strategy: files that have not arrived are named', () => {
  shows(strategyPage('#live', { ...nothing, missing: ['gold/account.csv'] }), 'Not in the dataset yet: gold/account.csv')
})

test('strategy: with no dataset it says how to connect, and shows no numbers', () => {
  const html = strategyPage('#live', { dataset: null })
  shows(html, 'Not connected', '--gold-dataset')
  assert.doesNotMatch(html, / USDT|<table|class="strip"/)
  shows(strategyPage('#live', null), 'Loading')
  shows(strategyPage('#live', { failed: 'The dashboard server did not answer' }), 'The dashboard server did not answer')
})

test('strategy: text from the files cannot become part of the page', () => {
  const bad = '<img src=x onerror=alert(1)>"\''
  const rows = { ...trade, trade_id: bad, setup: bad, side: bad, grade: bad, exit_reason: bad, reason: bad, exit_time: bad, entry_time: bad }
  const nasty = { ...results, problem: bad, missing: [bad], stale: true, last_candle: bad, read_at: bad, trades: [rows], not_counted: [{ ...rows, status: bad }], by_setup: [{ ...total, setup: bad }],
    curve: [{ time: bad, net: 1, drawdown: 0 }], signals: [{ time: bad, event: bad, side: bad, setup: bad, reason: bad, detail: bad, price: 1, stop: 1 }], account: { ...results.account, side: bad, time: bad }, backtest: { ...results.backtest, first: bad, last: bad } }
  for (const view of VIEWS) assert.doesNotMatch(strategyPage(view, nasty), /<img/)
  assert.doesNotMatch(strategyPage('#live', { failed: bad }), /<img/)
})

test('strategy: nothing needs inline styles or scripts, which the server refuses', () => {
  for (const view of VIEWS) assert.doesNotMatch(strategyPage(view), /\sstyle=|\son\w+=|<script/)
})

test('strategy: it asks only our own server, and there is no sample data left', () => {
  const folder = new URL('../openbb_vahan/openbb_vahan/static/strategy/', import.meta.url)
  const files = readdirSync(folder)
  assert.ok(!files.includes('data.js'))
  for (const file of files) assert.doesNotMatch(readFileSync(new URL(file, folder), 'utf8'), /XMLHttpRequest|WebSocket|EventSource|https?:|BANKNIFTY|₹/, file)
})

test('strategy: every link leads somewhere with something to see, and the name leads back', () => {
  assert.match(strategyPage('#live'), /<a class="brand" href="\.\.\/"/)
  const links = new Set(VIEWS.flatMap((view) => [...strategyPage(view).matchAll(/href="(#[^"]+)"/g)].map((m) => m[1])))
  assert.deepEqual([...links].sort(), [...VIEWS].sort())
  for (const link of links) {
    assert.equal(`#${strategy.open(link).page}/${strategy.open(link).view}`, link)
    assert.match(strategyPage(link), new RegExp(`href="${link}" aria-current="page"`))
  }
})

test('strategy: before the first upload it waits, and does not say that trading stopped', () => {
  const empty = { ...nothing, stale: true, last_candle: null, missing: ['gold/account.csv', 'gold/timing.csv'] }
  for (const view of VIEWS) {
    const html = strategyPage(view, empty)
    shows(html, 'Waiting for data from the gold server')
    assert.doesNotMatch(html, /may have stopped|Not in the dataset yet|No account data|No finished trades/)
  }
  shows(strategyPage('#live', { ...empty, problem: 'Hugging Face could not be read' }), 'Hugging Face could not be read')
  shows(strategyPage('#live', { ...empty, read_at: null, problem: 'no token' }), 'Nothing has been read yet')
})

test('strategy: the whole demo account is shown apart from the strategy result, with or without a position', () => {
  for (const change of [{}, { side: 'flat', qty: 0 }, { side: null }]) {
    shows(strategyPage('#live', { ...results, account: { ...results.account, ...change, equity: 12345.67 } }), 'Whole demo account: 12,345.67 USD. It also holds other coins, so it is not the strategy’s result.')
  }
  shows(strategyPage('#live', { ...results, account: { ...results.account, equity: null } }), 'Whole demo account: –')
})

test('strategy: funding paid is a minus and funding received a plus', () => {
  shows(strategyPage('#live/closed-trades', { ...results, trades: [{ ...trade, funding: -0.05 }] }), '+3.20 +0.05')
})

test('strategy: a fee that came back is not shown as a cost', () => {
  shows(strategyPage('#live/closed-trades', { ...results, trades: [{ ...trade, fees: -0.8 }] }), '+4.00 −0.80')
})

// ---- Feeds of many tables, such as oil and gas ----

const figure = (item, period, value, more = {}) => ({ item, period, value, period_type: 'month', is_total: false, ...more })

test('a number keeps every digit it was printed with', () => {
  assert.equal(figures.exact(2.2923131297), '2.2923131297')
  assert.equal(figures.exact(12943.79232545), '12,943.79232545')
  assert.equal(figures.exact(0), '0')
})

test('a blank is a dash, never zero', () => {
  assert.equal(figures.exact(null), '–')
})

test('a year that starts in another month has its own name and kind', () => {
  assert.equal(figures.periodName('2024-09 to 2025-08', 'year'), 'Sep 2024 to Aug 2025')
  const rows = [2024, 2026].map((y) => ({ item: 'A', period: `${y - 1}-09 to ${y}-08`, period_type: 'year', value: y }))
  assert.deepEqual(figures.kindsOf(rows), { year: 'Years' })
  assert.deepEqual(figures.lineOf(rows).values, [2024, null, 2026])
})

test('only companies with the same accounting standard are ranked together', () => {
  const rows = [['A', 'IFRS'], ['B', 'US GAAP'], ['C', 'IFRS']].map(([item, standard]) => ({ item, standard }))
  assert.deepEqual(figures.alike(rows, 'A').map((row) => row.item), ['A', 'C'])
  assert.deepEqual(figures.alike([{ item: 'A' }, { item: 'B' }], 'A').length, 2)
})

test('a feed can say what to show first, until something is picked', () => {
  const start = { item: 'A', kind: 'financial year' }
  assert.deepEqual(figures.wantedOf({ item: '', kind: '', period: '' }, start), { item: 'A', kind: 'financial year', period: '' })
  assert.deepEqual(figures.wantedOf({ item: 'B', kind: '', period: '' }, start), { item: 'B', kind: 'financial year', period: '' })
  assert.deepEqual(figures.wantedOf({ item: 'B', kind: '' }, undefined), { item: 'B', kind: '' })
})

test('a headline names its month or its financial year, and opens that kind', () => {
  const line = { title: 'Revenue', table: 'revenue', item: 'A', unit: 'dollars', period_type: 'financial year', period: '2011-12' }
  assert.equal(figures.headlineName(line), 'Revenue, FY 2011-12')
  assert.equal(figures.headlineName({ ...line, period_type: 'month' }), 'Revenue, Dec 2011')
  assert.deepEqual(figures.headlinePick(line), { dataset: 'revenue', unit: 'dollars', item: 'A', kind: 'financial year' })
})

test('periods are named in words', () => {
  assert.equal(figures.periodName('2026-11'), 'Nov 2026')
  assert.equal(figures.periodName('2025-26'), 'FY 2025-26')
  assert.equal(figures.periodName('2026-04-01'), '01 Apr 2026')
  assert.equal(figures.periodName('2026-07 to 2026-09'), 'Jul to Sep 2026')
  assert.equal(figures.periodName('2025-10 to 2026-03'), 'Oct 2025 to Mar 2026')
})

test('a year like 2011-12 is a financial year when the source says so, and a month otherwise', () => {
  assert.equal(figures.periodName('2011-12', 'financial year'), 'FY 2011-12')
  assert.equal(figures.periodName('2011-12', 'month'), 'Dec 2011')
})

test('short names of fuels are explained, and others are left as printed', () => {
  assert.equal(figures.itemName('HSD', ppac.items), 'Diesel (HSD)')
  assert.equal(figures.itemName('Import: MS', ppac.items), 'Import: Petrol (MS)')
  assert.equal(figures.itemName('BPCL-KOCHI, KERALA', ppac.items), 'BPCL-KOCHI, KERALA')
})

test('a month that is missing is a gap in the line, not a zero', () => {
  const line = figures.lineOf([figure('A', '2026-01', 5), figure('A', '2025-11', 3)])
  assert.deepEqual(line, { periods: ['2025-11', '2025-12', '2026-01'], values: [3, null, 5] })
})

test('missing quarters and financial years are gaps too', () => {
  const quarter = (period, value) => figure('A', period, value, { period_type: 'quarter' })
  assert.deepEqual(figures.lineOf([quarter('2025-04 to 2025-06', 1), quarter('2025-10 to 2025-12', 2)]),
    { periods: ['2025-04 to 2025-06', '2025-07 to 2025-09', '2025-10 to 2025-12'], values: [1, null, 2] })
  const year = (period, value) => figure('A', period, value, { period_type: 'financial year' })
  assert.deepEqual(figures.lineOf([year('2013-14', 1), year('2015-16', 2)]), { periods: ['2013-14', '2014-15', '2015-16'], values: [1, null, 2] })
})

test('half years are half a year apart', () => {
  const half = (period, value) => figure('A', period, value, { period_type: 'half year' })
  assert.deepEqual(figures.lineOf([half('2025-04 to 2025-09', 1), half('2026-04 to 2026-09', 2)]).periods,
    ['2025-04 to 2025-09', '2025-10 to 2026-03', '2026-04 to 2026-09'])
})

test('dates are shown as they are, because they need not be regular', () => {
  const day = (period, value) => figure('A', period, value, { period_type: 'date' })
  assert.deepEqual(figures.lineOf([day('2025-04-01', 1), day('2012-04-01', 2)]).periods, ['2012-04-01', '2025-04-01'])
})

test('the first item shown is the largest total, so India and not one company', () => {
  assert.equal(figures.firstItem([figure('GRAND TOTAL', '2026-11', 24038, { is_total: true }), figure('RIL TOTAL', '2026-11', 6272, { is_total: true }), figure('BLANK', '2026-11', null, { is_total: true })]), 'GRAND TOTAL')
})

test('the first item shown is the total with the latest figure', () => {
  assert.equal(figures.firstItem([figure('A', '2026-11', 1), figure('OLD TOTAL', '2025-01', 9, { is_total: true }), figure('TOTAL', '2026-11', 5, { is_total: true })]), 'TOTAL')
  assert.equal(figures.firstItem([figure('A', '2026-10', 1), figure('B', '2026-11', 1)]), 'B')
})

test('kinds of period are offered only if there are any', () => {
  assert.deepEqual(figures.kindsOf([figure('A', '2025-26', 1, { period_type: 'financial year' }), figure('A', '2026-11', 1)]), { month: 'Months', 'financial year': 'Financial years' })
})

test('a promise that is due and that nobody has checked says so', () => {
  assert.equal(figures.promiseStatus({ status: null }), 'due, result not checked yet')
  assert.equal(figures.promiseStatus({ status: 'met' }), 'met')
})

test('a period is over only when its last month is', () => {
  assert.equal(figures.isOver('2026-11', '2026-12-29T20:06:00+05:30'), true)
  assert.equal(figures.isOver('2026-12', '2026-12-29T20:06:00+05:30'), false)
  assert.equal(figures.isOver('2026-10 to 2026-12', '2026-12-29T20:06:00+05:30'), false)
  assert.equal(figures.isOver('2026-07 to 2026-09', '2026-12-29T20:06:00+05:30'), true)
  assert.equal(figures.isOver('2026-27', '2026-12-29T20:06:00+05:30', 'financial year'), false)
  assert.equal(figures.isOver('2025-26', '2026-12-29T20:06:00+05:30', 'financial year'), true)
  assert.equal(figures.isOver('2026-04-01', '2026-12-29T20:06:00+05:30', 'date'), true)
})

test('a figure is compared with the period before and the same one last year', () => {
  const rows = [figure('A', '2025-11', 50), figure('A', '2026-10', 80), figure('A', '2026-11', 100)]
  const found = figures.standingOf(rows, '2026-11')
  assert.deepEqual([found.value, found.on_previous, found.on_year], [100, 0.25, 1])
  assert.equal(found.before, 50)
  assert.equal(figures.standingOf(rows, '2026-10').before, null)
  assert.equal(found.row, rows[2])
})

test('a comparison with a blank, a zero or a gap is unknown', () => {
  const rows = [figure('A', '2025-11', 0), figure('A', '2026-10', null), figure('A', '2026-11', 100)]
  const found = figures.standingOf(rows, '2026-11')
  assert.deepEqual([found.on_previous, found.on_year], [null, null])
  assert.deepEqual([figures.standingOf([rows[2]], '2026-11').on_previous, figures.standingOf([rows[2]], '2026-11').on_year], [null, null])
})

test('quarters and financial years are compared with their own kind', () => {
  const quarter = (period, value) => figure('A', period, value, { period_type: 'quarter' })
  const quarters = [quarter('2025-04 to 2025-06', 10), quarter('2026-01 to 2026-03', 20), quarter('2026-04 to 2026-06', 30)]
  assert.deepEqual([figures.standingOf(quarters, '2026-04 to 2026-06').on_previous, figures.standingOf(quarters, '2026-04 to 2026-06').on_year], [0.5, 2])
  const years = [figure('A', '2024-25', 10, { period_type: 'financial year' }), figure('A', '2025-26', 15, { period_type: 'financial year' })]
  assert.deepEqual([figures.standingOf(years, '2025-26').on_previous, figures.standingOf(years, '2025-26').on_year], [0.5, 0.5])
})

test('dates are compared with the date before, and never with last year', () => {
  const day = (period, value) => figure('A', period, value, { period_type: 'date' })
  const found = figures.standingOf([day('2024-04-01', 10), day('2026-04-01', 20)], '2026-04-01')
  assert.deepEqual([found.on_previous, found.on_year], [1, null])
})

test('what is picked falls back to something the table has', () => {
  const datasets = [{ id: 'fuel', units: ['tonnes', 'litres'] }, { id: 'price', units: ['dollars'] }]
  assert.deepEqual(figures.tableOf(datasets, { dataset: 'price', unit: 'tonnes' }), { dataset: datasets[1], unit: 'dollars' })
  assert.deepEqual(figures.tableOf(datasets, { dataset: 'gone', unit: 'litres' }), { dataset: datasets[0], unit: 'litres' })
  const rows = [figure('A', '2026-11', 5), figure('B', '2026-11', 7, { is_total: true }), figure('A', '2026-12', 6), figure('B', '2026-12', 8, { is_total: true })]
  const now = '2026-12-29T20:06:00+05:30'
  assert.deepEqual(figures.pickedOf(rows, {}, now), { kind: 'month', item: 'B', period: '2026-11' })
  assert.deepEqual(figures.pickedOf(rows, { item: 'A', period: '2026-12', kind: 'quarter' }, now), { kind: 'month', item: 'A', period: '2026-12' })
  assert.deepEqual(figures.pickedOf(rows.slice(2), { item: 'Z', period: '1999-01' }, now), { kind: 'month', item: 'B', period: '2026-12' })
})

// ---- The same layout as vehicle registrations ----

const all = (period, value) => figure('ALL', period, value, { is_total: true })
const fy = (item, period, value, more = {}) => figure(item, period, value, { period_type: 'financial year', ...more })

test('parts have a share only if they add up to the printed total', () => {
  const rows = [figure('A', '2026-11', 60), figure('B', '2026-11', 40), figure('SUB', '2026-11', 60, { is_total: true }), all('2026-11', 100)]
  assert.equal(figures.totalOf(rows, '2026-11').value, 100)
  assert.equal(figures.totalOf([...rows.slice(0, 3), all('2026-11', 130)], '2026-11'), null)
  assert.equal(figures.totalOf([rows[0], all('2026-11', 60)], '2026-11'), null) // one part is not a mix
  assert.equal(figures.totalOf(rows.slice(0, 2), '2026-11'), null)
  assert.equal(figures.totalOf(rows, '2026-10'), null)
})

test('a total may differ from its parts by their rounding, and by no more', () => {
  const rows = (total) => [figure('A', '2026-11', 1.2), figure('B', '2026-11', 2.3), all('2026-11', total)]
  assert.equal(figures.totalOf(rows(3.6), '2026-11').value, 3.6)
  assert.equal(figures.totalOf(rows(3.7), '2026-11'), null)
})

test('each item has its growth, its share and its part of the growth of the total, biggest first', () => {
  const rows = [figure('A', '2025-11', 50), figure('B', '2025-11', 50), all('2025-11', 100), figure('A', '2026-11', 60), figure('B', '2026-11', 90), all('2026-11', 150)]
  const [b, a] = figures.itemsOf(rows, '2026-11')
  assert.deepEqual([b.item, b.value, b.before, b.on_year, b.share], ['B', 90, 50, 0.8, 0.6])
  assert.ok(Math.abs(b.share_gained - 0.1) < 1e-9 && Math.abs(b.contribution - 0.4) < 1e-9 && Math.abs(a.contribution - 0.1) < 1e-9)
  assert.deepEqual(b.trend, [50, null, null, null, null, null, null, null, null, null, null, null, 90])
})

test('items without a real total have growth and no share, and a blank is left out', () => {
  const [a, ...others] = figures.itemsOf([fy('A', '2024-25', 10), fy('A', '2025-26', 15), fy('B', '2025-26', null)], '2025-26')
  assert.deepEqual([a.on_year, a.share, a.share_gained, a.contribution, others.length], [0.5, null, null, null, 0])
})

test('a table that has only totals still lists them', () => {
  assert.deepEqual(figures.itemsOf([all('2026-11', 5)], '2026-11').map((row) => row.item), ['ALL'])
})

test('growth from a loss or from zero is unknown', () => {
  const grown = (before) => figures.standingOf([fy('A', '2024-25', before), fy('A', '2025-26', 15)], '2025-26').on_year
  assert.deepEqual([grown(-10), grown(0), grown(10)], [null, null, 0.5])
})

test('the growth grid has the twelve months of the picked year', () => {
  const rows = ['2025-03', '2026-02', '2026-11'].map((period) => figure('A', period, 1))
  assert.deepEqual(figures.columnsOf(rows, '2026-11').slice(0, 2).concat(figures.columnsOf(rows, '2026-11').at(-1)), ['2026-01', '2026-02', '2026-12'])
  assert.equal(figures.columnsOf(rows, '2025-03')[0], '2025-01')
})

test('the growth grid of other periods has the last twelve we hold, up to the picked one if that is older', () => {
  const rows = Array.from({ length: 15 }, (_, i) => fy('A', `${2011 + i}-${12 + i}`, i))
  assert.deepEqual([figures.columnsOf(rows, '2025-26').length, figures.columnsOf(rows, '2025-26')[0], figures.columnsOf(rows, '2025-26').at(-1)], [12, '2014-15', '2025-26'])
  assert.equal(figures.columnsOf(rows, '2012-13').at(-1), '2012-13')
})

test('quarters that begin in other months get no column beside these', () => {
  const quarter = (item, period) => figure(item, period, 1, { period_type: 'quarter' })
  const rows = [quarter('A', '2026-04 to 2026-06'), quarter('B', '2026-06 to 2026-08'), quarter('A', '2026-07 to 2026-09')]
  assert.deepEqual(figures.columnsOf(rows, '2026-07 to 2026-09'), ['2026-04 to 2026-06', '2026-07 to 2026-09'])
})

test('periods have short names for the head of a grid', () => {
  const names = [['2026-11', 'month'], ['2025-26', 'financial year'], ['2026-07 to 2026-09', 'quarter'], ['2025-09 to 2026-08', 'year'], ['2026-04-01', 'date']]
  assert.deepEqual(names.map(([period, kind]) => figures.shortPeriod(period, kind)), ['Nov', '25-26', 'Jul–Sep 26', 'to Aug 26', '01 Apr 26'])
})

test('months become a year beside the year before it, up to the picked year', () => {
  const rows = [figure('A', '2025-12', 1), figure('A', '2026-12', 2), figure('A', '2027-01', 3)]
  assert.deepEqual(figures.monthsOf(rows, '2026-12', '2027-01-02T01:00:00+05:30'), [month('2025-12', 1), month('2026-12', 2)])
  assert.equal(figures.monthsOf(rows, '2027-01', '2027-01-02T01:00:00+05:30').at(-1).complete, false)
})

test('what broke its own pattern is found by the same rules as for vehicles', () => {
  const run = (values) => values.map((value, i) => fy('A', `${2010 + i}-${11 + i}`, value))
  const said = (values) => figures.standoutsOf(run(values), `${2009 + values.length}-${10 + values.length}`, String).map((found) => found.text)
  assert.deepEqual(said([10, 11, 12, 13, 14, 12]), ['First fall on last year after 4 rises'])
  assert.deepEqual(said([10, 11, 12, 13, 14, 15]), ['Highest of the 6 years we hold: 15'])
  assert.deepEqual(said([15, 14, 13, 12, 11]), ['Down on last year 4 years running', 'Lowest of the 5 years we hold: 11'])
  assert.deepEqual(said([10, 11]), [])
})

test('a run does not reach across periods we do not hold', () => {
  const rows = [2010, 2011, 2012, 2013, 2014, 2020, 2021].map((y, i) => fy('A', `${y}-${y - 1999}`, 20 - i))
  assert.deepEqual(figures.standoutsOf(rows, '2021-22', String).map((found) => found.text), ['Lowest of the 7 years we hold: 14'])
})

test('an item with no figure for the period does not stand out', () => {
  const rows = Array.from({ length: 12 }, (_, i) => fy('A', `${2010 + i}-${11 + i}`, i + 1))
  assert.deepEqual(figures.standoutsOf(rows, '2025-26', String), [])
})

test('two items are compared from 100 at the first period both have above zero', () => {
  const a = [fy('A', '2022-23', -5), fy('A', '2023-24', 10), fy('A', '2024-25', 20)]
  const b = [fy('B', '2022-23', 5), fy('B', '2023-24', 50), fy('B', '2024-25', 25), fy('B', '2025-26', 9)]
  assert.deepEqual(figures.comparedOf(a, b), { periods: ['2023-24', '2024-25'], lines: [[100, 200], [100, 50]] })
  assert.deepEqual(figures.comparedOf(a, [fy('B', '2010-11', 5)]).periods, [])
  const gap = [fy('A', '2022-23', 10), fy('A', '2024-25', 20)]
  assert.deepEqual(figures.comparedOf(gap, gap), { periods: ['2022-23', '2023-24', '2024-25'], lines: [[100, null, 200], [100, null, 200]] })
})

test('the list of companies gives each one its own latest finished period, and those that stopped come last', () => {
  const now = '2027-01-02T01:00:00+05:30'
  const rows = [fy('A', '2025-26', 5, { standard: 'IFRS' }), fy('OLD', '2022-23', 7, { standard: 'IFRS' }), figure('PEER', '2025-09 to 2026-08', 9, { standard: 'US GAAP', period_type: 'year' }),
    fy('A', '2026-27', 6, { standard: 'IFRS' })]
  const groups = figures.everyoneOf([{ unit: 'dollars', rows }], 'financial year', '2025-26', now)
  assert.deepEqual(groups.map((g) => [g.standard, g.unit, g.items.map((row) => [row.item, row.period, row.value])]),
    [['IFRS', 'dollars', [['A', '2025-26', 5], ['OLD', '2022-23', 7]]], ['US GAAP', 'dollars', [['PEER', '2025-09 to 2026-08', 9]]]])
})

test('the list keeps every company of the picked one’s group, also those with another year-end', () => {
  const own = { standard: 'US GAAP', unit: 'dollars', items: [{ item: 'ACN', period: '2025-09 to 2026-08', value: 74 }] }
  const groups = [
    { standard: 'US GAAP', unit: 'dollars', items: [{ item: 'BIG', period: '2025-26', value: 90 }, { item: 'ACN', period: '2025-09 to 2026-08', value: 74 }, { item: 'CTSH', period: '2025-01 to 2025-12', value: 21 }] },
    { standard: 'IFRS', unit: 'dollars', items: [{ item: 'INFY', period: '2025-26', value: 20 }] },
  ]
  const names = (found) => found.map((group) => [group.standard, group.items.map((row) => row.item)])
  assert.deepEqual(names(figures.listedOf(own, groups)), [['US GAAP', ['BIG', 'ACN', 'CTSH']], ['IFRS', ['INFY']]])
})

test('the list shows the picked period, also where it is not over and so in no group yet', () => {
  const row = { item: 'A', period: '2026-27', value: 1, share: 0.5 }
  const listed = (items) => figures.listedOf({ standard: 'IFRS', unit: 'dollars', items: [row] }, items.length ? [{ standard: 'IFRS', unit: 'dollars', items }] : [])[0].items
  assert.deepEqual(listed([{ item: 'B', period: '2025-26', value: 2 }]).map((r) => r.item), ['A', 'B'])
  assert.equal(listed([{ item: 'A', period: '2026-27', value: 1 }])[0], row)
  assert.deepEqual(listed([]), [row])
})

test('a group of the same accounting standard in another unit stays apart', () => {
  const own = { standard: 'IFRS', unit: 'dollars', items: [{ item: 'A' }] }
  const found = figures.listedOf(own, [{ standard: 'IFRS', unit: 'rupees', items: [{ item: 'B' }] }])
  assert.deepEqual(found.map((group) => [group.unit, group.items.length]), [['dollars', 1], ['rupees', 1]])
})

test('a name in a group of one accounting standard does not repeat it', () => {
  assert.equal(figures.plainName({ item: 'Overseas peer: EPAM, US GAAP', standard: 'US GAAP' }, {}), 'Overseas peer: EPAM')
  assert.equal(figures.plainName({ item: 'HSD' }, ppac.items), 'Diesel (HSD)')
})

test('a company page opens on what the feed shows first, with its measures in the order of its tables', () => {
  const rows = [['Accenture', 'Earnings'], ['Infosys', 'Earnings'], ['Infosys', 'Revenue']].map(([company, measure]) => ({ company, measure, item: `${company}, IFRS`, value: 1, unit: 'x', period: '2025-26', period_type: 'financial year' }))
  const sec = { start: { item: 'Infosys, IFRS', kind: 'financial year' }, tables: { revenue: 'Revenue', eps: 'Earnings' }, companies: { Accenture: { symbol: 'ACN' } } }
  const opened = (picks, symbol = '') => { const { company, measures, measure } = figures.companyOf(rows, picks, symbol, sec); return [company, measures, measure] }
  assert.deepEqual(opened({}), ['Infosys', ['Revenue', 'Earnings'], 'Revenue'])
  assert.deepEqual(opened({}, 'ACN'), ['Accenture', ['Earnings'], 'Earnings'])
  assert.deepEqual(opened({ company: 'Accenture', measure: 'Revenue' }), ['Accenture', ['Earnings'], 'Earnings'])
  assert.equal(figures.companyOf(rows, {}, '', { tables: {}, companies: {} }).company, 'Accenture')
  const both = [{ ...rows[2], item: 'Infosys, company only' }, ...rows]
  const whose = (picks) => figures.companyOf(both, picks, '', sec).item
  assert.deepEqual([whose({}), whose({ filed: 'Infosys, company only' }), whose({ filed: 'Someone else' })], ['Infosys, IFRS', 'Infosys, company only', 'Infosys, IFRS'])
  assert.equal(figures.companyOf(both, {}, '', { tables: {}, companies: {} }).item, 'Accenture, IFRS')
})

test('an axis reaches below zero when there is a loss', () => {
  const [low, high] = logic.axisRange([-30, 50], true)
  assert.ok(low <= -30 && high >= 50)
  assert.deepEqual(logic.axisRange([0, 50], true), [0, 60])
})

// ---- The list of feeds ----

test('a feed that another one shows is listed right under it', () => {
  const list = [{ id: 'vahan' }, { id: 'filings', part_of: { feed: 'ppac', view: 'company' } }, { id: 'ppac' }]
  assert.deepEqual(logic.feedOrder(list).map((f) => f.id), ['vahan', 'ppac', 'filings'])
})

test('a feed whose parent is not in the list is still listed', () => {
  assert.deepEqual(logic.feedOrder([{ id: 'filings', part_of: { feed: 'ppac' } }]).map((f) => f.id), ['filings'])
})

test('a feed is found by the name of a table in it', () => {
  assert.deepEqual(logic.searchFeeds([{ ...ppac, id: 'ppac' }, { ...vahan, id: 'vahan' }], 'cooking gas').map((f) => f.id), ['ppac'])
})

test('failures told as one line still count as many', () => {
  assert.equal(logic.runStatus({ saved: 158, tried: 188, failures: ['30 other files: could not be read'], missing: [] }).text, '158 of 188 tables')
})

test('what is picked in a table survives in an address beside the settings of the frame', () => {
  const picks = { dataset: 'fuel_use', unit: '', period: '2026-10' }
  const address = new URLSearchParams({ feed: 'ppac', period: '3', ...figures.toAddress(picks) })
  assert.equal(address.get('period'), '3')
  assert.deepEqual(figures.fromAddress(address, { dataset: '', unit: '', period: '' }), picks)
})
