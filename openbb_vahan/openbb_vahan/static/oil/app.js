import { lineChart, rankedBars } from '../charts.js'
import { h } from '../dom.js'
import { dayName, monthName } from '../logic.js'
import { change, choices, empty, get, heading, note, panel, table, tile } from '../pieces.js'
import { exact, firstItem, itemName, kindsOf, lineOf, periodName, promiseStatus, ranking } from './figures.js'

const VIEWS = { overview: 'Overview', figures: 'All figures', companies: 'Companies', said: 'Promises and statements', changes: 'What changed' }
const MOST_BARS = 15
const THEME = 'asofdata-theme' // shared with the other dashboard pages

const $ = (id) => document.getElementById(id)
const state = { view: 'overview', dataset: 'fuel_use', unit: '', kind: '', item: '', company: '', measure: '', filed: '', filed_kind: '' }
let drawing = 0

const field = (label, content) => h('label', { class: 'field' }, h('small', {}, label), content)
const select = (label, all, picked, onpick) => field(label, h('select', { onchange: (event) => onpick(event.target.value) },
  Object.entries(all).map(([value, text]) => h('option', { value, selected: value === picked }, text))))
const same = (names, name = (text) => text) => Object.fromEntries(names.map((text) => [text, name(text)]))
const unique = (rows, key) => [...new Set(rows.map((row) => row[key]))]
const oneOf = (picked, all) => (Object.hasOwn(all, picked) ? picked : Object.keys(all)[0])
const cell = (...content) => h('td', {}, ...content)
const num = (value) => h('td', { class: 'num' }, exact(value))
// What a number was before, if the source changed it.
const earlier = (row) => [num(row.version > 1 ? row.previous_value : null), num(row.version > 1 ? row.difference : null)]
const review = (status) => (status === 'needs review' ? h('span', { class: 'badge warn', title: 'Read from a scanned page. Nobody has checked it yet.' }, '! needs review') : status ?? '–')

function chart(rows, label) {
  const { periods, values } = lineOf(rows)
  return lineChart({ labels: periods.map((period) => periodName(period, rows[0].period_type)), series: [{ name: label, color: 'var(--series-1)', values }], exact, label, room: periods[0].includes(' to ') ? 120 : 72 })
}

// ---- Views --------------------------------------------------------------------------------------

function drawHeadline(row) {
  return tile(`${row.title}, ${monthName(row.period)}`, exact(row.value), h('small', {}, row.unit),
    h('div', {}, change(row.on_year), row.on_year != null && ' on last year'), h('small', {}, `First seen ${dayName(row.first_seen)}${row.status ? ` · ${row.status}` : ''}`))
}

const bars = (rows, name) => rankedBars(rows.map((row) => ({ name: name(row), value: row.value, text: exact(row.value), title: `${name(row)}: ${exact(row.value)}` })))

async function drawOverview(overview) {
  const load = (dataset, unit) => (overview.datasets.some((d) => d.id === dataset && d.units.includes(unit)) ? get('oil/figures', { dataset, unit }) : null)
  const [fuel, price] = await Promise.all([load('fuel_use', 'thousand tonnes'), load('crude_price', 'US dollars a barrel')])
  const used = fuel && ranking(fuel.rows)
  const total = fuel?.rows.filter((row) => row.item === 'TOTAL' && row.period_type === 'month') ?? []
  const crude = overview.crude_by_company
  return [
    heading('India’s oil and gas', 'The latest month that is over, from official figures'),
    h('div', { class: 'tiles' }, overview.headlines.map(drawHeadline)),
    h('div', { class: 'split' },
      total.length > 0 && panel('Fuel used in India by month, thousand tonnes', chart(total, 'Fuel used')),
      price && panel('Crude oil price, Indian basket, US dollars a barrel', chart(price.rows, 'Price'), note('The latest month may still be running.'))),
    h('div', { class: 'split' },
      used && panel(`Fuel used by product, ${periodName(used.period, 'month')}, thousand tonnes`, bars(used.rows, (row) => itemName(row.item))),
      crude && panel(`Crude oil processed by company, ${periodName(crude.period, 'month')}, ${crude.unit}`, bars(crude.rows, (row) => row.company),
        note('Added up from each company’s refineries. Joint ventures (HMEL, HRRL, NRL) are separate.'))),
  ]
}

