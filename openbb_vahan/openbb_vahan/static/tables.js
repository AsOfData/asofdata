import { lineChart, rankedBars } from './charts.js'
import { boxes, cell } from './desk.js'
import { h } from './dom.js'
import { feed } from './feed.js'
import { alike, exact, headlineName, headlinePick, isOver, itemName, kindsOf, lineOf, periodName, pickedOf, promiseStatus, ranking, standingOf, tableOf, wantedOf } from './figures.js'
import { dayName, shortDay } from './logic.js'
import { change, choices, empty, get, heading, note, panel, table } from './pieces.js'

// The Workbench for a feed of many tables: each has its own unit, and nothing is added across them.
// Every word about the data itself comes from the feed, so any such feed can be shown here.
const MOST_BARS = 15
export const NOTHING_PICKED = { dataset: '', unit: '', kind: '', item: '', period: '', company: '', measure: '', filed: '', filed_kind: '' }

const HELP = {
  main: 'Every figure we hold of the item you picked, as the source printed it. A gap is a missing period. Click the chart to pick a period.',
  snap: 'The figure for the period you picked, against earlier ones. “First seen” is the day we collected it. “Known on” can be earlier, if an old report carries its own date.',
  rank: 'The items of this table in the period you picked, biggest first. Totals are left out, because they would count the others twice. Click one to follow it.',
  every: 'Each period with the value we hold now, and the one before it if the source changed it.',
  firms: 'The same period, added up for each company.',
  revised: 'Past figures of this table that the source later changed, newest first. A model tested on today’s numbers would see them too early.',
}
const KEYS = 'Keys: ← → change the period. / picks an item, R replays, H hides this help, Esc goes back to the total.'

const td = (...content) => h('td', {}, ...content)
const num = (value) => h('td', { class: 'num' }, exact(value))
const named = (item) => itemName(item, feed.items)
const same = (names, name = (text) => text) => Object.fromEntries(names.map((text) => [text, name(text)]))
const unique = (rows, key) => [...new Set(rows.map((row) => row[key]))]
const oneOf = (picked, all) => (Object.hasOwn(all, picked) ? picked : Object.keys(all)[0])
// What a number was before, if the source changed it.
const earlier = (row) => [num(row.version > 1 ? row.previous_value : null), num(row.version > 1 ? row.difference : null)]
const review = (status) => (status === 'needs review' ? h('span', { class: 'badge warn', title: 'Read from a scanned page. Nobody has checked it yet.' }, '! needs review') : status ?? '–')
const field = (label, ...content) => h('div', { class: 'field' }, h('small', {}, label), ...content)
const select = (label, all, picked, onpick, id) => field(label, h('select', { id, 'aria-label': label, onchange: (event) => onpick(event.target.value) },
  Object.entries(all).map(([value, text]) => h('option', { value, selected: value === picked }, text))))

function chart(rows, label, more = {}) {
  const { periods, values } = lineOf(rows)
  return lineChart({
    labels: periods.map((period) => periodName(period, rows[0].period_type)), series: [{ name: label, color: 'var(--accent)', values, area: !more.level }],
    exact, label, room: periods[0].includes(' to ') ? 120 : 72, height: more.height, picked: more.period ? [periods.indexOf(more.period)] : [],
    onpick: more.onperiod && ((i) => values[i] != null && more.onperiod(periods[i])),
  })
}

// ---- What is picked -----------------------------------------------------------------------------

// The feed's tables, and the one on show if the view needs it. asked: only while replaying, so the latest is always the latest.
export async function loadTables(picks, view, asked, now) {
  const overview = await get('tables', asked)
  if (view !== 'desk' || !overview.datasets.length) return { ...overview, asked, now }
  const { dataset, unit } = tableOf(overview.datasets, picks)
  const [figures, changes] = await Promise.all([get('figures', { dataset: dataset.id, unit, ...asked }), get('changes', { dataset: dataset.id, ...asked })])
  return { ...overview, asked, now, dataset, unit, figures, changes, ...pickedOf(figures.rows, wantedOf(picks, feed.start), now) }
}

