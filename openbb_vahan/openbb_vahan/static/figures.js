// Calculations for a feed of many tables, with no page in them, so they can be tested. See tests/dashboard.test.mjs.
import { dayName, monthName, shortMonth } from './logic.js'

const UNKNOWN = '–'
const digits = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 20 })
const STEPS = { month: 1, quarter: 3, 'half year': 6, 'financial year': 12, year: 12 } // months from one to the next
const KINDS = { month: 'Months', quarter: 'Quarters', 'half year': 'Half years', 'financial year': 'Financial years', year: 'Years', date: 'Dates' }

// Every digit as the source printed it. Nothing is rounded, and a blank is not zero.
export const exact = (value) => (value == null ? UNKNOWN : digits.format(value))

const isYear = (period) => /^\d{4}-\d\d$/.test(period) && Number(period.slice(5)) === (Number(period.slice(2, 4)) + 1) % 100

// Only 2000-01 to 2011-12 can be read as either, and there `kind` decides.
export function periodName(period, kind = isYear(period) ? 'financial year' : 'month') {
  if (period.includes(' to ')) {
    const [from, to] = period.split(' to ')
    return `${from.slice(0, 4) === to.slice(0, 4) ? shortMonth(from) : monthName(from)} to ${monthName(to)}`
  }
  if (period.length === 10) return dayName(period)
  return kind === 'financial year' ? `FY ${period}` : monthName(period)
}

// One of the feed's main figures: what it is called, and what a click on it opens.
export const headlineName = (line) => `${line.title}, ${periodName(line.period, line.period_type)}`
export const headlinePick = (line) => ({ dataset: line.table, unit: line.unit, item: line.item, kind: line.period_type })

// The source's short names, explained by the feed's page file. Any other name stays as printed.
export const itemName = (item, names) => item.split(': ').map((part) => (Object.hasOwn(names, part) ? `${names[part]} (${part})` : part)).join(': ')

const monthNumber = (text) => Number(text.slice(0, 4)) * 12 + Number(text.slice(5, 7)) - 1
const monthText = (n) => `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, '0')}`

function nextPeriod(period, kind) {
  if (kind === 'financial year') {
    const year = Number(period.slice(0, 4)) + 1
    return `${year}-${String((year + 1) % 100).padStart(2, '0')}`
  }
  const start = monthNumber(period) + STEPS[kind]
  return kind === 'month' ? monthText(start) : `${monthText(start)} to ${monthText(start + STEPS[kind] - 1)}`
}

// One item's values in order, with a gap for each period that is missing.
export function lineOf(rows) {
  const held = new Map(rows.map((row) => [row.period, row.value]))
  const known = [...held.keys()].sort()
  const kind = rows[0].period_type
  if (!(kind in STEPS)) return { periods: known, values: known.map((period) => held.get(period)) }
  const periods = [known[0]]
  while (periods.at(-1) < known.at(-1)) periods.push(nextPeriod(periods.at(-1), kind))
  return { periods, values: periods.map((period) => held.get(period) ?? null) }
}

const latestPeriod = (rows) => rows.reduce((last, row) => (row.period > last ? row.period : last), '')

// The items of one period, or the latest, biggest first. Totals would count the others twice.
export function ranking(rows, wanted = null) {
  const items = rows.filter((row) => !row.is_total && row.value != null)
  const period = wanted ?? latestPeriod(items)
  const found = items.filter((row) => row.period === period).map(({ item, value }) => ({ item, value }))
  return found.length ? { period, rows: found.sort((a, b) => b.value - a.value) } : null
}

// The rows of items with the same accounting standard as this one, if the feed has standards: others do not compare.
export function alike(rows, item) {
  const standard = rows.find((row) => row.item === item)?.standard
  return rows.filter((row) => row.standard === standard)
}

// What was picked, and what the feed shows first where nothing was.
export const wantedOf = (picks, start = {}) => Object.fromEntries(Object.entries(picks).map(([key, value]) => [key, value || start[key] || value]))

// The largest total, which is India's. A table without totals starts with its first item.
export function firstItem(rows) {
  const last = latestPeriod(rows)
  const now = rows.filter((row) => row.period === last)
  const totals = now.filter((row) => row.is_total)
  return (totals.length ? totals : now.slice(0, 1)).reduce((top, row) => ((row.value ?? 0) > (top.value ?? 0) ? row : top)).item
}

// A promise has no status once its day has passed, until a person has checked the result.
export const promiseStatus = (row) => row.status ?? 'due, result not checked yet'

export function kindsOf(rows) {
  const there = new Set(rows.map((row) => row.period_type))
  return Object.fromEntries(Object.entries(KINDS).filter(([kind]) => there.has(kind)))
}

// Whether a period had ended by a moment. `now` is a time in India, such as 2026-12-29T20:06:00+05:30.
export function isOver(period, now, kind = 'month') {
  if (kind === 'date') return period <= now.slice(0, 10)
  if (kind === 'financial year') return `${Number(period.slice(0, 4)) + 1}-03` < now.slice(0, 7)
  return period.split(' to ').at(-1) < now.slice(0, 7)
}

function lastYear(period, kind) {
  if (kind === 'date') return null // counts on a day are not taken on the same day each year
  if (kind === 'financial year') return `${Number(period.slice(0, 4)) - 1}-${String((Number(period.slice(5)) + 99) % 100).padStart(2, '0')}`
  return period.split(' to ').map((month) => monthText(monthNumber(month) - 12)).join(' to ')
}

// One item's value in a period, and its growth on the period before and on last year. rows: that item's, of one kind.
export function standingOf(rows, period) {
  const held = new Map(rows.map((row) => [row.period, row]))
  const row = held.get(period)
  const kind = rows[0].period_type
  const value = row?.value ?? null
  const growth = (before) => (value == null || !before?.value ? null : value / before.value - 1)
  const earlier = [...held.keys()].filter((name) => name < period).sort().at(-1)
  const before = kind in STEPS ? [...held.keys()].find((name) => nextPeriod(name, kind) === period) : earlier
  return { row, value, on_previous: growth(held.get(before)), on_year: growth(held.get(lastYear(period, kind))) }
}

// The table and unit to show: those picked, if the feed has them.
export function tableOf(datasets, { dataset: id, unit }) {
  const dataset = datasets.find((d) => d.id === id) ?? datasets[0]
  return { dataset, unit: dataset.units.includes(unit) ? unit : dataset.units[0] }
}

// The kind of period, item and period to show of a table: those picked if it has them, else the total for the latest period that is over.
export function pickedOf(all, wanted, now) {
  const kinds = kindsOf(all)
  const kind = Object.hasOwn(kinds, wanted.kind ?? '') ? wanted.kind : Object.keys(kinds)[0]
  const rows = all.filter((row) => row.period_type === kind)
  const item = rows.some((row) => row.item === wanted.item) ? wanted.item : firstItem(rows)
  const periods = rows.filter((row) => row.item === item).map((row) => row.period).sort()
  const over = periods.filter((period) => isOver(period, now, kind))
  return { kind, item, period: periods.includes(wanted.period) ? wanted.period : over.at(-1) ?? periods.at(-1) }
}

// What is picked, for the page's address. The frame has a period and a company of its own there, so these names differ.
const MARK = 'pick_'
export const toAddress = (picks) => Object.fromEntries(Object.entries(picks).filter(([, value]) => value).map(([key, value]) => [MARK + key, value]))
export const fromAddress = (address, nothing) => Object.fromEntries(Object.keys(nothing).map((key) => [key, address.get(MARK + key) ?? '']))
