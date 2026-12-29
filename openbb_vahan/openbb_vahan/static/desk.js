import { growthBars, growthStrip, heatmap, lineChart, marketMap, rankedBars, sparkline } from './charts.js'
import { h } from './dom.js'
import { feed } from './feed.js'
import {
  companyMonths, dailyPace, familyIn, familyShares, familyStanding, festivalNote, festivals, growthByMonth, headlines, indexed, lateChanges, measure,
  monthName, number, percent, periodMonths, periodName, plus, shortDay, shortMonth, signed, sortCompanies, standing, standouts, time, YEAR, yearLines,
} from './logic.js'
import { change, checkBadge, choices, empty, note, proof, table } from './pieces.js'

// The workbench: one screen where every panel follows the same company, sector, period and moment.
// Every word about the data itself comes from the feed, so any feed can be shown here.
const PREVIOUS = { 1: 'On last month', 3: 'On 3 months before', fy: 'On period before' }
const NO_LAST_YEAR = 'Needs the same months last year, which had not been collected.'
const MOST_STANDOUTS = 9

const HELP = {
  main: 'The bright line is this year, the grey line last year. The shaded part is the period you picked. Click a month to pick it. The hollow dot is the month still running. Bars show growth on the same month last year.',
  snap: 'The key numbers for whatever the big chart shows. “Per day now” and “Late changes” compare this collection with the one before it.',
  mix: 'The whole market, split into groups. “On year” is the change in share, in percentage points.',
  map: 'A bigger box means a bigger number. Green grew on last year, red fell, and stronger colour means a bigger move. Click a box to follow that company.',
  heat: 'Each row is a company and each column a month. Read along a row for a trend and down a column for a market-wide move. Click a cell to pick that company and month.',
  stand: 'Companies that broke their own pattern in the last month of the period. The rules are fixed: a first rise or fall after 4 or more months the other way, 4 or more falls in a row, or the highest or lowest share of all the months we hold.',
  shift: '“Share gained” shows who took a bigger part of the market than last year. “Drove growth” splits the market’s growth between companies, so the bars add up to the total.',
  moves: '“Daily pace” is what the running month gained per day between two collections. “Late changes” were added to months already over. A model tested on today’s numbers would see them too early.',
  list: 'Click a column name to sort. The star adds a company to your watchlist.',
}

const KEYS = 'Keys: ← → change the month. 1, 3 and F pick one month, three months or the year to date. / picks a company, R replays, H hides this help, Esc clears the company and the comparison.'
const points = (value, digits = 1) => (value == null ? '–' : `${value > 0 ? '+' : ''}${(value * 100).toFixed(digits)} pts`)
// Only some feeds move with a festival.
const festival = (month, period) => (feed.festival ? festivalNote(month, period) : null)
export const cell = (label, value, small) => h('div', { class: 'cell' }, h('small', {}, label), h('strong', {}, value), small && h('span', {}, small))

export const twoYears = (months, pick) => yearLines(months, pick).map((line, i, lines) => ({
  ...line, color: i === lines.length - 1 ? 'var(--accent)' : 'var(--last-year)', area: i === lines.length - 1,
}))

// Makes panels that can be widened and can explain themselves.
export const boxes = ({ wide, onwide, help }, texts) => (title, area, side, ...content) => h('section', { class: `box ${area} ${wide === area ? 'wide' : ''}` },
  h('div', { class: 'box-head' }, h('h2', {}, title), ...[side].flat(),
    h('button', { type: 'button', class: 'widen', 'aria-pressed': String(wide === area), title: wide === area ? 'Back to normal size' : 'Widen this panel', 'aria-label': `Widen ${area}`, onclick: () => onwide(wide === area ? '' : area) }, '⤢')),
  help && h('p', { class: 'how' }, texts[area.split(' ')[0]]), h('div', { class: 'box-body' }, ...content))

function seriesOf(overview, key) {
  const sector = overview.sectors.find((s) => s.name === key)
  if (sector) return sector.months
  const company = overview.sectors.flatMap((s) => s.companies).find((c) => c.symbol === key)
  return company ? companyMonths(overview, company) : overview.months
}

