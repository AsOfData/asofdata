import { lineChart, rankedBars } from './charts.js'
import { drawDesk, twoYears } from './desk.js'
import { h } from './dom.js'
import { dayName, monthName, number, percent, runStatus, shortDay, shortMonth, signed, time, YEAR } from './logic.js'
import { change, checkBadge, choices, empty, get, heading, note, options, panel, proof, table, tile } from './pieces.js'

const VIEWS = { desk: 'Workbench', company: 'Company', changes: 'What changed', mix: 'Market mix', health: 'Data health' }
const MIXES = { fuel: 'Fuel', vehicle_category: 'Vehicle category', vehicle_class: 'Vehicle class', norms: 'Emission norms' }
const LINES = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)']
const SHORT_SECTORS = { 'Automobile and Auto Components': 'Autos' }
const SPEEDS = { 1: '1×', 2: '2×', 5: '5×' }
const REPLAY_MS = 1600
const WATCH = '★'

const $ = (id) => document.getElementById(id)
const state = {
  runs: [], at: 0, view: 'desk', sector: '', symbol: '', month: null, mix: 'fuel', since: 0, playing: null, speed: 1,
  desk: { sort: 'value', metric: 'value', mix: 'fuel', moves: 'pace' },
}
let drawing = 0

const store = {
  read: (key, fallback) => {
    try { return JSON.parse(localStorage.getItem(`asofdata-${key}`)) ?? fallback } catch { return fallback }
  },
  write: (key, value) => {
    try { localStorage.setItem(`asofdata-${key}`, JSON.stringify(value)) } catch { /* private window: not kept */ }
  },
}
const starred = new Set(store.read('starred', []))

const asOf = () => state.runs[state.at].as_of
const isLatest = () => state.at === state.runs.length - 1
const biggest = (overview) => overview.sectors.flatMap((s) => s.companies).reduce((top, c) => ((c.value ?? 0) > (top.value ?? 0) ? c : top)).symbol

// ---- Views --------------------------------------------------------------------------------------

const set = (key) => (value) => go({ desk: { ...state.desk, [key]: value } })
const actions = () => ({
  ...state.desk, starred,
  onsort: set('sort'), onmetric: set('metric'), onmix: set('mix'), onmoves: set('moves'),
  onpick: (symbol) => go({ symbol: symbol === state.symbol ? '' : symbol }), onclear: () => go({ symbol: '' }),
  onopen: () => openCompany(state.symbol),
  onstar: (symbol) => {
    if (!starred.delete(symbol)) starred.add(symbol)
    store.write('starred', [...starred])
    go({ sector: starred.size || state.sector !== WATCH ? state.sector : '' })
  },
})

async function loadDesk(overview) {
  const mix = (dimension) => get('breakdown', { dimension, as_of: asOf() }).catch((error) => ({ error: error.message }))
  const [page, fuel, vehicles, moved] = await Promise.all([
    get('company', { symbol: state.symbol || biggest(overview), as_of: asOf() }), mix('fuel'), mix('vehicle_category'),
    state.at > 0 ? get('compare', { start: state.runs[state.at - 1].as_of, end: asOf() }) : null,
  ])
  return drawDesk({
    overview, page, sector: state.sector, watch: state.sector === WATCH, symbol: state.symbol, moved,
    mixes: { fuel, vehicle_category: vehicles }, actions: actions(),
  })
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
      panel(`Proof for ${monthName(month.month)}`, proof(month), note('This fingerprints Vahan’s original file on this PC again. It does not yet carry an outside timestamp.'))),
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
  desk: loadDesk,
  company: async (overview) => {
    const symbol = state.symbol || biggest(overview)
    const page = await get('company', { symbol, as_of: asOf() })
    if (!page.months.some((m) => m.month === state.month)) state.month = page.month
    return drawCompany(page, await get('revisions', { symbol, month: state.month, as_of: asOf() }))
  },
  changes: async () => {
    if (state.at === 0) return [heading('What changed between two collections', ''), empty('Needs an earlier collection to compare with. Each daily run adds one.')]
    state.since = Math.min(state.since, state.at - 1)
    return drawChanges(await get('compare', { start: state.runs[state.since].as_of, end: asOf() }))
  },
  mix: async () => drawMix(await get('breakdown', { dimension: state.mix, as_of: asOf() })),
  health: async () => drawHealth(),
}

