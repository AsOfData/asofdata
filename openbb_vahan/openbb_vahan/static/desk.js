import { growthBars, growthStrip, heatmap, lineChart, marketMap, rankedBars, sparkline } from './charts.js'
import { h } from './dom.js'
import {
  dailyPace, familyShares, fuelFamily, growthByMonth, headlines, lateChanges, monthName, number, percent, shortDay, shortMonth, signed, sortCompanies,
  time, vehicleFamily, YEAR, yearLines,
} from './logic.js'
import { change, checkBadge, choices, empty, note, proof, table } from './pieces.js'

// The workbench: one screen where every panel follows the same company, sector and moment.
const COLORS = {
  Petrol: 1, Diesel: 2, Electric: 3, 'CNG and LPG': 4, Hybrid: 5,
  'Two-wheelers': 1, 'Cars and light vehicles': 2, 'Three-wheelers': 3, 'Goods vehicles': 4, 'Taxis and buses': 5,
}
const familyColor = (name) => (COLORS[name] ? `var(--series-${COLORS[name]})` : 'var(--last-year)')
const MIX_FAMILY = { fuel: fuelFamily, vehicle_category: vehicleFamily }

const box = (title, area, side, ...content) => h('section', { class: `box ${area}` },
  h('div', { class: 'box-head' }, h('h2', {}, title), ...[side].flat()), h('div', { class: 'box-body' }, ...content))
const cell = (label, value, small) => h('div', { class: 'cell' }, h('small', {}, label), h('strong', {}, value), small && h('span', {}, small))
const plus = (count) => `${count > 0 ? '+' : ''}${number(Math.round(count))}`

export const twoYears = (months, pick) => yearLines(months, pick).map((line, i, lines) => ({
  ...line, color: i === lines.length - 1 ? 'var(--accent)' : 'var(--last-year)', area: i === lines.length - 1,
}))

// What the big chart and the snapshot are about: one company, one sector, or all India.
export function subject({ overview, sector, symbol, page }) {
  const total = new Map(overview.months.map((m) => [m.month, m.value]))
  const withShare = (months) => months.map((m) => ({ ...m, share: m.value == null || !total.get(m.month) ? null : m.value / total.get(m.month) }))
  if (symbol) return { ...page, title: page.symbol, sub: `${page.name} · ${page.sector}`, symbols: [symbol] }
  const chosen = overview.sectors.find((s) => s.name === sector)
  if (chosen) return { ...chosen, title: chosen.name, sub: `NSE sector · ${chosen.companies.length} listed companies`, months: withShare(chosen.months), symbols: chosen.companies.map((c) => c.symbol) }
  return { title: 'All India', sub: 'Every vehicle registered, every maker', months: withShare(overview.months), symbols: overview.sectors.flatMap((s) => s.companies.map((c) => c.symbol)) }
}

const growthFrom = (months, month, back) => {
  const finished = months.filter((m) => m.complete)
  const at = finished.findIndex((m) => m.month === month)
  const [now, before] = [finished[at]?.value, finished[at - back]?.value]
  return now != null && before ? now / before - 1 : null
}

function mainPanel(about, view, { metric, onmetric, onclear, onopen, symbol }) {
  const finished = about.months.filter((m) => m.complete && m.value != null)
  const now = about.months.find((m) => m.month === view.month)
  const values = finished.map((m) => m.value)
  const share = metric === 'share'
  return box(h('span', {}, about.title, ' ', h('small', {}, about.sub)), 'main', [
    symbol && h('button', { type: 'button', class: 'linkish', onclick: onopen }, 'Full page →'),
    symbol && h('button', { type: 'button', class: 'linkish', 'aria-label': 'Clear the company', onclick: onclear }, '✕'),
    choices({ value: 'Registrations', share: 'Share of India' }, metric, onmetric),
  ],
  h('div', { class: 'quote' },
    h('strong', {}, share ? percent(now?.share, 2) : number(now?.value)), h('span', { class: 'sub' }, monthName(view.month)),
    h('dl', {}, h('dt', {}, 'Year'), h('dd', {}, change(growthFrom(about.months, view.month, 12))), h('dt', {}, 'Month'), h('dd', {}, change(growthFrom(about.months, view.month, 1))),
      h('dt', {}, 'High'), h('dd', {}, number(values.length ? Math.max(...values) : null)), h('dt', {}, 'Low'), h('dd', {}, number(values.length ? Math.min(...values) : null)))),
  lineChart({
    labels: YEAR, series: twoYears(about.months, (m) => (share ? m.share : m.value)), height: 232, label: `${about.title} by month`,
    ...(share ? { format: (v) => percent(v), exact: (v) => percent(v, 2) } : { exact: number }),
  }),
  h('div', { class: 'strip-label' }, 'Registrations, growth on last year'), growthStrip(YEAR, growthByMonth(about.months)))
}