// What the big chart and the snapshot are about: one company, one sector, or all India.
function subject({ overview, sector, symbol, page }) {
  const chosen = overview.sectors.find((s) => s.name === sector)
  const all = overview.sectors.flatMap((s) => s.companies.map((c) => c.symbol))
  const about = symbol ? { key: symbol, title: symbol, sub: `${page.name} · ${page.sector}`, months: page.months, symbols: [symbol] }
    : chosen ? { key: sector, title: sector, sub: `NSE sector · ${chosen.companies.length} listed companies`, months: chosen.months, symbols: chosen.companies.map((c) => c.symbol) }
      : { key: '', title: feed.market, sub: feed.market_about, months: overview.months, symbols: all }
  const total = new Map(overview.months.map((m) => [m.month, m.value]))
  return { ...about, months: about.months.map((m) => ({ ...m, share: m.value == null || !total.get(m.month) ? null : m.value / total.get(m.month) })) }
}

function compareChart(about, overview, versus) {
  const { months, lines } = indexed([about.months, seriesOf(overview, versus)])
  if (!months.length) return empty('These two have no months in common.')
  return [lineChart({
    labels: months.map((m) => `${shortMonth(m)} ${m.slice(2, 4)}`), height: 300, label: `${about.title} compared`, format: (v) => number(Math.round(v)), exact: (v) => v.toFixed(1),
    series: [{ name: about.title, color: 'var(--accent)', values: lines[0] }, { name: versus || feed.market, color: 'var(--series-2)', values: lines[1] }],
  }), note(`Both start at 100 in ${monthName(months[0])}, so you compare how they moved, not their size.`)]
}

function yearChart(about, { metric, month, period, onmonth }) {
  const share = metric === 'share'
  const year = about.months.at(-1).month.slice(0, 4)
  const picked = periodMonths(month, period).map((m) => Number(m.slice(5)) - 1)
  const pick = (i) => {
    const name = `${year}-${String(i + 1).padStart(2, '0')}`
    if (about.months.some((m) => m.month === name && m.complete)) onmonth(name)
  }
  return [lineChart({
    labels: YEAR, series: twoYears(about.months, (m) => (share ? m.share : m.value)), height: 232, label: `${about.title} by month`, picked, onpick: pick,
    marks: (feed.festival ? festivals(about.months.map((m) => m.month)) : []).map((m) => ({ at: Number(m.slice(5)) - 1, text: `Diwali ’${m.slice(2, 4)}` })),
    ...(share ? { format: (v) => percent(v), exact: (v) => percent(v, 2) } : { exact: number }),
  }), h('div', { class: 'strip-label' }, `${feed.measure}, growth on last year`), growthStrip(YEAR, growthByMonth(about.months))]
}

function mainPanel(box, about, overview, now, { metric, onmetric, onclear, onopen, symbol, versus, month, period, onmonth }) {
  const comparing = versus !== null && versus !== about.key
  const share = metric === 'share' && !comparing
  return box(h('span', {}, about.title, ' ', h('small', {}, about.sub)), 'main', [
    symbol && h('button', { type: 'button', class: 'linkish', onclick: onopen }, 'Full page →'),
    symbol && h('button', { type: 'button', class: 'linkish', 'aria-label': 'Clear the company', onclick: onclear }, '✕'),
    !comparing && choices({ value: feed.measure, share: `Share of ${feed.market_short}` }, metric, onmetric),
  ],
  h('div', { class: 'quote' },
    h('strong', {}, share ? percent(now.share, 2) : number(now.value)), h('span', { class: 'sub' }, now.name),
    h('dl', {}, h('dt', {}, 'On last year'), h('dd', {}, share ? points(now.share_gained, 2) : change(now.on_year)),
      !share && now.on_previous != null && [h('dt', {}, PREVIOUS[period]), h('dd', {}, change(now.on_previous))])),
  comparing ? compareChart(about, overview, versus) : yearChart(about, { metric, month, period, onmonth }))
}

