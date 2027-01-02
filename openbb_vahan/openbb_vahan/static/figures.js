// Calculations for a feed of many tables, with no page in them, so they can be tested. See tests/dashboard.test.mjs.
import { dayName, monthName, runNote, shortMonth, YEAR } from './logic.js'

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
  const growth = (before) => (value == null || !(before?.value > 0) ? null : value / before.value - 1) // from a loss it has no meaning
  const earlier = [...held.keys()].filter((name) => name < period).sort().at(-1)
  const before = kind in STEPS ? [...held.keys()].find((name) => nextPeriod(name, kind) === period) : earlier
  const year = held.get(lastYear(period, kind))
  return { row, value, before: year?.value ?? null, on_previous: growth(held.get(before)), on_year: growth(year) }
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

// ---- The same layout as vehicle registrations ---------------------------------------------------

const MOST_COLUMNS = 12
const TREND = 24 // periods in a small line
const LONG = { month: 12, quarter: 8, 'half year': 6, 'financial year': 5, year: 5 } // periods needed before a high or a low means anything
const PLURAL = { month: 'months', quarter: 'quarters', 'half year': 'half years', 'financial year': 'years', year: 'years' }
const YEARLY = ['financial year', 'year']

const decimals = (value) => (String(value).split('.')[1] ?? '').length
const sum = (rows) => rows.reduce((total, row) => total + row.value, 0)
// Rows by what `key` says of each. Map.groupBy would need a newer Node than our checks do.
function groupBy(rows, key) {
  const groups = new Map()
  for (const row of rows) groups.set(key(row), [...(groups.get(key(row)) ?? []), row])
  return groups
}
const ofItem = (rows) => groupBy(rows, (row) => row.item)

// The row that the parts of a period add up to, or null. Without one, a share would be a made-up number. The parts may
// miss it by their rounding, and by no more. rows: of one kind of period.
export function totalOf(rows, period) {
  const now = rows.filter((row) => row.period === period && row.value != null)
  const [parts, totals] = [now.filter((row) => !row.is_total), now.filter((row) => row.is_total)]
  if (parts.length < 2 || !totals.length) return null
  const total = totals.reduce((top, row) => (row.value > top.value ? row : top))
  const step = 10 ** -Math.max(...[total, ...parts].map((row) => decimals(row.value)))
  return total.value > 0 && Math.abs(sum(parts) - total.value) <= (step * (parts.length + 1)) / 2 + 1e-9 ? total : null
}

// Where every item stood in a period, biggest first. Totals are left out, unless there is nothing else.
export function itemsOf(rows, period) {
  if (!rows.length) return []
  const before = lastYear(period, rows[0].period_type)
  const [total, was] = [totalOf(rows, period), before && totalOf(rows, before)]
  const listed = rows.some((row) => !row.is_total) ? rows.filter((row) => !row.is_total) : rows
  return [...ofItem(listed)].map(([item, own]) => {
    const now = standingOf(own, period)
    if (now.value == null) return null
    const earlier = now.before
    const share = total && now.value / total.value
    const known = total && was && earlier != null
    return {
      item, company: now.row.company, standard: now.row.standard, status: now.row.status, value: now.value, before: earlier, on_year: now.on_year, on_previous: now.on_previous, share,
      share_gained: known ? share - earlier / was.value : null, contribution: known ? (now.value - earlier) / was.value : null,
      trend: lineOf(own.filter((row) => row.period <= period)).values.slice(-TREND),
    }
  }).filter(Boolean).sort((a, b) => b.value - a.value)
}

// The columns of the growth grid: the months of the picked year, or the last periods we hold that begin in step with the picked one.
export function columnsOf(rows, period) {
  const kind = rows[0].period_type
  if (kind === 'month') return YEAR.map((_, i) => `${period.slice(0, 4)}-${String(i + 1).padStart(2, '0')}`)
  const inStep = (name) => kind === 'date' || (monthNumber(name) - monthNumber(period)) % STEPS[kind] === 0
  const held = [...new Set(rows.map((row) => row.period))].filter((name) => kind === 'financial year' || inStep(name)).sort()
  const last = held.slice(-MOST_COLUMNS)
  return last.includes(period) ? last : held.slice(0, held.indexOf(period) + 1).slice(-MOST_COLUMNS)
}

export const growthIn = (own, periods) => periods.map((period) => standingOf(own, period).on_year)

export function shortPeriod(period, kind) {
  const short = (month) => `${shortMonth(month)} ${month.slice(2, 4)}`
  if (kind === 'month') return shortMonth(period)
  if (kind === 'financial year') return period.slice(2)
  if (kind === 'date') return `${period.slice(8)} ${short(period.slice(0, 7))}`
  const [from, to] = period.split(' to ')
  return kind === 'year' ? `to ${short(to)}` : `${shortMonth(from)}–${short(to)}`
}

// An item's months up to the end of the picked year, as the vehicle charts take them.
export const monthsOf = (own, period, now) => own.filter((row) => row.period <= `${period.slice(0, 4)}-12`)
  .map((row) => ({ month: row.period, value: row.value, complete: isOver(row.period, now) })).sort((a, b) => a.month.localeCompare(b.month))