function snapshotPanel(about, view, moved, anchor) {
  const now = about.months.find((m) => m.month === view.month)
  const open = about.months.find((m) => m.month === view.open_month)
  const mine = (rows) => rows.filter((row) => about.symbols.includes(row.symbol))
  const pace = moved && mine(dailyPace(moved)).reduce((sum, row) => sum + row.perDay, 0)
  const late = moved && mine(lateChanges(moved)).reduce((sum, row) => sum + row.added, 0)
  const best = about.months.filter((m) => m.complete && m.value != null).reduce((top, m) => (top && top.value >= m.value ? top : m), null)
  const india = about.title === 'All India'
  const covered = view.sectors.flatMap((s) => s.companies).reduce((sum, c) => sum + (c.value ?? 0), 0)
  const part = india ? covered / view.total : now?.share
  const scope = india ? 'listed companies' : ''
  return box('Snapshot', 'snap', h('span', { class: 'sub' }, monthName(view.month)),
    h('div', { class: 'cells' },
      cell('Registered', number(now?.value), monthName(view.month)),
      cell(view.open_month ? `${monthName(view.open_month)} so far` : 'This month', number(open?.value), open ? 'still rising' : 'not started'),
      cell('On last year', change(growthFrom(about.months, view.month, 12)), 'finished month'),
      cell('On last month', change(growthFrom(about.months, view.month, 1)), 'finished month'),
      cell('Per day now', moved ? number(Math.round(pace)) : '–', moved ? scope || `since ${shortDay(moved.start)}` : 'needs 2 collections'),
      cell('Late changes', moved ? plus(late) : '–', moved ? scope || 'to finished months' : 'needs 2 collections'),
      cell('Best month', number(best?.value), monthName(best?.month)),
      cell('Known at', shortDay(view.known_at), time(view.known_at).split(', ')[1])),
    h('div', { class: 'part' }, h('span', {}, india ? 'Listed companies' : about.title, h('b', {}, percent(part))), h('span', {}, h('b', {}, percent(part == null ? null : 1 - part)), 'Rest of India'),
      partBar(part)),
    h('details', {}, h('summary', {}, 'Proof of the source file'), anchor ? proof(anchor) : empty('No file to show.')))
}

function partBar(part) {
  const bar = h('div', { class: 'part-bar' }, h('i'))
  bar.firstChild.style.width = `${(part ?? 0) * 100}%`
  return bar
}

function mixPanel(mixes, { mix, onmix }) {
  const side = choices({ fuel: 'Fuel', vehicle_category: 'Vehicle' }, mix, onmix)
  const { rows, error } = mixes[mix]
  if (error) return box('What India is buying', 'mix', side, empty(`Not available: ${error}`))
  const { months, families } = familyShares(rows, MIX_FAMILY[mix])
  const colored = families.map((family) => ({ ...family, color: familyColor(family.name) }))
  const [biggest, ...others] = colored
  const smaller = others.filter((family) => family.name !== 'Other')
  return box('What India is buying', 'mix', side,
    lineChart({
      labels: months.map((m) => `${shortMonth(m)} ${m.slice(2, 4)}`), height: 190, label: 'Share of registrations by month', named: false,
      series: smaller.map((family) => ({ ...family, values: family.shares })), format: (v) => percent(v, 0), exact: (v) => percent(v),
    }),
    note(`${biggest.name}, at ${percent(biggest.shares.at(-1))}, is left off the chart so the rest can be read.`),
    h('div', { class: 'families' }, h('small', {}, ''), h('small', {}, 'Share'), h('small', {}, 'On year'), colored.flatMap(({ name, shares, color }) => {
      const before = shares.at(-13)
      const points = before == null ? null : (shares.at(-1) - before) * 100
      return [h('span', {}, h('i', { color }), name), h('b', {}, percent(shares.at(-1))),
        h('span', { class: 'sub' }, points == null ? '–' : `${points > 0 ? '+' : ''}${points.toFixed(1)} pts`)]
    })))
}

const SORTS = {
  symbol: ['Company', ''], value: ['Registered', 'num'], year_on_year: ['On year', 'num'], month_on_month: ['On month', 'num'],
  share: ['Share', 'num'], month_to_date: ['This month', 'num'],
}