async function drawFigures({ datasets }) {
  const dataset = datasets.find((d) => d.id === state.dataset) ?? datasets[0]
  const unit = dataset.units.includes(state.unit) ? state.unit : dataset.units[0]
  const { title, rows: all } = await get('oil/figures', { dataset: dataset.id, unit })
  const kinds = kindsOf(all)
  const kind = oneOf(state.kind, kinds)
  const rows = all.filter((row) => row.period_type === kind)
  const items = unique(rows, 'item').sort()
  const item = items.includes(state.item) ? state.item : firstItem(rows)
  const mine = rows.filter((row) => row.item === item)
  const ranked = ranking(rows)
  return [
    heading(title, unit),
    h('div', { class: 'pick' },
      select('Table', Object.fromEntries(datasets.map((d) => [d.id, d.title])), dataset.id, (id) => go({ dataset: id, unit: '', kind: '', item: '' })),
      dataset.units.length > 1 && select('Unit', same(dataset.units), unit, (next) => go({ unit: next, kind: '', item: '' })),
      Object.keys(kinds).length > 1 && field('By', choices(kinds, kind, (next) => go({ kind: next }))),
      select('Item', same(items, itemName), item, (next) => go({ item: next }))),
    unit.includes('as printed') && note('From PPAC’s old monthly reports, which print fewer digits.'),
    h('div', { class: 'split' },
      new Set(mine.map((row) => row.period)).size > 1 && panel(`${itemName(item)}, ${unit}`, chart(mine, itemName(item))),
      ranked && ranked.rows.length > 1 && panel(`Latest: ${periodName(ranked.period, kind)}, ${unit}`, bars(ranked.rows.slice(0, MOST_BARS), (row) => itemName(row.item)),
        ranked.rows.length > MOST_BARS && note(`The ${MOST_BARS} largest of ${ranked.rows.length}.`))),
    panel(`${itemName(item)}, every period`, table([['Period', ''], ['Value', 'num'], ['Status', ''], ['First seen', ''], ['Known on', ''], ['Known from', ''], ['Earlier value', 'num'], ['Difference', 'num']],
      [...mine].reverse().map((row) => h('tr', {}, cell(periodName(row.period, kind)), num(row.value), cell(review(row.status)), cell(dayName(row.first_seen)), cell(dayName(row.known_on)), cell(row.known_from), earlier(row)))),
    note('“First seen” is the day we collected the number. “Known on” can be earlier, if an old report or filing carries its own date.')),
  ]
}

function drawResults(results) {
  const companies = unique(results, 'company').sort()
  const company = companies.includes(state.company) ? state.company : companies[0]
  const own = results.filter((row) => row.company === company)
  const measures = unique(own, 'measure')
  const measure = measures.includes(state.measure) ? state.measure : measures[0]
  const measured = own.filter((row) => row.measure === measure)
  const items = unique(measured, 'item')
  const item = items.includes(state.filed) ? state.filed : items[0]
  const kinds = kindsOf(measured.filter((row) => row.item === item))
  const kind = oneOf(state.filed_kind, kinds)
  const rows = measured.filter((row) => row.item === item && row.period_type === kind).sort((a, b) => a.period.localeCompare(b.period))
  const units = unique(rows, 'unit') // a company can change from crore to lakh, and those must not share a line
  return [
    h('div', { class: 'pick' },
      select('Company', same(companies), company, (next) => go({ company: next, filed: '' })), select('Measure', same(measures), measure, (next) => go({ measure: next, filed: '' })),
      items.length > 1 && select('Figures of', same(items), item, (next) => go({ filed: next })), field('By', choices(kinds, kind, (next) => go({ filed_kind: next })))),
    h('div', { class: 'split' }, units.map((unit) => {
      const line = rows.filter((row) => row.unit === unit)
      return line.length > 1 && panel(`${item}: ${measure}, ${unit}`, chart(line, measure))
    })),
    panel(`${item}: ${measure}, from the company’s filings`, table([['Period', ''], ['Value', 'num'], ['Unit', ''], ['Status', ''], ['Quarters add up', ''], ['Filed on', ''], ['First seen', ''], ['Earlier value', 'num'], ['Difference', 'num']],
      [...rows].reverse().map((row) => h('tr', {}, cell(periodName(row.period, kind)), num(row.value), cell(row.unit), cell(review(row.status)), cell(row.quarters_add_up ?? '–'), cell(dayName(row.known_on)), cell(dayName(row.first_seen)), earlier(row))))),
  ]
}

async function drawCompanies() {
  const { results, beside_ppac: ppac, beside_fuel_use: fuel } = await get('oil/companies')
  const newest = (rows) => [...rows].sort((a, b) => b.period.localeCompare(a.period) || a.company.localeCompare(b.company))
  if (!results.length) return [heading('Companies', ''), empty('No company filings have been collected yet.')]
  return [
    heading('Companies', 'Company-only and group figures are kept apart'), ...drawResults(results),
    ppac.length > 0 && panel('PPAC’s figure beside the company’s own: crude oil processed', table([['Company', ''], ['Period', ''], ['PPAC', 'num'], ['Company’s own', 'num'], ['Difference', 'num'], ['Unit', ''], ['Status', ''], ['First seen', '']],
      newest(ppac).map((row) => h('tr', {}, cell(row.company), cell(periodName(row.period, row.period_type)), num(row.ppac), num(row.own), num(row.difference), cell(row.unit), cell(review(row.status)), cell(dayName(row.first_seen)))))),
    fuel.length > 0 && panel('Smaller companies beside All India fuel use', table([['Company', ''], ['Figures of', ''], ['Period', ''], ['Revenue', 'num'], ['Net profit', 'num'], ['Unit', ''], ['Status', ''], ['Product', ''], ['All India use', 'num'], ['Unit', ''], ['First seen', '']],
      newest(fuel).map((row) => h('tr', {}, cell(row.company), cell(row.item), cell(periodName(row.period, row.period_type)), num(row.revenue), num(row.net_profit), cell(row.unit), cell(review(row.status)), cell(row.product), num(row.fuel_use), cell(row.fuel_use_unit), cell(dayName(row.first_seen))))),
    note('Fuel use is for all of India. It is not the company’s own sales, and PPAC does not name these companies.')),
  ]
}

