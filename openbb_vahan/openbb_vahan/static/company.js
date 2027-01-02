import { growthStrip } from './charts.js'
import { h } from './dom.js'
import { feed } from './feed.js'
import { companyOf, exact, growthIn, isOver, kindsOf, lineOf, periodName, standingOf } from './figures.js'
import { dayName } from './logic.js'
import { change, choices, empty, get, heading, note, panel, table, tile } from './pieces.js'
import { chart, earlier, field, num, review, same, select, td, unique } from './tables.js'

// One company's page, in the same layout as a vehicle maker's: what it reported, whoever collected it.
const MOST_STRIP = 24 // growth bars that fit in a panel
const oneOf = (picked, all) => (Object.hasOwn(all, picked) ? picked : Object.keys(all)[0])
const sentence = (text) => text[0].toUpperCase() + text.slice(1)

// What companies reported, and which part of it is picked.
export async function loadCompany(picks, symbol, asked, now) {
  const { results, beside_official: beside, beside_fuel_use: fuel } = await get('companies', asked)
  if (!results.length) return { results, now }
  const { companies, company, own, measures, measure } = companyOf(results, picks, symbol, feed)
  const measured = own.filter((row) => row.measure === measure)
  const items = unique(measured, 'item')
  const item = items.includes(picks.filed) ? picks.filed : items[0]
  const kinds = kindsOf(measured.filter((row) => row.item === item))
  const kind = oneOf(picks.filed_kind || feed.start?.kind, kinds)
  const rows = measured.filter((row) => row.item === item && row.period_type === kind).sort((a, b) => a.period.localeCompare(b.period))
  const first = rows.filter((row) => row.unit === rows[0].unit) // a company can change from crore to lakh, and those must not share a line
  const over = first.filter((row) => row.value != null && isOver(row.period, now, kind))
  const period = first.some((row) => row.period === picks.filed_period) ? picks.filed_period : (over.at(-1) ?? first.at(-1)).period
  return { results, beside, fuel, now, companies, company, measures, measure, items, item, kinds, kind, rows, units: unique(rows, 'unit'), first, period }
}

export function companyTools(view, onpick) {
  if (!view.results.length) return []
  const { companies, company, measures, measure, items, item, kinds, kind } = view
  return [
    select('Company', same(companies), company, (next) => onpick({ company: next, filed: '', filed_period: '' })),
    select('Measure', same(measures, sentence), measure, (next) => onpick({ measure: next, filed: '', filed_period: '' })),
    items.length > 1 && select('Figures of', same(items), item, (next) => onpick({ filed: next, filed_period: '' })),
    field('By', choices(kinds, kind, (next) => onpick({ filed_kind: next, filed_period: '' }))),
  ]
}

function behind({ first, kind, period, measure, item }, now, onpick) {
  const { row } = now
  const picker = h('select', { 'aria-label': 'Period', onchange: (event) => onpick({ filed_period: event.target.value }) },
    [...first].reverse().map((r) => h('option', { value: r.period, selected: r.period === period }, periodName(r.period, kind))))
  const name = periodName(period, kind)
  const fact = (label, ...value) => [h('dt', {}, label), h('dd', {}, ...value)]
  return [
    h('div', { class: 'title' }, h('h1', {}, 'Look behind one period'), picker),
    h('div', { class: 'split' },
      panel(`How ${name} changed`, row.version > 1
        ? [h('dl', { class: 'proof' }, fact('Before', exact(row.previous_value)), fact('Now', h('b', {}, exact(row.value))), fact('Difference', exact(row.difference)), fact('Versions', exact(row.version))), note('The last change is shown. Every version stays in our files.')]
        : empty('It was never changed.')),
      panel(`When ${name} was known`, h('dl', { class: 'proof' }, fact('Number', h('b', {}, exact(row.value)), ` ${row.unit}`), fact('Is', `${sentence(measure)}, ${item}`),
        fact('Known on', dayName(row.known_on)), fact('That day is from', row.known_from), fact('First seen by us', dayName(row.first_seen)), row.status && fact('Status', review(row.status))))),
  ]
}

const newest = (rows) => [...rows].sort((a, b) => b.period.localeCompare(a.period) || a.company.localeCompare(b.company))