export function tableTools(view, { onpick, stepper }) {
  if (!view.figures) return []
  const { datasets, dataset, unit, figures, kind, item, period } = view
  const kinds = kindsOf(figures.rows)
  const rows = figures.rows.filter((row) => row.period_type === kind)
  const periods = rows.filter((row) => row.item === item).map((row) => row.period).sort()
  return [
    select('Table', Object.fromEntries(datasets.map((d) => [d.id, d.title])), dataset.id, (id) => onpick({ dataset: id, unit: '', kind: '', item: '', period: '' })),
    dataset.units.length > 1 && select('Unit', same(dataset.units), unit, (next) => onpick({ unit: next, kind: '', item: '', period: '' })),
    Object.keys(kinds).length > 1 && field('By', choices(kinds, kind, (next) => onpick({ kind: next, period: '' }))),
    select('Item', same(unique(rows, 'item').sort(), named), item, (next) => onpick({ item: next }), 'item'),
    field('Period', ...stepper(periods, period, (name) => periodName(name, kind), (next) => onpick({ period: next }))),
  ]
}

// ---- The workbench ------------------------------------------------------------------------------

function headlineBar({ headlines }, onpick) {
  return h('div', { class: 'headlines' }, headlines.map((line) => h('button', { type: 'button', onclick: () => onpick({ ...NOTHING_PICKED, ...headlinePick(line) }) },
    `${headlineName(line)}: ${exact(line.value)} ${line.unit} `, change(line.on_year), line.on_year != null && ' on last year')))
}

function snapshot(box, view, mine, now) {
  const { kind, period, unit } = view
  const best = mine.filter((row) => row.value != null).reduce((top, row) => (top && top.value >= row.value ? top : row), null)
  const { row } = now
  const running = mine.find((r) => !isOver(r.period, view.now, kind))
  return box('Snapshot', 'snap', h('span', { class: 'sub' }, periodName(period, kind)),
    h('div', { class: 'cells' },
      cell('Figure', exact(now.value), unit),
      running ? cell(`${periodName(running.period, kind)} so far`, exact(running.value), 'not over yet') : cell('Status', review(row.status), 'as the source says'),
      cell('On last year', change(now.on_year), now.on_year == null ? 'not held' : 'same period'),
      cell('On the one before', change(now.on_previous), now.on_previous == null ? 'not held' : 'the period before'),
      cell('Highest we hold', exact(best?.value), best ? periodName(best.period, kind) : ''),
      cell('Before the source changed it', exact(row.version > 1 ? row.previous_value : null), row.version > 1 ? `now ${exact(row.value)}` : 'never changed'),
      cell('First seen', shortDay(row.first_seen), dayName(row.first_seen).slice(-4)),
      cell('Known on', shortDay(row.known_on), row.known_from)))
}

const bars = (rows, name, onclick) => rankedBars(rows.map((row) => ({ name: name(row), value: row.value, text: exact(row.value), title: `${name(row)}: ${exact(row.value)}`, onclick: onclick && (() => onclick(row)) })))

function rankPanel(box, { figures, kind, period, unit, item }, onpick) {
  const ranked = ranking(alike(figures.rows, item).filter((row) => row.period_type === kind), period)
  return box('Biggest first', 'rank', h('span', { class: 'sub' }, `${periodName(period, kind)}, ${unit}`), ranked
    ? [bars(ranked.rows.slice(0, MOST_BARS), (row) => named(row.item), (row) => onpick({ item: row.item })), ranked.rows.length > MOST_BARS && note(`The ${MOST_BARS} largest of ${ranked.rows.length}.`)]
    : empty('No figures to rank for this period.'))
}

function everyPanel(box, mine, { item, kind, period }, onpick) {
  return box('Every period', 'every', h('span', { class: 'sub' }, named(item)), table([['Period', ''], ['Value', 'num'], ['Status', ''], ['First seen', ''], ['Known on', ''], ['Known from', ''], ['Earlier value', 'num'], ['Difference', 'num']],
    [...mine].reverse().map((row) => h('tr', { class: `link ${row.period === period ? 'picked' : ''}`, onclick: () => onpick({ period: row.period }) },
      td(h('button', { type: 'button', class: 'linkish' }, periodName(row.period, kind))), num(row.value), td(review(row.status)), td(dayName(row.first_seen)), td(dayName(row.known_on)), td(row.known_from), earlier(row)))))
}

