import { growthBars, lineChart, rankedBars, sparkline } from './charts.js'
import { change, h } from './dom.js'
import {
  dayName, monthName, number, percent, runStatus, shortDay, shortMonth, signed, sortCompanies, time, YEAR, yearBefore, yearLines,
} from './logic.js'

const VIEWS = { overview: 'Overview', company: 'Company', changes: 'What changed', mix: 'Market mix', health: 'Data health' }
const MIXES = { fuel: 'Fuel', vehicle_category: 'Vehicle category', vehicle_class: 'Vehicle class', norms: 'Emission norms' }
const LINES = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)']
const REPLAY_MS = 1400

const $ = (id) => document.getElementById(id)
const state = { runs: [], at: 0, view: 'overview', symbol: 'MARUTI', mix: 'fuel', month: null, since: 0, sort: 'value', playing: null }
let drawing = 0

const store = {
  read: (key, fallback) => {
    try { return JSON.parse(localStorage.getItem(`asofdata-${key}`)) ?? fallback } catch { return fallback }
  },
  write: (key, value) => {
    try { localStorage.setItem(`asofdata-${key}`, JSON.stringify(value)) } catch { /* private window: not kept */ }
  },
}
let starred = new Set(store.read('starred', []))

async function get(path, params = {}) {
  const reply = await fetch(`/api/${path}?${new URLSearchParams(params)}`)
  const body = await reply.json().catch(() => ({}))
  if (!reply.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `the server answered ${reply.status}`)
  return body
}

const asOf = () => state.runs[state.at].as_of
const isLatest = () => state.at === state.runs.length - 1

// ---- Pieces -------------------------------------------------------------------------------------

const tile = (label, value, ...more) => h('div', { class: 'tile' }, h('small', {}, label), h('strong', {}, value), ...more)
const panel = (title, ...content) => h('section', { class: 'panel' }, h('h2', {}, title), ...content)
const note = (...text) => h('p', { class: 'note' }, ...text)
const empty = (text) => h('p', { class: 'empty' }, text)
const checkBadge = () => h('span', { class: 'badge warn', title: 'Not every Vahan name behind this company is fully checked' }, '! match to check')
const heading = (title, sub, ...side) => h('div', { class: 'title' }, h('div', {}, h('h1', {}, title), h('div', { class: 'sub' }, sub)), ...side)

const table = (columns, rows) => h('div', { class: 'scroll' }, h('table', {},
  h('thead', {}, h('tr', {}, columns.map(([label, kind]) => h('th', { class: kind }, label)))), h('tbody', {}, rows)))

const choices = (options, picked, onpick) => h('div', { class: 'choices' }, Object.entries(options).map(([key, label]) =>
  h('button', { type: 'button', 'aria-pressed': String(key === picked), onclick: () => onpick(key) }, label)))

// ---- Views --------------------------------------------------------------------------------------

const SORTS = {
  symbol: ['Company', ''], value: ['Registered', 'num'], month_on_month: ['On month', 'num'], year_on_year: ['On year', 'num'],
  share: ['Share of India', 'num'], month_to_date: ['This month so far', 'num'],
}

function companyTable(companies) {
  const head = Object.entries(SORTS).map(([id, [label, kind]]) => [h('button', {
    type: 'button', onclick: () => go({ sort: id }),
  }, label + (state.sort === id ? ' ↓' : '')), kind])
  return table([...head, ['Trend', ''], ['', '']], sortCompanies(companies, state.sort).map((c) => h('tr', { class: 'link', onclick: () => openCompany(c.symbol) },
    h('td', {}, h('button', { type: 'button', class: 'linkish' }, c.symbol), ' ', h('span', { class: 'sub' }, c.name)),
    h('td', { class: 'num' }, number(c.value)), h('td', { class: 'num' }, change(c.month_on_month)),
    h('td', { class: 'num' }, change(c.year_on_year)), h('td', { class: 'num' }, percent(c.share, 2)),
    h('td', { class: 'num' }, number(c.month_to_date)), h('td', {}, sparkline(c.trend)),
    h('td', {}, c.needs_check && checkBadge()))))
}

