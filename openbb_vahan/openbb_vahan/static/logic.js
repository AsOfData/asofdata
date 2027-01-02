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
// A change of a share, in percentage points.
export const points = (value, digits = 1) => (value == null ? UNKNOWN : `${value > 0 ? '+' : ''}${(value * 100).toFixed(digits)} pts`)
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
  if (fromZero && Math.min(...values) < 0) return [Math.min(...values) * 1.05, Math.max(high * 1.05, 0)] // a loss stays on the chart
  if (fromZero) {
    if (high <= 0) return [0, 1]
    const size = 10 ** Math.floor(Math.log10(high))
    return [0, [1, 2, 4, 6, 8, 10].find((step) => step * size >= high) * size]
  }
  const low = Math.min(...values)
  if (!values.every(Number.isInteger)) {
    const space = (high - low) * 0.2 || Math.abs(high) * 0.1
    return [low - space, high + space]
  }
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

// tried: how many tables there were, from a feed that tells its failures in fewer lines.
export function runStatus({ saved, tried, failures, missing }) {
  const problems = [...failures, ...missing.map((table) => `${table}: not collected`)]
  return { ok: problems.length === 0, text: `${saved} of ${tried ?? saved + problems.length} tables`, problems }
}

// ---- Workbench ----------------------------------------------------------------------------------

const OTHER = 'Other'
// Joins the source's many names into plain families. First match wins, so a petrol hybrid is a hybrid.
export function familyIn(families = []) {
  const rules = families.map(({ name, pattern }) => [name, new RegExp(pattern)])
  return (name) => rules.find(([, pattern]) => pattern.test(name))?.[0] ?? OTHER
}

const sum = (values) => values.reduce((total, value) => total + (value ?? 0), 0)

// Families, each with its share of every month.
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

export const plus = (count) => (count > 0 ? '+' : '') + number(count)

// The few sentences a reader should see first, for the chosen period.
export function headlines({ name, total, companies }, family, words) {
  const { unit } = words
  const lines = [{ text: `${words.market_short} ${words.done} ${number(total.value)} ${unit} in ${name}${total.on_year == null ? '' : `, ${signed(total.on_year)} on last year`}` }]
  const moves = companies.filter((c) => c.year_on_year != null).map((c) => ({ ...c, moved: c.value - c.before })).sort((a, b) => b.moved - a.moved)
  const say = (c, verb) => lines.push({ symbol: c.symbol, text: `${c.symbol} ${verb} the most: ${plus(c.moved)} ${unit} (${signed(c.year_on_year)})` })
  if (moves[0]?.moved > 0) say(moves[0], 'added')
  if (moves.at(-1)?.moved < 0) say(moves.at(-1), 'lost')
  if (family?.before != null) {
    lines.push({ text: `${family.name} is ${percent(family.share)} of ${words.measure.toLowerCase()}, ${family.share >= family.before ? 'up' : 'down'} from ${percent(family.before)} a year ago` })
  }
  return lines
}

// How strongly to colour a change: -1 to 1, full strength at the limit.
export const strength = (value, limit) => Math.max(-1, Math.min(1, (value ?? 0) / limit))

// ---- Choosing a period --------------------------------------------------------------------------

export const PERIODS = { 1: '1 month', 3: '3 months', fy: 'FY to date' }

function monthsBack(month, count) {
  const at = Number(month.slice(0, 4)) * 12 + Number(month.slice(5)) - 1 - count
  return `${Math.floor(at / 12)}-${String((at % 12) + 1).padStart(2, '0')}`
}

// The months in a period that ends with `month`. India's financial year starts in April.
export function periodMonths(month, period) {
  const length = period === 'fy' ? ((Number(month.slice(5)) + 8) % 12) + 1 : Number(period)
  return Array.from({ length }, (_, i) => monthsBack(month, length - 1 - i))
}