// Items that broke their own pattern in a period. Fixed rules on finished periods, no forecasting.
export function standoutsOf(rows, period, say) {
  return [...ofItem(rows.filter((row) => !row.is_total))].flatMap(([item, all]) => {
    const kind = all[0].period_type
    const held = all.filter((row) => row.period <= period && row.value != null).sort((a, b) => a.period.localeCompare(b.period))
    if (held.at(-1)?.period !== period || !(kind in LONG)) return []
    const grown = growthIn(held, lineOf(held).periods)
    const rises = grown.slice(grown.lastIndexOf(null) + 1).map((value) => value > 0) // since the last gap
    return [rises.length ? runNote(rises, PLURAL[kind]) : null, highOrLow(held.map((row) => row.value), kind, say)].filter(Boolean).map((found) => ({ item, ...found }))
  }).sort((a, b) => b.weight - a.weight)
}

function highOrLow(values, kind, say) {
  const [latest, others] = [values.at(-1), values.slice(0, -1)]
  if (values.length < LONG[kind]) return null
  const note = (word, good) => ({ good, weight: 1, text: `${word} of the ${values.length} ${PLURAL[kind]} we hold: ${say(latest)}` })
  if (latest > Math.max(...others)) return note('Highest', true)
  return latest < Math.min(...others) ? note('Lowest', false) : null
}

// Two items as 100 at the first period both have above zero, so unlike sizes can share a chart.
export function comparedOf(a, b) {
  const found = [a, b].map((own) => new Map(own.filter((row) => row.value != null).map((row) => [row.period, row.value])))
  const both = [...found[0].keys()].filter((period) => found[1].has(period)).sort()
  const first = both.findIndex((period) => found.every((line) => line.get(period) > 0))
  if (first < 0) return { periods: [], lines: [[], []] }
  const { periods } = lineOf(a.filter((row) => both.indexOf(row.period) >= first)) // with a gap for each one missing
  return { periods, lines: found.map((line) => periods.map((period) => (line.has(period) ? (line.get(period) / line.get(periods[0])) * 100 : null))) }
}

const endOf = (row) => (row.period_type === 'financial year' ? monthNumber(`${row.period.slice(0, 4)}-03`) + 12 : monthNumber(row.period.split(' to ').at(-1)))

// Every item of a table, in a group for each accounting standard and unit, because only those compare. Each has the picked
// period or else its own latest finished one. Those that stopped more than a year before the others come last.
export function everyoneOf(tables, kind, period, now) {
  return tables.flatMap(({ unit, rows }) => [...groupBy(rows, (row) => row.standard)].map(([standard, members]) => {
    const items = [...ofItem(members)].flatMap(([, all]) => {
      const kinds = YEARLY.includes(kind) ? [kind, ...YEARLY] : [kind]
      const own = kinds.map((wanted) => all.filter((row) => row.period_type === wanted && row.value != null && isOver(row.period, now, wanted))).find((some) => some.length)
      if (!own) return []
      const shown = own.some((row) => row.period === period) ? period : latestPeriod(own)
      return itemsOf(own, shown).map((row) => ({ ...row, period: shown, period_type: own[0].period_type }))
    })
    const newest = Math.max(...items.map(endOf))
    const stopped = (row) => endOf(row) < newest - 12
    return { standard, unit, items: items.sort((a, b) => stopped(a) - stopped(b) || b.value - a.value) }
  })).filter((group) => group.items.length)
}

// The groups of the list, the picked one's first. Companies of its group with no figure for the picked period, such as
// those with another year-end, keep their own latest period. own: the group as it stood in the picked period.
export function listedOf(own, groups) {
  const isOwn = (group) => group.unit === own.unit && group.standard === own.standard
  const everyone = groups.find(isOwn)?.items ?? []
  const names = new Set(everyone.map((row) => row.item))
  const picked = new Map(own.items.map((row) => [row.item, row]))
  const items = [...own.items.filter((row) => !names.has(row.item)), ...everyone.map((row) => picked.get(row.item) ?? row)]
  return [{ ...own, items }, ...groups.filter((group) => !isOwn(group))]
}

// An item's name where the accounting standard is already said.
export const plainName = ({ item, standard }, names) => itemName(standard ? item.replace(`, ${standard}`, '') : item, names)

// The company and measure on show: those picked, or the company asked for by its symbol, or the one the feed shows first.
export function companyOf(results, picks, symbol, feed) {
  const companies = [...new Set(results.map((row) => row.company))].sort()
  const first = feed.start && results.find((row) => row.item === feed.start.item)?.company
  const company = [picks.company, companies.find((code) => symbol && feed.companies[code]?.symbol === symbol), first, companies[0]].find((code) => companies.includes(code))
  const own = results.filter((row) => row.company === company)
  const order = Object.values(feed.tables)
  const measures = [...new Set(own.map((row) => row.measure))].sort((a, b) => order.indexOf(a) - order.indexOf(b))
  const measure = measures.includes(picks.measure) ? picks.measure : measures[0]
  const items = [...new Set(own.filter((row) => row.measure === measure).map((row) => row.item))]
  return { companies, company, own, measures, measure, items, item: [picks.filed, feed.start?.item, items[0]].find((name) => items.includes(name)) }
}