function drawOverview(view) {
  const companies = view.sectors.flatMap((sector) => sector.companies)
  const covered = companies.reduce((sum, c) => sum + (c.value ?? 0), 0)
  const growth = companies.filter((c) => c.year_on_year != null).sort((a, b) => b.year_on_year - a.year_on_year)
  return [
    heading(`${monthName(view.month)} registrations`, `Last finished month · collected ${time(view.known_at)}`),
    h('div', { class: 'tiles' },
      tile('All vehicles registered in India', number(view.total)),
      tile('From the listed companies here', percent(covered / view.total), h('small', {}, `${companies.length} companies, ${number(covered)} vehicles`)),
      view.sectors.map((sector) => tile(sector.name, number(sector.value), change(sector.year_on_year), ' on year · ', change(sector.month_on_month), ' on month'))),
    h('div', { class: 'split' }, view.sectors.map((sector) => panel(`${sector.name}: registrations by month`,
      lineChart({ labels: YEAR, series: twoYears(sector.months, (m) => m.value), exact: number, height: 210, label: `${sector.name}, registrations by month` })))),
    view.sectors.map((sector) => panel(`${sector.name} · ${sector.companies.length} companies`, companyTable(sector.companies))),
    growth.length > 0 && panel(`Growth against ${monthName(yearBefore(view.month))}`, growthBars(growth.map((c) => ({
      name: c.symbol, value: c.year_on_year, text: signed(c.year_on_year), title: `${c.name}: ${number(c.value)}`, onclick: () => openCompany(c.symbol),
    }))), note('Last year’s month has had a year of late entries and this one has not, so growth reads slightly low at first.')),
    note('Counts cover every vehicle a company registers, from scooters to tractors, so compare a company with its own past before comparing it with others. Sectors are NSE’s, as checked on 23 Dec 2026.'),
  ]
}

const twoYears = (months, pick) => yearLines(months, pick).map((line, i, lines) => ({
  ...line, color: i === lines.length - 1 ? 'var(--series-1)' : 'var(--last-year)',
}))

function proofPanel(month) {
  const { snapshot } = month
  const result = h('div', { hidden: true })
  const say = (kind, text) => {
    result.className = `result ${kind}`
    result.textContent = text
    result.hidden = false
  }
  const verify = async () => {
    try {
      const { matches, computed } = await get('verify', { snapshot_id: snapshot.id })
      if (matches) say('good', '✓ Match. The original file is unchanged since we recorded its fingerprint.')
      else say('bad', computed ? '✕ No match. The original file has been changed.' : '✕ The original file is missing.')
    } catch (error) {
      say('bad', `✕ Could not check: ${error.message}`)
    }
  }
  return panel(`Proof for ${monthName(month.month)}`,
    h('dl', { class: 'proof' },
      h('dt', {}, 'Number'), h('dd', {}, h('b', {}, number(month.value)), month.complete ? '' : ' so far; the month was not over'),
      h('dt', {}, 'We knew it at'), h('dd', {}, time(snapshot.known_at)),
      h('dt', {}, 'Original file'), h('dd', {}, h('code', {}, snapshot.sha256))),
    h('button', { type: 'button', onclick: verify }, 'Verify this number’s file'), result,
    note('This fingerprints Vahan’s original file on this PC again. It does not yet carry an outside timestamp.'))
}

