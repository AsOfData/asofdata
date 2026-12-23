// The dashboard page's calculations. Run with: node --test tests/dashboard.test.mjs
import assert from 'node:assert/strict'
import { test } from 'node:test'

import * as logic from '../openbb_vahan/openbb_vahan/static/logic.js'

const month = (name, value, complete = true) => ({ month: name, value, complete })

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
  for (const [name, family] of Object.entries(families)) assert.equal(logic.fuelFamily(name), family, name)
})

test('vehicle names become plain families', () => {
  const families = {
    'TWO WHEELER(NT)': 'Two-wheelers', 'THREE WHEELER(T)': 'Three-wheelers', 'LIGHT MOTOR VEHICLE': 'Cars and light vehicles',
    'HEAVY GOODS VEHICLE': 'Goods vehicles', 'LIGHT PASSENGER VEHICLE': 'Taxis and buses', 'HEAVY MOTOR VEHICLE': 'Other',
  }
  for (const [name, family] of Object.entries(families)) assert.equal(logic.vehicleFamily(name), family, name)
})

const series = (...values) => values.map((value, i) => ({ month: `2026-0${i + 1}`, value }))

test('family shares add up each month, biggest first with Other last', () => {
  const { months, families } = logic.familyShares([
    { name: 'NOT APPLICABLE', series: series(50, 60) }, { name: 'PURE EV', series: series(10, 20) },
    { name: 'PETROL', series: series(30, 10) }, { name: 'PETROL(E20)', series: series(10, 10) },
  ], logic.fuelFamily)
  assert.deepEqual(months, ['2026-01', '2026-02'])
  assert.deepEqual(families.map((f) => f.name), ['Petrol', 'Electric', 'Other'])
  assert.deepEqual(families.find((f) => f.name === 'Petrol').shares, [0.4, 0.2])
})

test('a name with no count in a month adds nothing to its family', () => {
  const { families } = logic.familyShares([{ name: 'DIESEL', series: series(null, 5) }, { name: 'PETROL', series: series(5, 5) }], logic.fuelFamily)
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

const company = (symbol, value, growth) => ({ symbol, value, year_on_year: growth, month_on_month: null, share: null })
const market = {
  month: '2026-11', months: [month('2025-11', 1000), month('2026-11', 1200)],
  sectors: [{ name: 'Autos', value: 900, year_on_year: 0.1, companies: [company('UP', 300, 0.5), company('DOWN', 100, -0.5), company('NEW', 5, null)] }],
}

test('the headlines say the market, the biggest rise and fall in vehicles, and electric', () => {
  const electric = { name: 'Electric', shares: [0.05, ...Array(11).fill(0.06), 0.08] }
  const lines = logic.headlines(market, [electric])
  assert.deepEqual(lines.map((l) => l.text), [
    'India registered 1,200 vehicles in Nov 2026, +20.0% on last year',
    'UP added the most: +100 vehicles (+50.0%)',
    'DOWN lost the most: -100 vehicles (-50.0%)',
    'Electric is 8.0% of registrations, up from 5.0% a year ago',
  ])
  assert.deepEqual(lines.map((l) => l.symbol ?? null), [null, 'UP', 'DOWN', null])
})

test('headlines leave out what is not known', () => {
  const lines = logic.headlines({ ...market, months: [month('2026-11', 1200)], sectors: [{ companies: [company('NEW', 5, null)] }] }, [])
  assert.deepEqual(lines.map((l) => l.text), ['India registered 1,200 vehicles in Nov 2026'])
})

test('colour strength runs from -1 to 1 and stops at the limit', () => {
  assert.equal(logic.strength(0.2, 0.4), 0.5)
  assert.equal(logic.strength(-3, 0.4), -1)
  assert.equal(logic.strength(null, 0.4), 0)
})