export function periodName(months) {
  const [first, last] = [months[0], months.at(-1)]
  if (first === last) return monthName(last)
  return `${first.slice(0, 4) === last.slice(0, 4) ? shortMonth(first) : monthName(first)} to ${monthName(last)}`
}

// A total with a missing month is unknown, not smaller.
function addUp(months, wanted) {
  const found = new Map(months.map((m) => [m.month, m.value]))
  const values = wanted.map((month) => found.get(month))
  return values.some((value) => value == null) ? null : sum(values)
}

const growth = (now, before) => (now == null || !before ? null : now / before - 1)

// One series over a period, next to the same months last year and the period just before.
export function measure(months, month, period) {
  const wanted = periodMonths(month, period)
  const value = addUp(months, wanted)
  const before = addUp(months, wanted.map(yearBefore))
  const previous = period === 'fy' ? null : addUp(months, wanted.map((m) => monthsBack(m, wanted.length)))
  return { value, before, on_year: growth(value, before), on_previous: growth(value, previous) }
}

const finishedMonths = (overview) => overview.months.filter((m) => m.complete)

// A company's finished months. Its trend holds one value for each of the market's finished months.
export const companyMonths = (overview, company) => finishedMonths(overview).map((m, i) => ({ month: m.month, value: company.trend[i], complete: true }))

// Where every company stood in a period.
export function standing(overview, month, period) {
  const total = measure(overview.months, month, period)
  const companies = overview.sectors.flatMap((sector) => sector.companies.map((company) => {
    const { value, before, on_year, on_previous } = measure(companyMonths(overview, company), month, period)
    const share = value == null || !total.value ? null : value / total.value
    const known = value != null && before != null && total.before
    return {
      ...company, sector: sector.name, value, before, share, year_on_year: on_year, month_on_month: on_previous,
      share_gained: known ? share - before / total.before : null, contribution: known ? (value - before) / total.before : null,
    }
  }))
  return { name: periodName(periodMonths(month, period)), total, companies }
}

export function familyStanding(rows, familyOf, month, period) {
  const months = periodMonths(month, period)
  const held = new Set(rows[0].series.map((point) => point.month))
  const count = (members, wanted) => sum(members.flatMap((row) => row.series.filter((point) => wanted.includes(point.month)).map((point) => point.value)))
  const shareOf = (members, wanted) => (wanted.every((m) => held.has(m)) ? count(members, wanted) / count(rows, wanted) : null)
  return familyShares(rows, familyOf).families.map(({ name }) => {
    const members = rows.filter((row) => familyOf(row.name) === name)
    return { name, share: shareOf(members, months), before: shareOf(members, months.map(yearBefore)) }
  })
}

// ---- Reading help -------------------------------------------------------------------------------

const DIWALI = { 2025: '2025-10', 2026: '2026-11', 2027: '2027-10' }

// Two-wheeler and car buying peaks at Diwali, so growth misleads when only one side of it holds the festival.
export function festivalNote(month, period) {
  const months = periodMonths(month, period)
  const holds = (wanted) => Object.values(DIWALI).find((festival) => wanted.includes(festival))
  const [now, before] = [holds(months), holds(months.map(yearBefore))]
  if (Boolean(now) === Boolean(before)) return null
  const year = Number((now ?? before).slice(0, 4))
  const [then, today] = now ? [DIWALI[year - 1], now] : [before, DIWALI[year + 1]]
  if (!then || !today) return null
  return `Diwali was in ${monthName(then)} and ${monthName(today)}, so growth on last year is distorted here.`
}

// The festival months among these.
export const festivals = (months) => Object.values(DIWALI).filter((festival) => months.includes(festival))

const LONG = 12 // months of history needed before a high or a low means anything
const RUN = 4 // months in a row before a run is worth a mention