function snapshotPanel(box, about, overview, now, { moved, anchor, period, companies }) {
  const open = about.months.find((m) => m.month === overview.open_month)
  const mine = (rows) => rows.filter((row) => about.symbols.includes(row.symbol))
  const pace = moved && mine(dailyPace(moved)).reduce((sum, row) => sum + row.perDay, 0)
  const late = moved && mine(lateChanges(moved)).reduce((sum, row) => sum + row.added, 0)
  const best = about.months.filter((m) => m.complete && m.value != null).reduce((top, m) => (top && top.value >= m.value ? top : m), null)
  const whole = about.key === ''
  const part = whole ? companies.reduce((sum, c) => sum + (c.value ?? 0), 0) / now.value : now.share
  const scope = whole ? 'listed companies' : ''
  return box('Snapshot', 'snap', h('span', { class: 'sub' }, now.name),
    h('div', { class: 'cells' },
      cell(feed.measure, number(now.value), now.name),
      cell(overview.open_month ? `${monthName(overview.open_month)} so far` : 'This month', number(open?.value), open ? 'still rising' : 'not started'),
      cell('On last year', change(now.on_year), now.before == null ? 'last year not held' : `was ${number(now.before)}`),
      cell(PREVIOUS[period], change(now.on_previous), period === 'fy' ? 'not comparable' : 'same length'),
      cell('Per day now', moved ? number(Math.round(pace)) : '–', moved ? scope || `since ${shortDay(moved.start)}` : 'needs 2 collections'),
      cell('Late changes', moved ? plus(late) : '–', moved ? scope || 'to finished months' : 'needs 2 collections'),
      whole ? cell('Best month', number(best?.value), monthName(best?.month)) : cell('Share gained', points(now.share_gained, 2), 'on last year'),
      cell('Known at', shortDay(overview.known_at), time(overview.known_at).split(', ')[1])),
    h('div', { class: 'part' }, h('span', {}, whole ? 'Listed companies' : about.title, h('b', {}, percent(part))), h('span', {}, h('b', {}, percent(part == null ? null : 1 - part)), `Rest of ${feed.market_short}`),
      partBar(part)),
    h('details', {}, h('summary', {}, 'Proof of the source file'), anchor ? proof(anchor) : empty('No file to show.')))
}

function partBar(part) {
  const bar = h('div', { class: 'part-bar' }, h('i'))
  bar.firstChild.style.width = `${(part ?? 0) * 100}%`
  return bar
}

// The breakdowns whose names we can join into families.
export const grouped = () => Object.entries(feed.breakdowns).filter(([, { families }]) => families)

function mixPanel(box, mixes, { mix, onmix, month, period }) {
  if (!grouped().length) return null
  const shown = mixes[mix] ? mix : grouped()[0][0]
  const { families: rules } = feed.breakdowns[shown]
  const familyOf = familyIn(rules)
  const color = (name) => `var(--${rules.some((rule) => rule.name === name) ? `series-${rules.find((rule) => rule.name === name).color}` : 'last-year'})`
  const side = choices(Object.fromEntries(grouped().map(([id, { label }]) => [id, label])), shown, onmix)
  const { rows, error } = mixes[shown]
  if (error) return box(feed.mix_title, 'mix', side, empty(`Not available: ${error}`))
  const { months, families } = familyShares(rows, familyOf)
  const now = familyStanding(rows, familyOf, month, period)
  const [biggest, ...others] = families
  const smaller = others.filter((family) => family.name !== 'Other')
  return box(feed.mix_title, 'mix', side,
    lineChart({
      labels: months.map((m) => `${shortMonth(m)} ${m.slice(2, 4)}`), height: 190, label: 'Share by month', named: false,
      series: smaller.map((family) => ({ name: family.name, color: color(family.name), values: family.shares })), format: (v) => percent(v, 0), exact: (v) => percent(v),
    }),
    note(`${biggest.name}, the largest, is left off the chart so the rest can be read.`),
    h('div', { class: 'families' }, h('small', {}, now.length ? periodName(periodMonths(month, period)) : ''), h('small', {}, 'Share'), h('small', {}, 'On year'), now.flatMap(({ name, share, before }) => [
      h('span', {}, h('i', { color: color(name) }), name), h('b', {}, percent(share)), h('span', { class: 'sub' }, points(before == null || share == null ? null : share - before))])))
}

function standoutsPanel(box, overview, month, shown, onpick) {
  const found = standouts(overview, month, feed.market_short).filter((s) => shown.has(s.symbol))
  return box('Worth a look', 'stand', h('span', { class: 'sub' }, monthName(month)), found.length ? [
    h('div', { class: 'stands' }, found.slice(0, MOST_STANDOUTS).map((s) => h('button', { type: 'button', onclick: () => onpick(s.symbol) },
      h('i', { class: s.good ? 'up' : 'down' }, s.good ? '▲' : '▼'), h('b', {}, s.symbol), h('span', {}, s.text)))),
    found.length > MOST_STANDOUTS && note(`${found.length - MOST_STANDOUTS} more not shown.`),
  ] : empty('No company broke its own pattern.'))
}