function companiesPanel(companies, { sort, onsort, onpick, symbol, starred, onstar }) {
  const head = Object.entries(SORTS).map(([id, [label, kind]]) => [h('button', { type: 'button', onclick: () => onsort(id) }, label + (sort === id ? ' ↓' : '')), kind])
  const star = (c) => h('button', {
    type: 'button', class: 'star', 'aria-pressed': String(starred.has(c.symbol)), 'aria-label': `Watch ${c.symbol}`,
    onclick: (event) => { event.stopPropagation(); onstar(c.symbol) },
  }, starred.has(c.symbol) ? '★' : '☆')
  return box('Companies', 'list', h('span', { class: 'sub' }, `${companies.length} listed · click one to follow it`), table([['', ''], ...head, ['Trend', ''], ['', '']],
    sortCompanies(companies, sort).map((c) => h('tr', { class: `link ${c.symbol === symbol ? 'picked' : ''}`, onclick: () => onpick(c.symbol) },
      h('td', {}, star(c)), h('td', {}, h('button', { type: 'button', class: 'linkish', title: c.name }, c.symbol)),
      h('td', { class: 'num' }, number(c.value)), h('td', { class: 'num' }, change(c.year_on_year)), h('td', { class: 'num' }, change(c.month_on_month)),
      h('td', { class: 'num' }, percent(c.share, 2)), h('td', { class: 'num' }, number(c.month_to_date)), h('td', {}, sparkline(c.trend)), h('td', {}, c.needs_check && checkBadge())))))
}

function movesPanel(moved, companies, { moves, onmoves, onpick }) {
  const side = choices({ pace: 'Daily pace', late: 'Late changes' }, moves, onmoves)
  if (!moved) return box('Since the last collection', 'moves', side, empty('Needs an earlier collection to compare with. Each daily run adds one.'))
  const shown = new Set(companies.map((c) => c.symbol))
  const dates = `${shortDay(moved.start)} to ${shortDay(moved.end)}`
  const pace = dailyPace(moved).filter((row) => shown.has(row.symbol))
  const late = lateChanges(moved).filter((row) => shown.has(row.symbol))
  const rows = moves === 'pace' ? pace : late
  if (!rows.length) return box('Since the last collection', 'moves', side, empty('Nothing changed.'))
  return box('Since the last collection', 'moves', side, moves === 'pace'
    ? [rankedBars(pace.map((row) => ({ name: row.symbol, value: row.perDay, text: number(Math.round(row.perDay)), title: `${row.symbol}: registered per day`, onclick: () => onpick(row.symbol) }))), note(`Registrations added per day, ${dates}.`)]
    : [growthBars(late.map((row) => ({ name: row.symbol, value: row.added, text: plus(row.added), title: `${row.symbol}: change to months already over`, onclick: () => onpick(row.symbol) }))), note(`Added to months that were already over, ${dates}.`)])
}

export function drawDesk({ overview, page, sector, symbol, watch, mixes, moved, actions }) {
  const about = subject({ overview, sector, symbol, page })
  const all = overview.sectors.flatMap((s) => s.companies)
  const companies = watch ? all.filter((c) => actions.starred.has(c.symbol)) : overview.sectors.find((s) => s.name === sector)?.companies ?? all
  const finished = overview.months.filter((m) => m.complete)
  const rows = sortCompanies(companies, 'value').map((c) => ({
    name: c.symbol, title: c.name, values: growthByMonth(finished.map((m, i) => ({ ...m, value: c.trend[i] }))),
  }))
  const families = mixes.fuel.rows ? familyShares(mixes.fuel.rows, fuelFamily).families : []
  const lines = headlines(overview, families)
  const settings = { ...actions, symbol }
  return [
    h('div', { class: 'headlines' }, lines.map((line) => (line.symbol
      ? h('button', { type: 'button', onclick: () => actions.onpick(line.symbol) }, line.text) : h('span', {}, line.text)))),
    h('div', { class: 'desk' },
      mainPanel(about, overview, settings),
      snapshotPanel(about, overview, moved, page.months.find((m) => m.month === overview.month)),
      mixPanel(mixes, settings),
      box('Market map', 'map', h('span', { class: 'sub' }, `size: registrations in ${monthName(overview.month)} · colour: growth on last year`),
        marketMap(companies.map((c) => ({ name: c.symbol, value: c.value, growth: c.year_on_year, text: signed(c.year_on_year), title: `${c.name}: ${number(c.value)}`, picked: c.symbol === symbol })), actions.onpick)),
      box('Growth on last year, month by month', 'heat', h('span', { class: 'sub' }, `${finished.at(-1).month.slice(0, 4)}, %`), heatmap(YEAR, rows, symbol, actions.onpick)),
      companiesPanel(companies, settings), movesPanel(moved, companies, settings)),
  ]
}