export function runNote(rises, periods = 'months') {
  const latest = rises.at(-1)
  const sameAs = (list, way) => list.length - 1 - list.findLastIndex((rise) => rise !== way)
  const earlier = sameAs(rises.slice(0, -1), !latest)
  if (earlier >= RUN) return { good: latest, weight: 3, text: `First ${latest ? 'rise' : 'fall'} on last year after ${earlier} ${latest ? 'falls' : 'rises'}` }
  const running = sameAs(rises, latest)
  return !latest && running >= RUN ? { good: false, weight: 2, text: `Down on last year ${running} ${periods} running` } : null
}

function shareNote(shares, market) {
  if (shares.length < LONG) return null
  const [latest, others] = [shares.at(-1), shares.slice(0, -1)]
  const say = (word, good) => ({ good, weight: 1, text: `${word} share of ${market} in ${shares.length} months: ${percent(latest, 2)}` })
  if (latest > Math.max(...others)) return say('Highest', true)
  return latest < Math.min(...others) ? say('Lowest', false) : null
}

// Companies that broke their own pattern in a month. Fixed rules on finished months, no forecasting.
export function standouts(overview, month, market) {
  const totals = new Map(overview.months.map((m) => [m.month, m.value]))
  return overview.sectors.flatMap((sector) => sector.companies).flatMap((company) => {
    const held = companyMonths(overview, company).filter((m) => m.month <= month && m.value != null)
    if (held.at(-1)?.month !== month) return []
    const rises = held.map((m) => measure(held, m.month, '1').on_year).filter((value) => value != null).map((value) => value > 0)
    return [rises.length ? runNote(rises) : null, shareNote(held.map((m) => m.value / totals.get(m.month)), market)]
      .filter(Boolean).map((found) => ({ symbol: company.symbol, ...found }))
  }).sort((a, b) => b.weight - a.weight)
}

// Several series as 100 at the first month they all have, so unlike sizes can share a chart.
export function indexed(all) {
  const found = all.map((months) => new Map(months.filter((m) => m.complete && m.value != null).map((m) => [m.month, m.value])))
  const months = [...found[0].keys()].filter((month) => found.every((series) => series.get(month))).sort()
  return { months, lines: found.map((series) => months.map((month) => (series.get(month) / series.get(months[0])) * 100)) }
}

// ---- Many feeds ---------------------------------------------------------------------------------

// Feeds in the order given, each followed by those that are shown inside it.
export function feedOrder(feeds) {
  const parent = (feed) => feeds.find((f) => f.id === feed.part_of?.feed)
  return feeds.filter((feed) => !parent(feed)).flatMap((feed) => [feed, ...feeds.filter((f) => parent(f) === feed)])
}

// A feed's number never changes, so it is part of its name.
export const feedName = (feed) => `${feed.number} · ${feed.name}`

// The feed on show, and any other that this view of it holds.
export const shownFeeds = (feeds, feed, view) => [feed, ...feeds.filter((f) => f.part_of?.feed === feed.id && f.part_of.view === view)].map(feedName).join(' / ')

// Feeds whose name, category, source, tables or companies hold every word typed. A number finds the feed with that number.
export function searchFeeds(feeds, words) {
  const wanted = words.toLowerCase().split(/\s+/).filter(Boolean)
  return feeds.filter((feed) => {
    const companies = (feed.status?.companies ?? []).flatMap((company) => [company.symbol, company.name])
    const text = ['feed', feed.name, feed.category, feed.source, feed.about, ...Object.values(feed.tables ?? {}), ...companies].join(' ').toLowerCase()
    return wanted.every((word) => (/^\d+$/.test(word) ? feed.number === Number(word) : text.includes(word)))
  })
}

// The last collection that had arrived by a time, so changing feed keeps the replay where it was.
// A feed that starts later opens at its first collection, and the replay bar shows that later time.
export function runAt(runs, as_of) {
  if (!as_of) return runs.length - 1
  return Math.max(0, runs.findLastIndex((run) => new Date(run.as_of) <= new Date(as_of)))
}
