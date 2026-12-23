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