function drawCompany(page, revisions) {
  const month = page.months.find((m) => m.month === state.month)
  const values = revisions.map((r) => r.value)
  const picker = h('select', { 'aria-label': 'Month', onchange: (event) => go({ month: event.target.value }) },
    [...page.months].reverse().map((m) => h('option', { value: m.month, selected: m.month === state.month }, monthName(m.month))))
  const moved = values.at(-1) - values[0]
  return [
    heading(page.name, [page.symbol, page.isin, page.sector].join(' · '), page.needs_check && checkBadge()),
    h('div', { class: 'tiles' },
      tile(`Registered in ${monthName(page.month)}`, number(page.value)),
      tile('On the month before', change(page.month_on_month)), tile('On last year', change(page.year_on_year)),
      tile('Share of all India', percent(page.share, 2)),
      page.open_month && tile(`${monthName(page.open_month)} so far`, number(page.month_to_date), h('small', {}, 'still rising'))),
    h('div', { class: 'split' },
      panel('Registrations by month', lineChart({ labels: YEAR, series: twoYears(page.months, (m) => m.value), exact: number, label: `${page.name}, registrations by month` }),
        page.open_month && note('The hollow dot is the month still running.')),
      panel('Share of all vehicles registered in India', lineChart({ labels: YEAR, series: twoYears(page.months, (m) => m.share), format: (v) => percent(v), exact: (v) => percent(v, 2), label: `${page.name}, share by month` }))),
    h('div', { class: 'title' }, h('h1', {}, 'Look behind one month'), picker),
    h('div', { class: 'split' },
      panel(`How ${monthName(state.month)} changed as we collected it`,
        revisions.length < 2 ? empty('Needs at least two collections. Each daily run adds a point.')
          : [lineChart({ labels: revisions.map((r) => shortDay(r.known_at)), series: [{ name: 'Count we held', color: 'var(--series-1)', values }], exact: number, format: (v) => number(Math.round(v)), fromZero: false, step: true, label: 'Value by collection time' }),
            note(`${moved === 0 ? 'No change' : `${moved > 0 ? '+' : ''}${number(moved)} (${signed(moved / values[0], 2)})`} between the first and last collection. The scale does not start at zero.`)]),
      proofPanel(month)),
    panel(`Vahan names counted for ${page.symbol} in ${monthName(state.month)}`, table([['Vahan name', ''], ['Registered', 'num'], ['Link', ''], ['Checked', ''], ['Note', '']],
      month.makers.map((m) => h('tr', {}, h('td', {}, m.maker), h('td', { class: 'num' }, number(m.value)), h('td', {}, m.relation.replace('_', ' ')),
        h('td', {}, m.verified === 'yes' ? 'yes' : h('span', { class: 'badge warn' }, `! ${m.verified}`)), h('td', { class: 'wrap' }, m.note))))),
    panel('Every month', table([['Month', ''], ['Registered', 'num'], ['Share of India', 'num'], ['Month over?', ''], ['Known at', '']],
      [...page.months].reverse().map((m) => h('tr', {}, h('td', {}, monthName(m.month)), h('td', { class: 'num' }, number(m.value)), h('td', { class: 'num' }, percent(m.share, 2)),
        h('td', {}, m.complete ? 'yes' : 'so far'), h('td', {}, time(m.snapshot.known_at)))))),
  ]
}

function drawChanges(result) {
  const picker = h('select', { 'aria-label': 'Compare from', onchange: (event) => go({ since: Number(event.target.value) }) },
    state.runs.slice(0, state.at).map((run, i) => h('option', { value: i, selected: i === state.since }, time(run.as_of))))
  const late = result.changes.filter((c) => c.was_complete)
  return [
    heading('What changed between two collections', `Up to ${time(asOf())}`, h('label', {}, 'Compare from ', picker)),
    h('div', { class: 'tiles' },
      tile('Company-months that changed', number(result.changes.length)),
      tile('Of them, months already over', number(late.length), h('small', {}, 'late entries and corrections')),
      tile('Net change to finished months', number(late.reduce((sum, c) => sum + c.after - c.before, 0)))),
    panel('Every change, biggest first', result.changes.length ? table([['Company', ''], ['Sector', ''], ['Month', ''], ['Before', 'num'], ['After', 'num'], ['Difference', 'num'], ['Change', 'num'], ['When first seen', '']],
      result.changes.map((c) => h('tr', { class: 'link', onclick: () => openCompany(c.symbol, c.month) }, h('td', {}, h('button', { type: 'button', class: 'linkish' }, c.symbol)), h('td', {}, c.sector), h('td', {}, monthName(c.month)),
        h('td', { class: 'num' }, number(c.before)), h('td', { class: 'num' }, number(c.after)), h('td', { class: 'num' }, `${c.after > c.before ? '+' : ''}${number(c.after - c.before)}`),
        h('td', { class: 'num' }, signed(c.change, 2)), h('td', {}, c.was_complete ? h('span', { class: 'badge warn' }, '! month was over') : 'month still running')))) : empty('Nothing changed.')),
    note('A model tested on today’s numbers would see these corrections early. Replay shows only what was known at the time.'),
  ]
}