function besideOfficial({ beside, fuel }) {
  return [
    beside.length > 0 && panel(feed.beside_title, table([['Company', ''], ['Period', ''], ['Official', 'num'], ['Company’s own', 'num'], ['Difference', 'num'], ['Unit', ''], ['Status', ''], ['First seen', '']],
      newest(beside).map((row) => h('tr', {}, td(row.company), td(periodName(row.period, row.period_type)), num(row.official), num(row.own), num(row.difference), td(row.unit), td(review(row.status)), td(dayName(row.first_seen)))))),
    fuel.length > 0 && panel('Smaller companies beside All India fuel use', table([['Company', ''], ['Figures of', ''], ['Period', ''], ['Revenue', 'num'], ['Net profit', 'num'], ['Unit', ''], ['Status', ''], ['Product', ''], ['All India use', 'num'], ['Unit', ''], ['First seen', '']],
      newest(fuel).map((row) => h('tr', {}, td(row.company), td(row.item), td(periodName(row.period, row.period_type)), num(row.revenue), num(row.net_profit), td(row.unit), td(review(row.status)), td(row.product), num(row.fuel_use), td(row.fuel_use_unit), td(dayName(row.first_seen))))),
    note('Fuel use is for all of India. It is not the company’s own sales, and PPAC does not name these companies.')),
  ]
}

// alsoIn: links to the other feeds that cover this company.
export function drawCompanyPage(view, { onpick, alsoIn }) {
  if (!view.results.length) return [heading('Company', ''), empty('No company figures had been collected by then.')]
  const { company, item, kind, measure, rows, units, first, period, now: moment } = view
  const listed = feed.companies[company]
  const now = standingOf(first, period)
  const best = first.filter((row) => row.value != null).reduce((top, row) => (top && top.value >= row.value ? top : row), null)
  const { periods } = lineOf(first)
  const grown = growthIn(first, periods)
  const title = sentence(measure)
  const sums = rows.some((row) => row.quarters_add_up != null)
  const running = first.find((row) => !isOver(row.period, moment, kind))
  return [
    heading(listed?.name ?? company, [listed?.symbol, item].filter(Boolean).join(' · '), now.row.status === 'needs review' && review(now.row.status)), listed && alsoIn(listed.symbol),
    h('div', { class: 'tiles' },
      tile(`${title}, ${periodName(period, kind)}`, exact(now.value), h('small', {}, units[0])),
      tile('On the one before', change(now.on_previous)), tile('On last year', change(now.on_year)),
      tile('Highest we hold', exact(best?.value), h('small', {}, best ? periodName(best.period, kind) : '')),
      running ? tile(`${periodName(running.period, kind)} so far`, exact(running.value), h('small', {}, 'not over yet')) : tile('Known on', dayName(now.row.known_on), h('small', {}, now.row.known_from))),
    h('div', { class: 'split' },
      units.map((unit) => panel(`${title}, ${unit}`, chart(rows.filter((row) => row.unit === unit), measure, unit === units[0] ? { period, onperiod: (next) => onpick({ filed_period: next }) } : {}))),
      panel('Growth on last year', periods.length > 1 && periods.length <= MOST_STRIP && grown.some((value) => value != null) ? growthStrip(periods.map((name) => periodName(name, kind)), grown)
        : empty(grown.some((value) => value != null) ? 'Too many periods to draw. The table below has each one.' : 'Last year is not held for any of these periods.'))),
    behind(view, now, onpick),
    panel('Every period', table([['Period', ''], ['Value', 'num'], ['On last year', 'num'], ['Unit', ''], ['Status', ''], ...(sums ? [['Quarters add up', '']] : []), ['Known on', ''], ['First seen', ''], ['Earlier value', 'num'], ['Difference', 'num']],
      [...rows].reverse().map((row) => h('tr', {}, td(periodName(row.period, kind)), num(row.value), h('td', { class: 'num' }, change(standingOf(rows.filter((r) => r.unit === row.unit), row.period).on_year)),
        td(row.unit), td(review(row.status)), sums && td(row.quarters_add_up ?? '–'), td(dayName(row.known_on)), td(dayName(row.first_seen)), earlier(row))))),
    besideOfficial(view),
    note('Company-only and group figures are kept apart. Nothing is added up or converted by us.'),
  ].flat()
}