const changeRows = (rows, withTable) => table([['Known on', ''], ...(withTable ? [['Table', '']] : []), ['Item', ''], ['Period', ''], ['Before', 'num'], ['After', 'num'], ['Difference', 'num'], ['Unit', ''], ['Known from', ''], ['First seen', '']],
  rows.map((row) => h('tr', {}, td(dayName(row.known_on)), withTable && td(row.title), td(named(row.item)), td(periodName(row.period, row.period_type)), num(row.previous_value), num(row.value), num(row.difference), td(row.unit), td(row.known_from), td(dayName(row.first_seen)))))

export function drawTables(view, { onpick, onwide, wide, help }) {
  if (!view.figures) return [empty('Nothing had been collected by then.')]
  const { figures, item, kind, period, unit, changes } = view
  const box = boxes({ wide, onwide, help }, HELP)
  const mine = figures.rows.filter((row) => row.period_type === kind && row.item === item)
  const now = standingOf(mine, period)
  const firms = kind === 'month' && figures.by_company?.months[period]
  return [
    headlineBar(view, onpick),
    help && h('p', { class: 'how' }, KEYS),
    h('div', { class: 'desk no-mix' },
      box(h('span', {}, named(item), ' ', h('small', {}, `${figures.title} · ${unit}`)), 'main', null,
        h('div', { class: 'quote' }, h('strong', {}, exact(now.value)), h('span', { class: 'sub' }, `${unit}, ${periodName(period, kind)}`),
          h('dl', {}, h('dt', {}, 'On last year'), h('dd', {}, change(now.on_year)), h('dt', {}, 'On the one before'), h('dd', {}, change(now.on_previous)))),
        chart(mine, named(item), { height: 260, period, onperiod: (next) => onpick({ period: next }) }),
        unit.includes('as printed') && note('From the source’s old reports, which print fewer digits.')),
      snapshot(box, view, mine, now),
      rankPanel(box, view, onpick),
      everyPanel(box, mine, view, onpick),
      firms && box('By company', 'firms', h('span', { class: 'sub' }, `${periodName(period, kind)}, ${unit}`), bars(firms, (row) => row.company), note(figures.by_company.note)),
      box('What the source changed', `revised${firms ? '' : ' alone'}`, h('span', { class: 'sub' }, `${figures.title} · ${exact(changes.total)} changes`),
        changes.rows.length ? changeRows(changes.rows) : empty('Nothing in this table has changed yet.'))),
  ]
}

// ---- Companies ----------------------------------------------------------------------------------

function drawResults(results, picks, symbol, onpick) {
  const companies = unique(results, 'company').sort()
  const company = [picks.company, companies.find((code) => symbol && feed.companies[code]?.symbol === symbol), companies[0]].find((code) => companies.includes(code))
  const own = results.filter((row) => row.company === company)
  const measures = unique(own, 'measure')
  const measure = measures.includes(picks.measure) ? picks.measure : measures[0]
  const measured = own.filter((row) => row.measure === measure)
  const items = unique(measured, 'item')
  const item = items.includes(picks.filed) ? picks.filed : items[0]
  const kinds = kindsOf(measured.filter((row) => row.item === item))
  const kind = oneOf(picks.filed_kind, kinds)
  const rows = measured.filter((row) => row.item === item && row.period_type === kind).sort((a, b) => a.period.localeCompare(b.period))
  const units = unique(rows, 'unit') // a company can change from crore to lakh, and those must not share a line
  return [
    h('div', { class: 'pick' },
      select('Company', same(companies), company, (next) => onpick({ company: next, filed: '' })), select('Measure', same(measures), measure, (next) => onpick({ measure: next, filed: '' })),
      items.length > 1 && select('Figures of', same(items), item, (next) => onpick({ filed: next })), field('By', choices(kinds, kind, (next) => onpick({ filed_kind: next })))),
    h('div', { class: 'split' }, units.map((unit) => {
      const line = rows.filter((row) => row.unit === unit)
      return line.length > 1 && panel(`${item}: ${measure}, ${unit}`, chart(line, measure))
    })),
    panel(`${item}: ${measure}, from the company’s filings`, table([['Period', ''], ['Value', 'num'], ['Unit', ''], ['Status', ''], ['Quarters add up', ''], ['Filed on', ''], ['First seen', ''], ['Earlier value', 'num'], ['Difference', 'num']],
      [...rows].reverse().map((row) => h('tr', {}, td(periodName(row.period, kind)), num(row.value), td(row.unit), td(review(row.status)), td(row.quarters_add_up ?? '–'), td(dayName(row.known_on)), td(dayName(row.first_seen)), earlier(row))))),
  ]
}

