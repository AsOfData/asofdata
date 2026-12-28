// The oil and gas page's calculations, with no page in them, so they can be tested. See tests/dashboard.test.mjs.
import { dayName, monthName, shortMonth } from '../logic.js'

const UNKNOWN = '–'
const digits = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 20 })
const FUELS = {
  HSD: 'Diesel', MS: 'Petrol', ATF: 'Jet fuel', SKO: 'Kerosene', LDO: 'Light diesel oil', FO: 'Fuel oil', RLNG: 'imported gas', CGD: 'City gas',
}
const STEPS = { month: 1, quarter: 3, 'half year': 6, 'financial year': 12 } // months from one to the next
const KINDS = { month: 'Months', quarter: 'Quarters', 'half year': 'Half years', 'financial year': 'Financial years', date: 'Dates' }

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

// PPAC's short names, explained. Any other name stays as printed.
export const itemName = (item) => item.split(': ').map((part) => (Object.hasOwn(FUELS, part) ? `${FUELS[part]} (${part})` : part)).join(': ')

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

// The items of the latest period, biggest first. Totals would count the others twice.
export function ranking(rows) {
  const items = rows.filter((row) => !row.is_total && row.value != null)
  const period = latestPeriod(items)
  const found = items.filter((row) => row.period === period).map(({ item, value }) => ({ item, value }))
  return found.length ? { period, rows: found.sort((a, b) => b.value - a.value) } : null
}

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