// The words before a sentence say what it is about.
const quote = (row) => h('td', { class: 'said' }, row.words_before && h('small', {}, `… ${row.words_before}`), h('div', {}, row.said))
const day = (text) => cell(text ? dayName(text) : '–')

async function drawSaid() {
  const { promises, statements, waiting } = await get('oil/said')
  return [
    heading('Promises and statements', 'Copied word for word, and approved by a person'),
    waiting > 0 && note(`${exact(waiting)} more ${waiting === 1 ? 'waits' : 'wait'} for a person to approve.`),
    panel('Promises against results', promises.length ? table([['Company', ''], ['What was said', ''], ['Due by', ''], ['Status', ''], ['What happened', ''], ['Said on', ''], ['Said in', ''], ['First seen', '']],
      promises.map((row) => h('tr', {}, cell(row.companies.join(', ') || row.said_by || '–'), quote(row), day(row.due_by), cell(promiseStatus(row)), cell(row.what_happened ?? '–'), day(row.said_on), h('td', { class: 'source-name' }, row.document), day(row.first_seen)))) : empty('No promise has been approved yet.')),
    panel('Government statements', statements.length ? table([['Said on', ''], ['About', ''], ['What was said', ''], ['Companies', ''], ['Said by', ''], ['Said in', ''], ['First seen', '']],
      statements.map((row) => h('tr', {}, day(row.said_on), cell(row.topics.join(', ') || '–'), quote(row), cell(row.companies.join(', ') || '–'), cell(row.said_by), h('td', { class: 'source-name' }, row.document), day(row.first_seen)))) : empty('No government statement has been approved yet.')),
    note('Government statements are from the government’s own press releases. A dash under “Said on” means the document gives no day.'),
  ]
}

async function drawChanges() {
  const { total, rows } = await get('oil/changes')
  return [
    heading('What changed', 'Past figures that PPAC later changed, newest first'),
    panel(total > rows.length ? `The latest ${exact(rows.length)} of ${exact(total)} changes` : `${exact(total)} changes`, rows.length ? table([['Known on', ''], ['Table', ''], ['Item', ''], ['Period', ''], ['Before', 'num'], ['After', 'num'], ['Difference', 'num'], ['Unit', ''], ['Known from', ''], ['First seen', '']],
      rows.map((row) => h('tr', {}, cell(dayName(row.known_on)), cell(row.title), cell(itemName(row.item)), cell(periodName(row.period, row.period_type)), num(row.previous_value), num(row.value), num(row.difference), cell(row.unit), cell(row.known_from), cell(dayName(row.first_seen))))) : empty('Nothing has changed yet.')),
    note('A number that was only printed with fewer digits is not counted as a change.'),
  ]
}

const LOADERS = { overview: drawOverview, figures: drawFigures, companies: drawCompanies, said: drawSaid, changes: drawChanges }

// ---- Frame --------------------------------------------------------------------------------------

async function draw() {
  const mine = ++drawing
  $('tabs').replaceChildren(...Object.entries(VIEWS).map(([id, label]) => h('button', { type: 'button', 'aria-current': id === state.view && 'page', onclick: () => go({ view: id }) }, label)))
  let content
  try {
    const overview = await get('oil')
    content = overview.datasets.length ? await LOADERS[state.view](overview) : [empty('No oil and gas figures have been collected yet. Run the collector first.')]
  } catch (error) {
    content = [empty(`Could not show this: ${error.message}`)]
  }
  if (mine === drawing) $('main').replaceChildren(...content.flat().filter(Boolean)) // unless a newer choice was made meanwhile
}

function go(next) {
  Object.assign(state, next)
  history.replaceState(null, '', `#${new URLSearchParams(Object.entries(state).filter(([, value]) => value))}`)
  return draw()
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme
  try { localStorage.setItem(THEME, JSON.stringify(theme)) } catch { /* private window: not kept */ }
}

function readAddress() {
  const address = Object.fromEntries(new URLSearchParams(location.hash.slice(1)))
  for (const key of Object.keys(state)) if (address[key]) state[key] = address[key]
  if (!Object.hasOwn(VIEWS, state.view)) state.view = 'overview'
}

function start() {
  let theme = 'dark'
  try { theme = JSON.parse(localStorage.getItem(THEME)) ?? theme } catch { /* private window */ }
  setTheme(theme)
  $('theme').onclick = () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark')
  window.addEventListener('hashchange', () => { readAddress(); draw() })
  readAddress()
  draw()
}

start()
