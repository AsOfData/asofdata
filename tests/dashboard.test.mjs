// The dashboard page's calculations. Run with: node --test tests/dashboard.test.mjs
import { readdirSync, readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import * as logic from '../openbb_vahan/openbb_vahan/static/logic.js'
import * as strategy from '../openbb_vahan/openbb_vahan/static/strategy/pages.js'

const month = (name, value, complete = true) => ({ month: name, value, complete })

// The feed's own description, the same file the server sends to the page.
const vahan = JSON.parse(readFileSync(new URL('../openbb_vahan/openbb_vahan/feed_pages/vahan.json', import.meta.url), 'utf8'))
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

// ---- Strategy Analytics: a page of made-up numbers ----------------------------------------------

const strategyPage = (address, choices) => strategy.render({ ...strategy.open(address), ...choices })
const words = (html) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')
const shows = (html, ...texts) => texts.forEach((text) => assert.ok(words(html).includes(text), `missing: ${text}`))

test('strategy: it opens on live performance, also for an unknown address', () => {
  for (const address of ['', '#nowhere', '#live/nowhere', '#constructor', '#live/constructor']) {
    assert.deepEqual(strategy.open(address), strategy.open('#live/active-positions'))
  }
})

test('strategy: live performance shows its strip, tabs and positions', () => {
  shows(strategyPage('#live'), 'Jane | Algo Analytics', 'NAV ₹12,47,850', 'Daily P&amp;L +₹18,250', 'Return +3.98%', 'Cash ₹2,15,420', 'Positions ₹10,32,430', 'Active 12', 'Total 127',
    'Active Positions All Trades Closed Trades Executions Audit Log',
    'Active MKT_Strategy_1 BANKNIFTY BUY ₹48,250 ₹48,890 25 +₹16,000 +3.2% A 09:15:23',
    'Active MKT_Strategy_2 MIDCPNIFTY SELL ₹12,850 ₹12,920 100 -₹7,000 -2.1% C 12:30:18')
})

test('strategy: analytics shows its strip, chart figures and side panels', () => {
  shows(strategyPage('#analytics'), 'Jane | Algo Analytics', 'Total Return +24.78%', 'Annualized +18.45%', 'Sharpe 1.42', 'Sortino 1.85', 'Max DD -8.5%', 'Volatility 15.2%', 'Beta 0.85',
    'Equity Curve Performance Metrics Benchmark Comparison Attribution Analysis', '1D 1W 1M 3M 1Y ALL', '₹12,47,850 Current NAV +₹2,47,850 Total P&amp;L', '127 Total Trades',
    'Tracking Error: 5.2%', 'Information Ratio: 1.24', 'Correlation (NIFTY): 0.72', 'Downside Deviation: 9.8%', 'Grade A +₹1,85,450', 'Grade B +₹78,200', 'Grade C -₹15,800', '45 Avg Days/Trade', '-3 Worst Month', '67%', '₹3,250')
})

test('strategy: risk management shows its own menu, alerts and limits', () => {
  shows(strategyPage('#risk'), 'Jane | Risk Management', 'Portfolio VaR -₹32,450', 'Current DD -2.4%', 'Position Size 82.7%', 'Drawdown Analysis Risk Controls VaR Analysis Stress Testing Correlation Matrix',
    'Risk Controls Position Limits Loss Limits Exposure Limits Correlation Limits Settings Risk Parameters Alerts', '45 days Max Duration', '12 days Current Duration', 'VaR Threshold 99% VaR approaching limit',
    'Calmar Ratio: 2.17', 'Position Exposure 82.7% Limit: 85%', 'Daily Loss Limit ₹12,450 Limit: ₹50,000', 'VaR Utilization ₹32,450', 'Sector Concentration 45%')
})

test('strategy: reports shows its own menu, filters and list', () => {
  shows(strategyPage('#reports'), 'Jane | Report Center', 'Total Reports 247', 'Generated Today 12', 'Storage Used 2.4GB', 'Avg Gen Time 3.2s', 'All Reports Performance Risk Analysis Attribution Scheduled',
    'Report Types Performance Reports Risk Reports Attribution Analysis Custom Reports Settings Templates Scheduling Distribution', 'Apply Filters',
    'Monthly Performance Report - Dec 2024 Performance All Strategies Dec 2024 2024-12-31 23:59 Ready 2.4 MB View Download Share', 'Daily Trading Summary Summary MKT_Strategy_2 2024-12-31 Scheduled: 18:00 Generating - Cancel')
})

test('strategy: every link on every page leads somewhere with something to see', () => {
  const seen = new Set()
  const visit = (address) => {
    if (seen.has(address)) return
    seen.add(address)
    const at = strategy.open(address)
    assert.equal(`#${at.page}/${at.view}`, address)
    const html = strategy.render(at)
    assert.ok(!/undefined|NaN|\[object/.test(html), address)
    assert.equal((html.match(/aria-current="page"/g) ?? []).length >= 1, true, `nothing is marked as open: ${address}`)
    assert.match(html, /<table|class="chart/, address)
    for (const [, next] of html.matchAll(/href="(#[^"]+)"/g)) visit(next)
  }
  visit('#live/active-positions')
  assert.ok(seen.size > 30)
})

test('strategy: positions can be filtered by strategy, grade and symbol together', () => {
  const symbols = (filters) => strategy.positions(filters).map((row) => row.symbol)
  assert.equal(symbols({}).length, 5)
  assert.deepEqual(symbols({ strategy: 'MKT_Strategy_2' }), ['FINNIFTY', 'MIDCPNIFTY'])
  assert.deepEqual(symbols({ strategy: 'MKT_Strategy_1', grade: 'B' }), ['NIFTY', 'SENSEX'])
  assert.deepEqual(symbols({ symbol: 'NIFTY' }), ['NIFTY'])
  shows(strategyPage('#live', { filters: { strategy: 'MKT_Strategy_2', grade: 'B' } }), 'No positions match')
})

test('strategy: reports can be filtered by type, strategy, status and date', () => {
  const names = (filters) => strategy.reports(filters).map((row) => row.name)
  assert.equal(names({}).length, 4)
  assert.deepEqual(names({ type: 'Risk' }), ['Risk Analysis - Weekly Summary'])
  assert.deepEqual(names({ strategy: 'MKT_Strategy_2', status: 'Generating' }), ['Daily Trading Summary'])
  assert.deepEqual(names({ from: '2024-12-30', to: '2024-12-30' }), ['Risk Analysis - Weekly Summary'])
})

test('strategy: the name leads back to the main dashboard', () => {
  assert.match(strategyPage('#live'), /<a class="brand" href="\.\.\/"/)
})

test('strategy: chosen filters stay chosen', () => {
  assert.match(strategyPage('#live', { filters: { grade: 'B' } }), /<option value="B" selected>/)
  assert.match(strategyPage('#reports', { filters: { from: '2024-12-30' } }), /value="2024-12-30"/)
})

test('strategy: each range draws its own line, and marks its button', () => {
  for (const [address, ranges, usual] of [['#analytics', ['1D', '1W', '1M', '3M', '1Y', 'ALL'], '1M'], ['#risk', ['1M', '3M', '1Y', 'ALL'], '3M']]) {
    const lines = ranges.map((range) => strategyPage(address, { range }).match(/<polyline[^>]+points="([^"]+)"/)[1])
    assert.equal(new Set(lines).size, ranges.length)
    assert.match(strategyPage(address), new RegExp(`aria-pressed="true"[^>]*>${usual}<`))
  }
})

test('strategy: nothing needs inline styles or scripts, which the server refuses', () => {
  for (const address of ['#live', '#analytics', '#risk', '#reports']) assert.doesNotMatch(strategyPage(address), /\sstyle=|\son\w+=|<script/)
})

test('strategy: it asks no server for anything', () => {
  const folder = new URL('../openbb_vahan/openbb_vahan/static/strategy/', import.meta.url)
  for (const file of readdirSync(folder)) assert.doesNotMatch(readFileSync(new URL(file, folder), 'utf8'), /fetch\(|XMLHttpRequest|WebSocket|EventSource|\/api\/|https?:/, file)
})
