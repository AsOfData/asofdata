import { lineChart, rankedBars } from './charts.js'
import { drawDesk, grouped, twoYears } from './desk.js'
import { h } from './dom.js'
import { feed, follow } from './feed.js'
import { fromAddress, toAddress } from './figures.js'
import { dayName, feedName, feedOrder, monthName, number, percent, PERIODS, runAt, runStatus, searchFeeds, shownFeeds, shortDay, shortMonth, signed, time, YEAR } from './logic.js'
import { change, checkBadge, choices, empty, get, heading, note, options, panel, proof, table, tile } from './pieces.js'
import { companyTools, drawCompanyPage, loadCompany } from './company.js'
import { drawAllChanges, drawSaid, drawTables, loadTables, NOTHING_PICKED, tableTools } from './tables.js'

// Every feed has the same views. `mix` and `said` are there only for feeds that have what they show.
const VIEWS = { feeds: 'Feeds', desk: 'Workbench', company: 'Company', changes: 'What changed', mix: 'Market mix', said: 'Promises and statements', health: 'Data health' }
const LINES = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)']
const SHORT_SECTORS = { 'Automobile and Auto Components': 'Autos' }
const SPEEDS = { 1: '1×', 2: '2×', 5: '5×' }
const REPLAY_MS = 1600
const WATCH = '★'
const MOST_SAVED = 20