function drawMix(result) {
  const top = result.rows.slice(0, 4)
  const months = top[0].series.map((point) => point.month)
  return [
    heading('Market mix, all India', `${monthName(result.month)} · collected ${time(result.known_at)}`, choices(MIXES, state.mix, (mix) => go({ mix }))),
    h('div', { class: 'split' },
      panel(`Share of registrations by ${MIXES[state.mix].toLowerCase()}`, rankedBars(result.rows.slice(0, 10).map((r) => ({ name: r.name, value: r.value, text: percent(r.share), title: `${r.name}: ${number(r.value)}` })))),
      panel('Share over time, four largest', lineChart({ labels: months.map((m) => `${shortMonth(m)} ${m.slice(2, 4)}`), series: top.map((r, i) => ({ name: r.name, color: LINES[i], values: r.series.map((p) => p.share) })), format: (v) => percent(v, 0), exact: (v) => percent(v), label: 'Share by month' }))),
    panel('All of them', table([['Name on Vahan', ''], ['Registered', 'num'], ['Share', 'num'], ['On year', 'num']],
      result.rows.map((r) => h('tr', {}, h('td', {}, r.name), h('td', { class: 'num' }, number(r.value)), h('td', { class: 'num' }, percent(r.share, 2)), h('td', { class: 'num' }, change(r.year_on_year)))))),
    note('Names are exactly as Vahan gives them. Some mean the same thing: electric vehicles appear as both PURE EV and ELECTRIC(BOV).'),
  ]
}

function drawHealth() {
  const failed = state.runs.filter((run) => !runStatus(run).ok)
  return [
    heading('Data health', 'Every time the collector ran'),
    h('div', { class: 'tiles' }, tile('Collections', number(state.runs.length)), tile('Incomplete', number(failed.length)),
      tile('First', dayName(state.runs[0].as_of)), tile('Latest', dayName(state.runs.at(-1).as_of))),
    panel('Runs, newest first', table([['Finished', ''], ['Tables saved', 'num'], ['Status', ''], ['Failed or not collected', '']], [...state.runs].reverse().map((run) => {
      const { ok, text, problems } = runStatus(run)
      return h('tr', {}, h('td', {}, time(run.as_of)), h('td', { class: 'num' }, text), h('td', {}, ok ? '✓ complete' : h('span', { class: 'badge warn' }, '! incomplete')),
        h('td', { class: 'wrap' }, problems.join('; ') || '–'))
    }))),
    note('A failed table keeps its previous copy on screen, with the time that copy was collected.'),
  ]
}

const LOADERS = {
  overview: async (overview) => drawOverview(overview),
  company: async () => {
    const page = await get('company', { symbol: state.symbol, as_of: asOf() })
    if (!page.months.some((m) => m.month === state.month)) state.month = page.month
    return drawCompany(page, await get('revisions', { symbol: state.symbol, month: state.month, as_of: asOf() }))
  },
  changes: async () => {
    if (state.at === 0) return [heading('What changed between two collections', ''), empty('Needs an earlier collection to compare with. Each daily run adds one.')]
    state.since = Math.min(state.since, state.at - 1)
    return drawChanges(await get('compare', { start: state.runs[state.since].as_of, end: asOf() }))
  },
  mix: async () => drawMix(await get('breakdown', { dimension: state.mix, as_of: asOf() })),
  health: async () => drawHealth(),
}

// ---- Page ---------------------------------------------------------------------------------------