function shiftPanel(box, companies, total, name, { shift, onshift, onpick }) {
  const side = choices({ share_gained: 'Share gained', contribution: 'Drove growth' }, shift, onshift)
  const known = companies.filter((c) => c[shift] != null).sort((a, b) => b[shift] - a[shift])
  if (!known.length) return box('Who is winning', 'shift', side, empty(NO_LAST_YEAR))
  const row = (c) => ({ name: c.symbol, value: c[shift], text: points(c[shift], 2), title: `${c.name}: ${number(c.value)}`, onclick: () => onpick(c.symbol) })
  const rows = known.map(row)
  if (shift === 'contribution') {
    const rest = total.on_year - known.reduce((sum, c) => sum + c.contribution, 0)
    rows.push({ name: 'Everyone else', value: rest, text: points(rest, 2), title: 'Everyone not listed here' })
  }
  return box('Who is winning', 'shift', side, growthBars(rows), note(shift === 'contribution'
    ? `${feed.market_short} changed ${signed(total.on_year)} in ${name}. The bars add up to that.` : `Change in share of ${feed.market}, ${name} against last year.`))
}

function movesPanel(box, moved, shown, { moves, onmoves, onpick }) {
  const side = choices({ pace: 'Daily pace', late: 'Late changes' }, moves, onmoves)
  const make = (...content) => box('Since the last collection', 'moves', side, ...content)
  if (!moved) return make(empty('Needs an earlier collection to compare with. Each daily run adds one.'))
  const dates = `${shortDay(moved.start)} to ${shortDay(moved.end)}`
  const rows = (moves === 'pace' ? dailyPace(moved) : lateChanges(moved)).filter((row) => shown.has(row.symbol))
  if (!rows.length) return make(empty('Nothing changed.'))
  if (moves === 'pace') {
    return make(rankedBars(rows.map((row) => ({ name: row.symbol, value: row.perDay, text: number(Math.round(row.perDay)), title: `${row.symbol}: ${feed.unit} per day`, onclick: () => onpick(row.symbol) }))), note(`${feed.measure} added per day, ${dates}.`))
  }
  return make(growthBars(rows.map((row) => ({ name: row.symbol, value: row.added, text: plus(row.added), title: `${row.symbol}: change to months already over`, onclick: () => onpick(row.symbol) }))), note(`Added to months that were already over, ${dates}.`))
}

function companiesPanel(box, companies, name, { sort, onsort, onpick, symbol, starred, onstar, period }) {
  const sorts = {
    symbol: ['Company', ''], value: [feed.measure, 'num'], year_on_year: ['On last year', 'num'], month_on_month: [PREVIOUS[period], 'num'],
    share: ['Share', 'num'], share_gained: ['Share gained', 'num'], month_to_date: ['Running month', 'num'],
  }
  const head = Object.entries(sorts).map(([id, [label, kind]]) => [h('button', { type: 'button', onclick: () => onsort(id) }, label + (sort === id ? ' ↓' : '')), kind])
  const star = (c) => h('button', {
    type: 'button', class: 'star', 'aria-pressed': String(starred.has(c.symbol)), 'aria-label': `Watch ${c.symbol}`,
    onclick: (event) => { event.stopPropagation(); onstar(c.symbol) },
  }, starred.has(c.symbol) ? '★' : '☆')
  return box('Companies', 'list', h('span', { class: 'sub' }, `${name} · ${companies.length} listed · click one to follow it`), table([['', ''], ...head, ['Trend', ''], ['', '']],
    sortCompanies(companies, sort).map((c) => h('tr', { class: `link ${c.symbol === symbol ? 'picked' : ''}`, onclick: () => onpick(c.symbol) },
      h('td', {}, star(c)), h('td', {}, h('button', { type: 'button', class: 'linkish' }, c.symbol), ' ', h('span', { class: 'sub' }, c.name)),
      h('td', { class: 'num' }, number(c.value)), h('td', { class: 'num' }, change(c.year_on_year)), h('td', { class: 'num' }, change(c.month_on_month)),
      h('td', { class: 'num' }, percent(c.share, 2)), h('td', { class: 'num' }, points(c.share_gained, 2)), h('td', { class: 'num' }, number(c.month_to_date)), h('td', {}, sparkline(c.trend)), h('td', {}, c.needs_check && checkBadge())))))
}