export async function drawFilings({ asked }, picks, symbol, onpick) {
  const { results, beside_official: beside, beside_fuel_use: fuel } = await get('companies', asked)
  const newest = (rows) => [...rows].sort((a, b) => b.period.localeCompare(a.period) || a.company.localeCompare(b.company))
  if (!results.length) return [heading('Company', ''), empty('No company filings had been collected by then.')]
  return [
    heading('Company', 'What companies filed. Company-only and group figures are kept apart.'), ...drawResults(results, picks, symbol, onpick),
    beside.length > 0 && panel(feed.beside_title, table([['Company', ''], ['Period', ''], ['Official', 'num'], ['Company’s own', 'num'], ['Difference', 'num'], ['Unit', ''], ['Status', ''], ['First seen', '']],
      newest(beside).map((row) => h('tr', {}, td(row.company), td(periodName(row.period, row.period_type)), num(row.official), num(row.own), num(row.difference), td(row.unit), td(review(row.status)), td(dayName(row.first_seen)))))),
    fuel.length > 0 && panel('Smaller companies beside All India fuel use', table([['Company', ''], ['Figures of', ''], ['Period', ''], ['Revenue', 'num'], ['Net profit', 'num'], ['Unit', ''], ['Status', ''], ['Product', ''], ['All India use', 'num'], ['Unit', ''], ['First seen', '']],
      newest(fuel).map((row) => h('tr', {}, td(row.company), td(row.item), td(periodName(row.period, row.period_type)), num(row.revenue), num(row.net_profit), td(row.unit), td(review(row.status)), td(row.product), num(row.fuel_use), td(row.fuel_use_unit), td(dayName(row.first_seen))))),
    note('Fuel use is for all of India. It is not the company’s own sales, and PPAC does not name these companies.')),
  ]
}

// ---- Promises, statements and changes -----------------------------------------------------------

// The words before a sentence say what it is about.
const quote = (row) => h('td', { class: 'said' }, row.words_before && h('small', {}, `… ${row.words_before}`), h('div', {}, row.said))
const day = (text) => td(text ? dayName(text) : '–')

export async function drawSaid({ asked }) {
  const { promises, statements, waiting } = await get('said', asked)
  return [
    heading('Promises and statements', 'Copied word for word, and approved by a person'),
    waiting > 0 && note(`${exact(waiting)} more ${waiting === 1 ? 'waits' : 'wait'} for a person to approve.`),
    panel('Promises against results', promises.length ? table([['Company', ''], ['What was said', ''], ['Due by', ''], ['Status', ''], ['What happened', ''], ['Said on', ''], ['Said in', ''], ['First seen', '']],
      promises.map((row) => h('tr', {}, td(row.companies.join(', ') || row.said_by || '–'), quote(row), day(row.due_by), td(promiseStatus(row)), td(row.what_happened ?? '–'), day(row.said_on), h('td', { class: 'source-name' }, row.document), day(row.first_seen)))) : empty('No promise has been approved yet.')),
    panel('Government statements', statements.length ? table([['Said on', ''], ['About', ''], ['What was said', ''], ['Companies', ''], ['Said by', ''], ['Said in', ''], ['First seen', '']],
      statements.map((row) => h('tr', {}, day(row.said_on), td(row.topics.join(', ') || '–'), quote(row), td(row.companies.join(', ') || '–'), td(row.said_by), h('td', { class: 'source-name' }, row.document), day(row.first_seen)))) : empty('No government statement has been approved yet.')),
    note('Government statements are from the government’s own press releases. A dash under “Said on” means the document gives no day.'),
  ]
}

export async function drawAllChanges({ asked }) {
  const { total, rows } = await get('changes', asked)
  return [
    heading('What changed', 'Past figures that the source later changed, newest first'),
    panel(total > rows.length ? `The latest ${exact(rows.length)} of ${exact(total)} changes` : `${exact(total)} changes`, rows.length ? changeRows(rows, true) : empty('Nothing has changed yet.')),
    note('A number that was only printed with fewer digits is not counted as a change.'),
  ]
}