function drawRail(view) {
  const line = (c) => h('div', { class: 'row' },
    h('button', { type: 'button', class: 'pick', title: c.name, 'aria-current': state.view === 'company' && c.symbol === state.symbol && 'true', onclick: () => openCompany(c.symbol) }, c.symbol, change(c.year_on_year)),
    h('button', { type: 'button', class: 'star', 'aria-pressed': String(starred.has(c.symbol)), 'aria-label': `Watch ${c.symbol}`, onclick: () => {
      if (!starred.delete(c.symbol)) starred.add(c.symbol)
      store.write('starred', [...starred])
      drawRail(view)
    } }, starred.has(c.symbol) ? '★' : '☆'))
  const watched = view.sectors.flatMap((sector) => sector.companies).filter((c) => starred.has(c.symbol))
  $('rail').replaceChildren(...[watched.length > 0 && ['Watchlist', watched], ...view.sectors.map((sector) => [sector.name, sector.companies])]
    .filter(Boolean).flatMap(([name, companies]) => [h('h2', {}, name, h('small', {}, 'on year')), ...companies.map(line)]))
}

function drawFrame() {
  const run = state.runs[state.at]
  $('tabs').replaceChildren(...Object.entries(VIEWS).map(([id, label]) => h('button', { type: 'button', 'aria-current': id === state.view && 'page', onclick: () => go({ view: id }) }, label)))
  $('when').textContent = time(run.as_of)
  $('slider').max = state.runs.length - 1
  $('slider').value = state.at
  $('slider').setAttribute('aria-valuetext', time(run.as_of))
  $('slider').disabled = $('play').disabled = state.runs.length < 2
  $('play').textContent = state.playing ? '❚❚ Pause' : '▶ Replay'
  $('latest').hidden = isLatest()
  document.querySelector('.replay').classList.toggle('past', !isLatest())
  const { ok, text } = runStatus(run)
  $('quality').textContent = `${ok ? '✓' : '!'} ${text} · collection ${state.at + 1} of ${state.runs.length}`
  $('export').href = `/api/export.csv?${new URLSearchParams({ as_of: run.as_of })}`
}

async function draw() {
  const mine = ++drawing
  drawFrame()
  let content
  let overview
  try {
    overview = await get('overview', { as_of: asOf() })
    content = await LOADERS[state.view](overview)
  } catch (error) {
    content = [empty(`Could not show this: ${error.message}`)]
  }
  if (mine !== drawing) return // a newer choice was made while this one loaded
  if (overview) drawRail(overview)
  $('main').replaceChildren(...content.flat().filter(Boolean))
}

function go(next) {
  Object.assign(state, next)
  const address = new URLSearchParams({ view: state.view, symbol: state.symbol, mix: state.mix })
  if (!isLatest()) address.set('as_of', asOf())
  history.replaceState(null, '', `#${address}`)
  return draw()
}

const openCompany = (symbol, month = null) => {
  window.scrollTo(0, 0)
  return go({ view: 'company', symbol, month })
}

function stop() {
  clearTimeout(state.playing)
  state.playing = null
}

function play() {
  if (state.playing) {
    stop()
    drawFrame()
    return
  }
  const next = async () => {
    if (isLatest()) {
      stop()
      drawFrame()
      return
    }
    await go({ at: state.at + 1 }) // wait for the full picture before moving on
    if (state.playing) state.playing = setTimeout(next, REPLAY_MS)
  }
  state.playing = setTimeout(next, REPLAY_MS)
  go({ at: isLatest() ? 0 : state.at })
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme
  store.write('theme', theme)
}

async function start() {
  setTheme(store.read('theme', matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'))
  $('theme').onclick = () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark')
  $('play').onclick = play
  $('latest').onclick = () => { stop(); go({ at: state.runs.length - 1 }) }
  $('slider').oninput = (event) => { stop(); go({ at: Number(event.target.value) }) }
  try {
    state.runs = await get('runs')
  } catch (error) {
    $('main').replaceChildren(empty(`Could not read the archive: ${error.message}`))
    return
  }
  if (!state.runs.length) {
    $('main').replaceChildren(empty('Nothing has been collected yet. Run the collector first.'))
    return
  }
  const address = new URLSearchParams(location.hash.slice(1))
  const saved = state.runs.findIndex((run) => run.as_of === address.get('as_of'))
  go({
    at: saved < 0 ? state.runs.length - 1 : saved,
    view: address.get('view') in VIEWS ? address.get('view') : 'overview',
    symbol: address.get('symbol') || state.symbol,
    mix: address.get('mix') in MIXES ? address.get('mix') : state.mix,
  })
}

start()
