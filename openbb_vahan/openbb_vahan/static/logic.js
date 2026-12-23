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

// ---- Workbench ----------------------------------------------------------------------------------

// First match wins, so a petrol hybrid is a hybrid and a petrol/CNG car is a gas car.
const FUELS = [
  ['Hybrid', /HYBRID|SH EV/], ['Electric', /^PURE EV$|^ELECTRIC\(BOV\)$/], ['CNG and LPG', /CNG|LPG|LNG/],
  ['Diesel', /^DIESEL/], ['Petrol', /^PETROL/],
]
const VEHICLES = [
  ['Two-wheelers', /^TWO WHEELER/], ['Three-wheelers', /^THREE WHEELER/], ['Goods vehicles', /GOODS/],
  ['Cars and light vehicles', /^LIGHT MOTOR VEHICLE$/], ['Taxis and buses', /PASSENGER/],
]
const OTHER = 'Other'
const familyIn = (rules) => (name) => rules.find(([, pattern]) => pattern.test(name))?.[0] ?? OTHER

export const fuelFamily = familyIn(FUELS)
export const vehicleFamily = familyIn(VEHICLES)

const sum = (values) => values.reduce((total, value) => total + (value ?? 0), 0)

// Vahan's many names joined into families, each with its share of every month.
export function familyShares(rows, familyOf) {
  const months = rows[0].series.map((point) => point.month)
  const totals = months.map((_, i) => sum(rows.map((row) => row.series[i].value)))
  const families = [...new Set(rows.map((row) => familyOf(row.name)))].map((name) => {
    const members = rows.filter((row) => familyOf(row.name) === name)
    return { name, shares: totals.map((total, i) => (total ? sum(members.map((row) => row.series[i].value)) / total : 0)) }
  })
  const last = (family) => (family.name === OTHER ? -1 : sum(family.shares))
  return { months, families: families.sort((a, b) => last(b) - last(a)) }
}

// Growth on last year for each month of the latest year. Unknown until the month is over.
export function growthByMonth(months) {
  const found = new Map(months.map((m) => [m.month, m]))
  const year = months.at(-1).month.slice(0, 4)
  return MONTHS.map((_, i) => {
    const now = found.get(`${year}-${String(i + 1).padStart(2, '0')}`)
    const before = now?.complete && found.get(yearBefore(now.month))
    return before?.value && now.value != null ? now.value / before.value - 1 : null
  })
}

// Tiles whose areas match their values, kept as square as possible (the "squarified" treemap).
export function treemap(items, width, height) {
  const left = items.filter((item) => item.value > 0).sort((a, b) => b.value - a.value)
  const scale = (width * height) / sum(left.map((item) => item.value))
  const box = { x: 0, y: 0, width, height }
  const tiles = []
  const longest = (row, side) => {
    const area = sum(row.map((item) => item.value)) * scale
    return Math.max(...row.map((item) => Math.max((side ** 2 * item.value * scale) / area ** 2, area ** 2 / (side ** 2 * item.value * scale))))
  }
  while (left.length) {
    const side = Math.min(box.width, box.height)
    const row = [left.shift()]
    while (left.length && longest([...row, left[0]], side) <= longest(row, side)) row.push(left.shift())
    placeRow(row, box, scale, tiles)
  }
  return tiles
}

// Lays one row along the shorter side of the box, then shrinks the box to what is left.
function placeRow(row, box, scale, tiles) {
  const upright = box.width >= box.height
  const depth = (sum(row.map((item) => item.value)) * scale) / (upright ? box.height : box.width)
  let along = 0
  for (const item of row) {
    const length = (item.value * scale) / depth
    tiles.push(upright ? { ...item, x: box.x, y: box.y + along, width: depth, height: length }
      : { ...item, x: box.x + along, y: box.y, width: length, height: depth })
    along += length
  }
  if (upright) { box.x += depth; box.width -= depth } else { box.y += depth; box.height -= depth }
}

// What the running month gained per day between two collections, biggest first.
export function dailyPace({ start, end, changes }) {
  const days = (new Date(end) - new Date(start)) / 86400000
  return changes.filter((c) => !c.was_complete).map((c) => ({ symbol: c.symbol, perDay: (c.after - c.before) / days }))
    .sort((a, b) => b.perDay - a.perDay)
}

// What was added to, or taken from, months that were already over.
export function lateChanges({ changes }) {
  const added = new Map()
  for (const c of changes.filter((change) => change.was_complete)) added.set(c.symbol, (added.get(c.symbol) ?? 0) + c.after - c.before)
  return [...added].map(([symbol, count]) => ({ symbol, added: count })).sort((a, b) => Math.abs(b.added) - Math.abs(a.added))
}

const plus = (count) => (count > 0 ? '+' : '') + number(count)

// The few sentences a reader should see first. Each uses finished months only.
export function headlines({ month, months, sectors }, families) {
  const count = (name) => months.find((m) => m.month === name)?.value
  const [now, before] = [count(month), count(yearBefore(month))]
  const lines = [{ text: `India registered ${number(now)} vehicles in ${monthName(month)}${before ? `, ${signed(now / before - 1)} on last year` : ''}` }]
  const moves = sectors.flatMap((sector) => sector.companies).filter((c) => c.year_on_year != null)
    .map((c) => ({ ...c, moved: Math.round(c.value - c.value / (1 + c.year_on_year)) })).sort((a, b) => b.moved - a.moved)
  const say = (c, verb) => lines.push({ symbol: c.symbol, text: `${c.symbol} ${verb} the most: ${plus(c.moved)} vehicles (${signed(c.year_on_year)})` })
  if (moves[0]?.moved > 0) say(moves[0], 'added')
  if (moves.at(-1)?.moved < 0) say(moves.at(-1), 'lost')
  const electric = families.find((family) => family.name === 'Electric')?.shares ?? []
  if (electric.length > 12) {
    const [then, today] = [electric.at(-13), electric.at(-1)]
    lines.push({ text: `Electric is ${percent(today)} of registrations, ${today >= then ? 'up' : 'down'} from ${percent(then)} a year ago` })
  }
  return lines
}

// How strongly to colour a change: -1 to 1, full strength at the limit.
export const strength = (value, limit) => Math.max(-1, Math.min(1, (value ?? 0) / limit))
