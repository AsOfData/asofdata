// The page's calculations, with no page in them, so they can be tested. See tests/dashboard.test.mjs.
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const UNKNOWN = '–'
const indian = new Intl.NumberFormat('en-IN')
const clock = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Kolkata', year: 'numeric', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})

export const YEAR = MONTHS

export const number = (value) => (value == null ? UNKNOWN : indian.format(value))
export const percent = (value, digits = 1) => (value == null ? UNKNOWN : `${(value * 100).toFixed(digits)}%`)
export const signed = (value, digits = 1) => (value > 0 ? '+' : '') + percent(value, digits)

export const shortMonth = (month) => MONTHS[Number(month.slice(5)) - 1]
export const monthName = (month) => (month ? `${shortMonth(month)} ${month.slice(0, 4)}` : UNKNOWN)
export const yearBefore = (month) => `${Number(month.slice(0, 4)) - 1}${month.slice(4)}`

function clockParts(iso) {
  return Object.fromEntries(clock.formatToParts(new Date(iso)).map(({ type, value }) => [type, value]))
}

export function shortDay(iso) {
  const { day, month } = clockParts(iso)
  return `${day} ${MONTHS[month - 1]}`
}

export function dayName(iso) {
  return `${shortDay(iso)} ${clockParts(iso).year}`
}

export function time(iso) {
  const { hour, minute } = clockParts(iso)
  return `${dayName(iso)}, ${hour}:${minute} IST`
}

// Lowest and highest value of an axis. Its four steps come out as short numbers when it starts at zero.
export function axisRange(values, fromZero) {
  const high = Math.max(...values)
  if (fromZero) {
    if (high <= 0) return [0, 1]
    const size = 10 ** Math.floor(Math.log10(high))
    return [0, [1, 2, 4, 6, 8, 10].find((step) => step * size >= high) * size]
  }
  const low = Math.min(...values)
  const room = Math.max((high - low) * 0.2, 1)
  return [Math.max(0, Math.floor(low - room)), Math.ceil(high + room)]
}

// The latest year and the one before it, each as twelve values. `open` is the place of the unfinished month.
export function yearLines(months, pick) {
  const latest = Number(months.at(-1).month.slice(0, 4))
  const line = (year) => {
    const cells = MONTHS.map((_, i) => months.find((m) => m.month === `${year}-${String(i + 1).padStart(2, '0')}`))
    return { name: String(year), values: cells.map((m) => (m ? pick(m) : null)), open: cells.findIndex((m) => m && !m.complete) }
  }
  return [line(latest - 1), line(latest)].filter(({ values }) => values.some((value) => value != null))
}

export function sortCompanies(companies, key) {
  const order = key === 'symbol'
    ? (a, b) => a.symbol.localeCompare(b.symbol)
    : (a, b) => (b[key] ?? -Infinity) - (a[key] ?? -Infinity) || 0
  return [...companies].sort(order)
}

export function runStatus({ saved, failures, missing }) {
  const problems = [...failures, ...missing.map((table) => `${table}: not collected`)]
  return { ok: problems.length === 0, text: `${saved} of ${saved + problems.length} tables`, problems }
}