const $ = (id) => document.getElementById(id)
const state = {
  feeds: [], words: '', category: '', runs: [], at: 0, view: 'desk', sector: '', symbol: '', month: null, mix: '', since: 0, playing: null, speed: 1,
  month_picked: '', versus: null, picks: { ...NOTHING_PICKED },
  desk: { sort: 'value', metric: 'value', mix: 'fuel', moves: 'pace', shift: 'share_gained', period: '1', wide: '', help: false, look: 'year', seen: 'new', order: 'value' },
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
const starredItems = new Set(store.read('starred-items', [])) // those of a feed of many tables
let saved = store.read('views', []) // [{ name, address }], newest first

const asOf = () => state.runs[state.at].as_of
const isLatest = () => state.at === state.runs.length - 1
const biggest = (overview) => overview.sectors.flatMap((s) => s.companies).reduce((top, c) => ((c.value ?? 0) > (top.value ?? 0) ? c : top)).symbol

// ---- Views --------------------------------------------------------------------------------------

function set(key) {
  return (value) => {
    const desk = { ...state.desk, [key]: value }
    store.write('desk', desk)
    return go({ desk })
  }
}
// The month on show: the one picked, if it was over by the moment being replayed.
const pickedMonth = (overview) => (overview.months.some((m) => m.complete && m.month === state.month_picked) ? state.month_picked : overview.month)
const actions = () => ({
  ...state.desk, starred,
  onsort: set('sort'), onmetric: set('metric'), onmix: set('mix'), onmoves: set('moves'), onshift: set('shift'), onperiod: set('period'), onwide: set('wide'),
  versus: state.versus, onmonth: (month) => go({ month_picked: month }), oncell: (symbol, month) => go({ symbol, month_picked: month }),
  onpick: (symbol) => go({ symbol: symbol === state.symbol ? '' : symbol }), onclear: () => go({ symbol: '' }),
  onopen: () => openCompany(state.symbol),
  onstar: (symbol) => {
    if (!starred.delete(symbol)) starred.add(symbol)
    store.write('starred', [...starred])
    go({ sector: starred.size || state.sector !== WATCH ? state.sector : '' })
  },
})

async function loadDesk(overview) {
  const load = (dimension) => get('breakdown', { dimension, as_of: asOf() }).catch((error) => ({ error: error.message }))
  const names = grouped().map(([id]) => id)
  const [page, moved, ...mixes] = await Promise.all([
    get('company', { symbol: state.symbol || biggest(overview), as_of: asOf() }),
    state.at > 0 ? get('compare', { start: state.runs[state.at - 1].as_of, end: asOf() }) : null, ...names.map(load),
  ])
  return drawDesk({
    overview, page, sector: state.sector, watch: state.sector === WATCH, symbol: state.symbol, moved, month: pickedMonth(overview),
    mixes: Object.fromEntries(names.map((name, i) => [name, mixes[i]])), actions: actions(),
  })
}

// ---- The list of feeds ---

const held = ({ status }) => (status?.first_month ? `${monthName(status.first_month)} to ${monthName(status.last_month)}` : '–')
const health = ({ status, problem }) => {
  if (problem) return h('span', { class: 'badge warn', title: problem }, '! cannot be read')
  if (!status) return h('span', { class: 'sub' }, 'not collected yet')
  return status.complete ? h('span', { class: 'good' }, '✓ complete') : h('span', { class: 'badge warn' }, '! last run incomplete')
}

function feedRows() {
  const shown = searchFeeds(feedOrder(state.feeds), state.words).filter((f) => !state.category || f.category === state.category)
  if (!shown.length) return empty('No feed matches. Try a company, a source or a shorter word.')
  return table([['No.', 'num'], ['Feed', ''], ['Category', ''], ['Source', ''], ['Updates', ''], ['Companies', 'num'], ['History', ''], ['Last collected', ''], ['Status', '']],
    shown.map((f) => h('tr', { class: `${f.status ? 'link' : ''} ${f.id === feed.id ? 'picked' : ''}`, onclick: f.status && (() => openFeed(f.id)) },
      h('td', { class: 'num' }, String(f.number)),
      h('td', { class: `wrap ${f.part_of ? 'part-of' : ''}` }, h('button', { type: 'button', class: 'linkish', disabled: !f.status }, f.name), h('div', { class: 'sub' }, f.about)),
      h('td', {}, f.category), h('td', {}, f.source_short), h('td', {}, f.cadence), h('td', { class: 'num' }, number(f.status?.companies.length)),
      h('td', {}, held(f)), h('td', {}, f.status ? time(f.status.latest) : '–'), h('td', {}, health(f)))))
}

function drawFeeds() {
  const ready = state.feeds.filter((f) => f.status)
  const list = h('div', {}, feedRows())
  const redraw = (next) => { Object.assign(state, next); list.replaceChildren(feedRows()) }
  const categories = [...new Set(state.feeds.map((f) => f.category))].sort()
  const search = h('input', { type: 'search', id: 'search', placeholder: 'Number, feed, category, source or company', 'aria-label': 'Search feeds', value: state.words, oninput: (event) => redraw({ words: event.target.value }) })
  const covered = new Set(ready.flatMap((f) => f.status.companies.map((c) => c.symbol)))
  return [
    heading('Feeds', 'Pick one to open it. Every feed uses the same workbench. One set in under another is shown inside it.'),
    h('div', { class: 'tiles' }, tile('Feeds', number(state.feeds.length)), tile('Feeds with data', number(ready.length)), tile('Categories', number(new Set(ready.map((f) => f.category)).size)), tile('Listed companies covered', number(covered.size))),
    h('div', { class: 'finder' }, search, h('select', { 'aria-label': 'Category', onchange: (event) => redraw({ category: event.target.value }) },
      h('option', { value: '' }, 'All categories'), categories.map((name) => h('option', { value: name, selected: name === state.category }, name)))),
    h('section', { class: 'panel' }, list),
  ]
}

// Other feeds that cover the same company, one click away.
function alsoIn(symbol) {
  const others = state.feeds.filter((f) => f.id !== feed.id && f.status?.companies.some((c) => c.symbol === symbol))
  return others.length > 0 && h('div', { class: 'also' }, h('span', { class: 'sub' }, 'Also in'), others.map((f) => h('button', { type: 'button', onclick: () => openFeed(f.id, symbol) }, f.name)))
}

function drawCompany(page, revisions) {
  const month = page.months.find((m) => m.month === state.month)
  const values = revisions.map((r) => r.value)
  const picker = h('select', { 'aria-label': 'Month', onchange: (event) => go({ month: event.target.value }) },
    [...page.months].reverse().map((m) => h('option', { value: m.month, selected: m.month === state.month }, monthName(m.month))))
  const moved = values.at(-1) - values[0]
  return [
    heading(page.name, [page.symbol, page.isin, page.sector].join(' · '), page.needs_check && checkBadge()), alsoIn(page.symbol),
    h('div', { class: 'tiles' },
      tile(`${feed.measure}, ${monthName(page.month)}`, number(page.value)),
      tile('On the month before', change(page.month_on_month)), tile('On last year', change(page.year_on_year)),
      tile(`Share of ${feed.market}`, percent(page.share, 2)),
      page.open_month && tile(`${monthName(page.open_month)} so far`, number(page.month_to_date), h('small', {}, 'still rising'))),
    h('div', { class: 'split' },
      panel(`${feed.measure} by month`, lineChart({ labels: YEAR, series: twoYears(page.months, (m) => m.value), exact: number, label: `${page.name}, by month` }),
        page.open_month && note('The hollow dot is the month still running.')),
      panel(`Share of ${feed.market}`, lineChart({ labels: YEAR, series: twoYears(page.months, (m) => m.share), format: (v) => percent(v), exact: (v) => percent(v, 2), label: `${page.name}, share by month` }))),
    h('div', { class: 'title' }, h('h1', {}, 'Look behind one month'), picker),
    h('div', { class: 'split' },
      panel(`How ${monthName(state.month)} changed as we collected it`,
        revisions.length < 2 ? empty('Needs at least two collections. Each daily run adds a point.')
          : [lineChart({ labels: revisions.map((r) => shortDay(r.known_at)), series: [{ name: 'Count we held', color: 'var(--series-1)', values }], exact: number, format: (v) => number(values.every(Number.isInteger) ? Math.round(v) : v), fromZero: false, step: true, label: 'Value by collection time' }),
            note(`${moved === 0 ? 'No change' : `${moved > 0 ? '+' : ''}${number(moved)} (${signed(moved / values[0], 2)})`} between the first and last collection. The scale does not start at zero.`)]),
      panel(`Proof for ${monthName(month.month)}`, proof(month), note('This fingerprints the saved copy of the source’s original file again. It does not yet carry an outside timestamp.'))),
    panel(`Names counted for ${page.symbol} in ${monthName(state.month)}`, table([[feed.source_name, ''], [feed.measure, 'num'], ['Link', ''], ['Checked', ''], ['Note', '']],
      month.makers.map((m) => h('tr', {}, h('td', {}, m.maker), h('td', { class: 'num' }, number(m.value)), h('td', {}, m.relation.replace('_', ' ')),
        h('td', {}, m.verified === 'yes' ? 'yes' : h('span', { class: 'badge warn' }, `! ${m.verified}`)), h('td', { class: 'wrap' }, m.note))))),
    panel('Every month', table([['Month', ''], [feed.measure, 'num'], [`Share of ${feed.market_short}`, 'num'], ['Month over?', ''], ['Known at', '']],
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
  const labels = Object.fromEntries(Object.entries(feed.breakdowns).map(([id, { label }]) => [id, label]))
  const top = result.rows.slice(0, 4)
  const months = top[0].series.map((point) => point.month)
  return [
    heading(`Market mix, ${feed.market}`, `${monthName(result.month)} · collected ${time(result.known_at)}`, choices(labels, state.mix, (mix) => go({ mix }))),
    h('div', { class: 'split' },
      panel(`Share of ${feed.measure.toLowerCase()} by ${labels[state.mix].toLowerCase()}`, rankedBars(result.rows.slice(0, 10).map((r) => ({ name: r.name, value: r.value, text: percent(r.share), title: `${r.name}: ${number(r.value)}` })))),
      panel('Share over time, four largest', lineChart({ labels: months.map((m) => `${shortMonth(m)} ${m.slice(2, 4)}`), series: top.map((r, i) => ({ name: r.name, color: LINES[i], values: r.series.map((p) => p.share) })), format: (v) => percent(v, 0), exact: (v) => percent(v), label: 'Share by month' }))),
    panel('All of them', table([[feed.source_name, ''], [feed.measure, 'num'], ['Share', 'num'], ['On year', 'num']],
      result.rows.map((r) => h('tr', {}, h('td', {}, r.name), h('td', { class: 'num' }, number(r.value)), h('td', { class: 'num' }, percent(r.share, 2)), h('td', { class: 'num' }, change(r.year_on_year)))))),
    feed.names_note && note(feed.names_note),
  ]
}

function drawHealth() {
  const failed = state.runs.filter((run) => !runStatus(run).ok)
  return [
    heading(`Data health, ${feedName(feed)}`, 'Every time the collector ran'),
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

const MONTHS = {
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
}

const pick = (next) => go({ picks: { ...state.picks, ...next } })
const TABLES = {
  desk: async (view) => drawTables(view, {
    ...state.desk, picks: state.picks, starred: starredItems, onpick: pick, onwide: set('wide'), onlook: set('look'), onshift: set('shift'), onseen: set('seen'), onorder: set('order'),
    onopen: !feed.beside_title && ((company) => { window.scrollTo(0, 0); return go({ view: 'company', picks: { ...state.picks, company, filed: '', filed_period: '' } }) }),
    onstar: (id) => {
      if (!starredItems.delete(id)) starredItems.add(id)
      store.write('starred-items', [...starredItems])
      return pick({ show: starredItems.size ? state.picks.show : '' })
    },
  }),
  company: async (view) => drawCompanyPage(view, { onpick: pick, alsoIn }),
  changes: drawAllChanges,
  said: drawSaid,
}

// The kinds of feed the Workbench can show. A feed names its own as `workbench`. The frame, the menu, Replay, saved
// views and export are the same for all; a new kind needs only what it loads, its tools and its views.
const KINDS = {
  months: { load: () => get('overview', { as_of: asOf() }), tools: monthTools, views: MONTHS },
  tables: {
    load: () => {
      const asked = isLatest() ? {} : { as_of: asOf() }
      return state.view === 'company' ? loadCompany(state.picks, state.symbol, asked, asOf()) : loadTables(state.picks, state.view, asked, asOf(), state.runs[state.at - 1]?.as_of)
    },
    tools: (view) => (state.view === 'company' ? companyTools(view, pick) : tableTools(view, state.picks, { onpick: pick, stepper, starred: starredItems })), views: TABLES,
  },
}
const SAME_FOR_ALL = { feeds: async () => drawFeeds(), health: async () => drawHealth() }
const kindOf = () => KINDS[feed.workbench ?? 'months']
const hasView = (id) => id in SAME_FOR_ALL || (id in kindOf().views && (id !== 'mix' || Object.keys(feed.breakdowns).length > 0) && (id !== 'said' || feed.said))

// ---- Frame --------------------------------------------------------------------------------------

const field = (label, ...content) => h('div', { class: 'field' }, h('small', {}, label), ...content)
const companyOptions = (overview, picked) => overview.sectors.map((s) => h('optgroup', { label: s.name },
  s.companies.map((c) => h('option', { value: c.symbol, selected: c.symbol === picked }, `${c.symbol} · ${c.name}`))))

// One period at a time, or any from the list.
function stepper(periods, picked, name, onpick) {
  const at = periods.indexOf(picked)
  const step = (by, label, sign) => h('button', { type: 'button', 'aria-label': label, disabled: !periods[at + by], onclick: () => onpick(periods[at + by]) }, sign)
  return [step(-1, 'Earlier', '‹'), h('select', { id: 'month', 'aria-label': 'Period', onchange: (event) => onpick(event.target.value) },
    [...periods].reverse().map((p) => h('option', { value: p, selected: p === picked }, name(p)))), step(1, 'Later', '›')]
}
const monthStepper = (overview) => stepper(overview.months.filter((m) => m.complete).map((m) => m.month), pickedMonth(overview), monthName, (month) => go({ month_picked: month }))

const showing = () => saved.find((view) => view.address === location.hash)

// Like the browser's bookmarks, but for a view: the feed, company, period, comparison and replay time.
function savedViews() {
  const keep = (views) => { saved = views.slice(0, MOST_SAVED); store.write('views', saved); draw() }
  const picks = () => [feed.tables[state.picks.dataset], state.picks.item, state.picks.period]
  const name = () => (feed.tables ? [feed.name, ...picks(), !isLatest() && `known ${shortDay(asOf())}`] : [feed.name, state.symbol || SHORT_SECTORS[state.sector] || state.sector || feed.market, state.versus !== null && `against ${state.versus || feed.market}`,
    PERIODS[state.desk.period], state.month_picked && monthName(state.month_picked), !isLatest() && `known ${shortDay(asOf())}`]).filter(Boolean).join(' · ')
  const now = showing()
  return h('div', { class: 'field saved' },
    saved.length > 0 && h('select', { id: 'views', 'aria-label': 'Saved views', onchange: (event) => { location.hash = event.target.value } },
      h('option', { value: '', disabled: true, selected: !now }, 'Saved views'), saved.map((view) => h('option', { value: view.address, selected: view === now }, view.name))),
    now ? h('button', { type: 'button', onclick: () => keep(saved.filter((view) => view !== now)) }, 'Remove saved view')
      : h('button', { type: 'button', onclick: () => keep([{ name: name(), address: location.hash }, ...saved]) }, 'Save view'))
}

function monthTools(overview) {
  const sectors = Object.fromEntries(overview.sectors.map((s) => [s.name, SHORT_SECTORS[s.name] ?? s.name]))
  const company = h('select', { id: 'company', 'aria-label': 'Company', onchange: (event) => go({ symbol: event.target.value }) }, h('option', { value: '' }, 'Any company'), companyOptions(overview, state.symbol))
  const none = 'none'
  const versus = h('select', { id: 'versus', 'aria-label': 'Compare with', onchange: (event) => go({ versus: event.target.value === none ? null : event.target.value }) },
    h('option', { value: none }, 'Nothing'), h('option', { value: '', selected: state.versus === '' }, feed.market),
    h('optgroup', { label: 'Sectors' }, Object.entries(sectors).map(([name, short]) => h('option', { value: name, selected: name === state.versus }, short))), companyOptions(overview, state.versus))
  const desk = state.view === 'desk'
  if (!desk && state.view !== 'company') return []
  return [
    desk && field('Sector', h('div', { class: 'segment', role: 'group' }, options({ '': feed.market, ...sectors, ...(starred.size && { [WATCH]: `${WATCH} Watchlist` }) }, state.sector, (sector) => go({ sector, symbol: '' })))),
    field('Company', company),
    desk && field('Month', ...monthStepper(overview)),
    desk && field('Look over', choices(PERIODS, state.desk.period, set('period'))),
    desk && field('Compare with', versus),
  ]
}

const pageTabs = [...$('tabs').children] // pages of their own, so they open even when the archive cannot be read

function drawFrame() {
  $('feed').textContent = `${shownFeeds(state.feeds, feed, state.view)} ▾`
  $('source').textContent = `Source: ${feed.source}. ${feed.caution} ${feed.breakdowns ? 'Sectors are NSE’s, checked on 23 Dec 2026. ' : ''}Research data, not investment advice.`
  $('credit').hidden = !feed.credit
  $('credit').textContent = feed.credit ?? ''
  document.title = `AsOfData · ${feed.name}`
  const run = state.runs[state.at]
  $('help').hidden = state.view !== 'desk'
  $('help').setAttribute('aria-pressed', String(state.desk.help))
  $('tabs').replaceChildren(...Object.entries(VIEWS).filter(([id]) => hasView(id)).map(([id, label]) => h('button', { type: 'button', 'aria-current': id === state.view && 'page', onclick: () => go({ view: id }) }, label)), ...pageTabs)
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
  const status = { Collection: `${state.at + 1} of ${state.runs.length}`, Tables: `${ok ? '✓' : '!'} ${text.replace(' tables', '')}`, Source: feed.source_short }
  $('status').replaceChildren(...Object.entries(status).map(([name, value]) => h('div', {}, h('dt', {}, name), h('dd', { class: name === 'Tables' && (ok ? 'good' : 'warn') }, value))))
  $('export').href = `/api/export.csv?${new URLSearchParams({ feed: feed.id, as_of: run.as_of })}`
}

async function draw() {
  const mine = ++drawing
  drawFrame()
  let content
  let tools = []
  try {
    if (state.view in SAME_FOR_ALL) content = await SAME_FOR_ALL[state.view]()
    else {
      const { load, tools: toolsFor, views } = kindOf()
      const view = await load()
      tools = [...toolsFor(view), state.view === 'desk' && savedViews()].filter(Boolean)
      content = await views[state.view](view)
    }
  } catch (error) {
    content = [empty(`Could not show this: ${error.message}`)]
  }
  if (mine !== drawing) return // a newer choice was made while this one loaded
  $('tools').hidden = !tools.length
  $('tools').replaceChildren(...tools)
  $('main').className = state.view === 'desk' ? 'full' : ''
  $('main').replaceChildren(...content.flat().filter(Boolean))
}

function go(next) {
  Object.assign(state, next)
  const address = new URLSearchParams({ feed: feed.id, view: state.view, sector: state.sector, symbol: state.symbol, mix: state.mix, period: state.desk.period })
  if (state.month_picked) address.set('month', state.month_picked)
  if (state.versus !== null) address.set('versus', state.versus)
  if (!isLatest()) address.set('as_of', asOf())
  if (feed.tables) for (const [key, value] of Object.entries(toAddress(state.picks))) address.set(key, value)
  history.replaceState(null, '', `#${address}`)
  return draw()
}

// Shows another feed as it was known at the moment on screen.
async function openFeed(id, symbol = '', view = symbol ? 'company' : 'desk') {
  stop()
  const { part_of: part } = state.feeds.find((f) => f.id === id)
  if (part) return openFeed(part.feed, symbol, part.view)
  const as_of = isLatest() ? null : asOf()
  if (id !== feed.id) await loadFeed(id)
  return go({ view, picks: { ...NOTHING_PICKED }, at: runAt(state.runs, as_of), sector: '', symbol, versus: null, month: null, since: 0, mix: Object.keys(feed.breakdowns ?? {})[0] ?? '' })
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

// Keys work on the workbench, but never while a control that uses keys itself is in focus.
function shortcut(event) {
  if (state.view !== 'desk' || event.ctrlKey || event.metaKey || event.altKey || event.target.closest('input, select, textarea')) return
  const click = (label) => document.querySelector(`#tools [aria-label="${label}"]`)?.click()
  const keys = {
    ArrowLeft: () => click('Earlier'), ArrowRight: () => click('Later'), 1: () => set('period')('1'), 3: () => set('period')('3'), f: () => set('period')('fy'),
    '/': () => ($('company') ?? $('item'))?.focus(), h: () => $('help').click(), r: play, Escape: () => go({ symbol: '', versus: null, picks: { ...state.picks, item: '', period: '', versus: '' } }),
  }
  if (!Object.hasOwn(keys, event.key)) return
  event.preventDefault()
  keys[event.key]()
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
  $('help').onclick = () => set('help')(!state.desk.help)
  document.addEventListener('keydown', shortcut)
  $('slider').oninput = (event) => { stop(); go({ at: Number(event.target.value) }) }
  $('feed').onclick = () => go({ view: 'feeds' })
  Object.assign(state.desk, store.read('desk', {}))
  try {
    state.feeds = await get('feeds')
    if (!state.feeds.some(opens)) {
      $('main').replaceChildren(empty(state.feeds.find((f) => f.problem)?.problem ?? 'Nothing has been collected yet. Run the collector first.'))
      return
    }
    await showAddress()
    window.addEventListener('hashchange', showAddress) // a saved view, or a link pasted into this tab
  } catch (error) {
    $('main').replaceChildren(empty(`Could not read the archive: ${error.message}`))
  }
}

// A feed with data and a Workbench of its own.
const opens = (f) => f.status && !f.part_of

async function loadFeed(id) {
  drawing += 1 // anything still loading belongs to the feed we are leaving
  follow(state.feeds.find((f) => f.id === id))
  state.runs = await get('runs')
}

// Shows what the page's address asks for. Anything it leaves out, or gets wrong, falls back to the default.
async function showAddress() {
  stop()
  const address = new URLSearchParams(location.hash.slice(1))
  const ready = state.feeds.filter(opens)
  await loadFeed((ready.find((f) => f.id === address.get('feed')) ?? ready[0]).id)
  state.desk.period = [address.get('period'), state.desk.period].find((period) => period in PERIODS) ?? '1'
  return go({
    at: runAt(state.runs, address.get('as_of')),
    view: hasView(address.get('view')) ? address.get('view') : 'desk',
    picks: fromAddress(address, NOTHING_PICKED),
    sector: address.get('sector') === WATCH && !starred.size ? '' : address.get('sector') ?? '',
    symbol: address.get('symbol') ?? '',
    month_picked: address.get('month') ?? '',
    versus: address.get('versus'),
    mix: address.get('mix') in (feed.breakdowns ?? {}) ? address.get('mix') : Object.keys(feed.breakdowns ?? {})[0] ?? '',
  })
}

start()