function heatPanel(box, overview, companies, { symbol, month, period, onpick, oncell }) {
  const finished = overview.months.filter((m) => m.complete)
  const year = finished.at(-1).month.slice(0, 4)
  const rows = sortCompanies(companies, 'value').map((c) => ({ name: c.symbol, title: c.name, values: growthByMonth(companyMonths(overview, c)) }))
  const picked = periodMonths(month, period).filter((m) => m.startsWith(year)).map((m) => Number(m.slice(5)) - 1)
  const cellPicked = (name, i) => oncell(name, `${year}-${String(i + 1).padStart(2, '0')}`)
  return box('Growth on last year, month by month', 'heat', h('span', { class: 'sub' }, `${year}, %`), heatmap(YEAR, rows, { symbol, picked, onpick, oncell: cellPicked }))
}

function noticeBar(month, period, onperiod) {
  const text = festival(month, period)
  return text && h('div', { class: 'notice' }, h('span', {}, `! ${text}`),
    period === '1' && !festival(month, '3') && h('button', { type: 'button', onclick: () => onperiod('3') }, 'Use 3 months instead'))
}

// The one group a feed says is worth a headline, such as electric vehicles.
function headlineFamily(mixes, month, period) {
  const { breakdown, family } = feed.headline ?? {}
  const rows = mixes[breakdown]?.rows
  return rows && familyStanding(rows, familyIn(feed.breakdowns[breakdown].families), month, period).find(({ name }) => name === family)
}

// The file behind the month on show. Every company's count for a month comes from the same file.
function anchorFor(about, page, month) {
  const own = about.months.find((m) => m.month === month)
  const { snapshot } = page.months.find((m) => m.month === month) ?? {}
  return own?.value != null && snapshot ? { ...own, snapshot } : null
}

export function drawDesk({ overview, page, sector, symbol, watch, mixes, moved, month, actions }) {
  const settings = { ...actions, symbol, month, moved }
  const { period, onpick } = actions
  const about = subject({ overview, sector, symbol, page })
  const { name, total, companies: all } = standing(overview, month, period)
  const companies = all.filter((c) => (watch ? actions.starred.has(c.symbol) : c.sector === sector || !overview.sectors.some((s) => s.name === sector)))
  const shown = new Set(companies.map((c) => c.symbol))
  const own = measure(about.months, month, period)
  const share = own.value == null || !total.value ? null : own.value / total.value
  const now = { ...own, name, share, share_gained: share == null || own.before == null || !total.before ? null : share - own.before / total.before }
  const family = headlineFamily(mixes, month, period)
  const box = boxes(actions, HELP)
  return [
    h('div', { class: 'headlines' }, headlines({ name, total, companies: all }, family, feed).map((line) => (line.symbol
      ? h('button', { type: 'button', onclick: () => onpick(line.symbol) }, line.text) : h('span', {}, line.text)))),
    noticeBar(month, period, actions.onperiod),
    actions.help && h('p', { class: 'how' }, KEYS),
    h('div', { class: `desk ${grouped().length ? '' : 'no-mix'}` },
      mainPanel(box, about, overview, now, settings),
      snapshotPanel(box, about, overview, now, { ...settings, companies: all, anchor: anchorFor(about, page, month) }),
      mixPanel(box, mixes, settings),
      box('Market map', 'map', h('span', { class: 'sub' }, `${name} · size: ${feed.measure.toLowerCase()} · colour: growth`),
        marketMap(companies.map((c) => ({ name: c.symbol, value: c.value, growth: c.year_on_year, text: signed(c.year_on_year), title: `${c.name}: ${number(c.value)}`, picked: c.symbol === symbol })), onpick)),
      heatPanel(box, overview, companies, settings),
      standoutsPanel(box, overview, month, shown, onpick), shiftPanel(box, companies, total, name, settings), movesPanel(box, moved, shown, settings),
      companiesPanel(box, companies, name, settings)),
  ]
}