// ---- Frame --------------------------------------------------------------------------------------

function drawFocus(overview) {
  const sectors = Object.fromEntries(overview.sectors.map((s) => [s.name, SHORT_SECTORS[s.name] ?? s.name]))
  $('focus').hidden = state.view !== 'desk'
  $('focus').replaceChildren(...options({ '': 'All India', ...sectors, ...(starred.size && { [WATCH]: `${WATCH} Watchlist` }) }, state.sector, (sector) => go({ sector, symbol: '' })))
  $('company').hidden = !['desk', 'company'].includes(state.view)
  $('company').replaceChildren(h('option', { value: '' }, 'Pick a company…'), ...overview.sectors.map((s) => h('optgroup', { label: s.name },
    s.companies.map((c) => h('option', { value: c.symbol, selected: c.symbol === state.symbol }, `${c.symbol} · ${c.name}`)))))
}

function drawFrame() {
  const run = state.runs[state.at]
  $('tabs').replaceChildren(...Object.entries(VIEWS).map(([id, label]) => h('button', { type: 'button', 'aria-current': id === state.view && 'page', onclick: () => go({ view: id }) }, label)))
  $('when').textContent = `Known on ${time(run.as_of)}${isLatest() ? ' · latest' : ''}`
  $('from').textContent = shortDay(state.runs[0].as_of)
  $('to').textContent = shortDay(state.runs.at(-1).as_of)
  $('slider').max = state.runs.length - 1
  $('slider').value = state.at
  $('slider').setAttribute('aria-valuetext', time(run.as_of))
  $('slider').disabled = $('play').disabled = state.runs.length < 2
  $('first').disabled = $('back').disabled = state.at === 0
  $('next').disabled = isLatest()
  $('play').textContent = state.playing ? '❚❚ Pause' : '▶ Replay'
  $('speed').replaceChildren(...options(SPEEDS, state.speed, (speed) => { state.speed = Number(speed); drawFrame() }))
  document.querySelector('.replay').classList.toggle('past', !isLatest())
  const { ok, text } = runStatus(run)
  const status = { Collection: `${state.at + 1} of ${state.runs.length}`, Tables: `${ok ? '✓' : '!'} ${text.replace(' tables', '')}`, Source: 'VAHAN, public' }
  $('status').replaceChildren(...Object.entries(status).map(([name, value]) => h('div', {}, h('dt', {}, name), h('dd', { class: name === 'Tables' && (ok ? 'good' : 'warn') }, value))))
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
  if (overview) drawFocus(overview)
  $('main').className = state.view === 'desk' ? 'full' : ''
  $('main').replaceChildren(...content.flat().filter(Boolean))
}

function go(next) {
  Object.assign(state, next)
  const address = new URLSearchParams({ view: state.view, sector: state.sector, symbol: state.symbol, mix: state.mix })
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
    if (state.playing) state.playing = setTimeout(next, REPLAY_MS / state.speed)
  }
  state.playing = setTimeout(next, REPLAY_MS / state.speed)
  go({ at: isLatest() ? 0 : state.at })
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme
  store.write('theme', theme)
}

async function start() {
  setTheme(store.read('theme', 'dark'))
  $('theme').onclick = () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark')
  $('play').onclick = play
  const jump = (at) => () => { stop(); go({ at: Math.max(0, Math.min(state.runs.length - 1, at())) }) }
  $('first').onclick = jump(() => 0)
  $('back').onclick = jump(() => state.at - 1)
  $('next').onclick = jump(() => state.at + 1)
  $('company').onchange = (event) => go({ symbol: event.target.value })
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
    view: address.get('view') in VIEWS ? address.get('view') : 'desk',
    sector: address.get('sector') === WATCH && !starred.size ? '' : address.get('sector') ?? '',
    symbol: address.get('symbol') ?? '',
    mix: address.get('mix') in MIXES ? address.get('mix') : state.mix,
  })
}

start()
