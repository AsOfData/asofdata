// Builds each Strategy Analytics page as text, so it can be tested without a browser.
// The numbers come from our own server, which reads them from the results dataset. Unknown is a dash, never zero.

const esc = (text) => String(text).replace(/[&<>"']/g, (mark) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[mark])
const each = (list, draw) => list.map(draw).join('')
const slug = (label) => label.toLowerCase().replace(/[^a-z0-9]+/g, '-')
const ENOUGH_TRADES = 30 // below this, demo and backtest averages say little

// ---- Numbers and times --------------------------------------------------------------------------

const known = (value) => value !== null && value !== undefined
const digits = (value, places) => Math.abs(value).toLocaleString('en-US', { minimumFractionDigits: places, maximumFractionDigits: places })
const rounded = (value) => (known(value) ? Math.round(value * 100) / 100 : null)

/** An amount with its sign, to two places. */
export const money = (value) => (known(value) ? `${rounded(value) > 0 ? '+' : rounded(value) < 0 ? '−' : ''}${digits(value, 2)}` : '–')
/** A price or size, as given. */
export const plain = (value) => (known(value) ? value.toLocaleString('en-US', { maximumFractionDigits: 4 }) : '–')
const amount = (value) => (known(value) ? money(value).replace('+', '') : '–') // a cost: no plus sign
const usdt = (text) => (text === '–' ? text : `${text} USDT`)
const percent = (value) => (known(value) ? `${Math.round(value * 100)}%` : '–')
const tone = (value) => (rounded(value) > 0 ? 'good' : rounded(value) < 0 ? 'bad' : '')
const coloured = (value, text = money(value)) => `<b class="${tone(value)}">${text}</b>`
const perTrade = (value, trades) => (known(value) && trades ? value / trades : null)

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const day = (text) => {
  const found = /^\d{4}-(\d\d)-(\d\d)/.exec(text)
  return found ? `${Number(found[2])} ${MONTHS[found[1] - 1]}` : esc(text)
}
// The files hold IST without saying so, so the text is used as it is and never turned into another time zone.
const when = (text) => (!text ? '–' : /^\d{4}-\d\d-\d\d \d\d:\d\d/.test(text) ? `${day(text)}, ${text.slice(11, 16)}` : esc(text))
const whenIst = (text) => (text ? `${when(text)} IST` : '–')
const side = (text) => (text ? esc(text[0].toUpperCase() + text.slice(1)) : '–')
const word = (text) => (text ? esc(text) : '–')

// ---- Pieces -------------------------------------------------------------------------------------

const pill = (text, look) => `<span class="pill ${look}">${text}</span>`
const grid = (columns, rows, none) => (rows.length
  ? `<div class="scroll"><table class="rows"><thead><tr>${each(columns, (c) => `<th scope="col">${c}</th>`)}</tr></thead><tbody>${each(rows, (cells) => `<tr>${each(cells, (cell) => `<td>${cell}</td>`)}</tr>`)}</tbody></table></div>`
  : `<p class="empty">${none}</p>`)
const tiles = (rows) => `<dl class="tiles">${each(rows, ([name, value, look = '']) => `<div><dt>${name}</dt> <dd class="${look}">${value}</dd></div>`)}</dl>`
const body = (content) => `<section class="body dark">${content}</section>`
const part = (title, content) => `<section class="part"><h2>${title}</h2>${content}</section>`
const NO_TRADES = 'No finished trades yet'

/** One step per trade across a box 400 wide and 100 high. `top` and `bottom` are the values at its edges. */
function line(title, look, from, values, notes) {
  const all = [...from, ...values]
  const top = Math.max(0, ...all)
  const bottom = Math.min(0, ...all)
  const x = (i) => Number(((400 * i) / Math.max(1, all.length - 1)).toFixed(2))
  const y = (value) => Number((top === bottom ? 50 : (100 * (top - value)) / (top - bottom)).toFixed(2))
  const width = 400 / all.length
  return `<div class="chart ${look}"><p>${money(top)}</p><svg viewBox="0 0 400 100" preserveAspectRatio="none" role="img" aria-label="${title}">
    <line x1="0" x2="400" y1="${y(0)}" y2="${y(0)}" vector-effect="non-scaling-stroke"/>
    <polyline vector-effect="non-scaling-stroke" points="${all.map((value, i) => `${x(i)},${y(value)}`).join(' ')}"/>
    ${each(notes, (note, i) => `<rect x="${Math.min(x(i + from.length) - width / 2, 400 - width / 2)}" y="0" width="${width}" height="100"><title>${note}</title></rect>`)}</svg><p>${money(bottom)}</p></div>`
}

// ---- Live performance ---------------------------------------------------------------------------

function openPosition({ account }) {
  if (!account) return body('<p class="empty">No account data yet</p>')
  const partly = account.status === 'ok' ? '' : '<p class="note">Some values could not be read from Bybit. They are shown as a dash.</p>'
  const asOf = `<p class="note">Whole demo account: ${known(account.equity) ? `${digits(account.equity, 2)} USD` : '–'}. It also holds other coins, so it is not the strategy’s result.</p><p class="note">As of ${whenIst(account.time)}</p>`
  if (!account.side) return body(`<p class="empty">Bybit did not give the position</p>${partly}${asOf}`)
  if (account.side === 'flat') return body(`<p class="empty">No open position</p>${partly}${asOf}`)
  return body(`<h2 class="holding">${side(account.side)} ${plain(account.qty)} PAXG</h2>${tiles([
    ['Entry', plain(account.avg_entry)], ['Price', plain(account.price)], ['Stop', plain(account.stop)],
    ['Open profit or loss', usdt(money(account.open_pnl)), tone(account.open_pnl)],
    ['If the stop is hit', usdt(money(account.at_stop)), tone(account.at_stop)],
  ])}${partly}<p class="note">“If the stop is hit” is before fees, at the stop’s own price. A fast market can fill it at a worse one.</p>${asOf}`)
}

const closedTrades = ({ trades }) => body(grid(
  ['Entry', 'Exit', 'Setup', 'Side', 'Grade', 'Quantity', 'Entry price', 'Exit price', 'Exit reason', 'Gross', 'Fees', 'Net after fees', 'Funding (estimate)'],
  trades.map((t) => [when(t.entry_time), when(t.exit_time), word(t.setup), side(t.side), word(t.grade), plain(t.qty), plain(t.entry), plain(t.exit), word(t.exit_reason), money(t.gross), amount(t.fees), coloured(t.net), money(known(t.funding) ? -t.funding : null)]),
  NO_TRADES) + (trades.length ? '<p class="note">Times are IST and money is USDT, from Bybit’s own fills. Net does not include funding: a minus was paid, a plus was received.</p>' : ''))

const REASONS = { not_filled: 'Not filled', incomplete: 'Incomplete' }
const notCounted = ({ not_counted: rows }) => body(grid(['Signal', 'Setup', 'Side', 'Status', 'Why'],
  rows.map((t) => [esc(t.trade_id), word(t.setup), side(t.side), pill(REASONS[t.status] ?? esc(t.status), 'warn'), word(t.reason)]), 'Nothing left out'))

const signals = ({ signals: rows }) => body(grid(['Time', 'Event', 'Setup', 'Side', 'Price', 'Stop', 'Reason', 'Details'],
  rows.map((s) => [when(s.time), `<b>${esc(s.event)}</b>`, word(s.setup), side(s.side), plain(s.price), plain(s.stop), word(s.reason), `<span class="wrap">${word(s.detail)}</span>`]), 'No signals yet'))

// ---- Analytics and risk -------------------------------------------------------------------------

function profit({ curve, total }) {
  if (!curve.length) return body(`<p class="empty">${NO_TRADES}</p>`)
  return part('Profit after fees, trade by trade (USDT)', line('Profit after fees, trade by trade', 'good', [0], curve.map((p) => p.net), curve.map((p) => `${when(p.time)}: ${money(p.net)} USDT`)))
    + part('Totals', tiles([
      ['Gross', usdt(money(total.gross)), tone(total.gross)], ['Fees', usdt(amount(total.fees))], ['Average trade', usdt(money(total.average)), tone(total.average)],
      ['Best trade', money(total.best), tone(total.best)], ['Worst trade', money(total.worst), tone(total.worst)], ['Profit factor', amount(total.profit_factor)],
    ]))
}

const bySetup = ({ by_setup: rows }) => body(grid(['Setup', 'Trades', 'Win rate', 'Net after fees', 'Average trade'],
  rows.map((s) => [word(s.setup), s.trades, percent(s.win_rate), coloured(s.net), coloured(s.average)]), NO_TRADES))

function againstBacktest({ total, backtest }) {
  if (!backtest) return body('<p class="empty">No backtest file yet</p>')
  const both = (label, show) => [label, show(total), show(backtest)]
  const few = total.trades < ENOUGH_TRADES ? `<p class="note">Too few demo trades to compare. Wait for at least ${ENOUGH_TRADES}.</p>` : ''
  return body(`${few}${grid(['Measure', 'Demo', `Backtest ${day(backtest.first)} to ${day(backtest.last)} ${esc(backtest.last.slice(0, 4))}`], [
    both('Net per trade', (r) => coloured(r.average)), both('Gross per trade', (r) => money(perTrade(r.gross, r.trades))),
    both('Fees per trade', (r) => amount(perTrade(r.fees, r.trades))), both('Win rate', (r) => percent(r.win_rate)),
    both('Trades', (r) => r.trades), both('Total net', (r) => coloured(r.net)),
  ])}<p class="note">USDT, after fees and before funding, on both sides. The periods differ, so compare the averages, not the totals.</p>`)
}

function drawdown({ curve, total }) {
  if (!curve.length) return body(`<p class="empty">${NO_TRADES}</p>`)
  return part('Below the best profit so far (USDT)', line('Below the best profit so far', 'bad', [0], curve.map((p) => p.drawdown), curve.map((p) => `${when(p.time)}: ${money(p.drawdown)} USDT`)))
    + part('Losses', tiles([['Largest fall', usdt(amount(total.max_drawdown))], ['Now below best by', usdt(amount(-curve.at(-1).drawdown))], ['Worst trade', money(total.worst), tone(total.worst)]]))
}

// ---- The pages and their tabs -------------------------------------------------------------------

const PAGES = {
  live: { label: 'Live Performance', tabs: { 'Open Position': openPosition, 'Closed Trades': closedTrades, 'Not Counted': notCounted, Signals: signals } },
  analytics: { label: 'Analytics', tabs: { Profit: profit, 'By Setup': bySetup, 'Against Backtest': againstBacktest } },
  risk: { label: 'Risk Management', tabs: { Drawdown: drawdown } },
}

/** What an address such as #analytics/by-setup asks for. Anything unknown opens the first page or tab. */
export function open(address) {
  const [asked, view] = address.replace(/^#/, '').split('/')
  const page = Object.hasOwn(PAGES, asked) ? asked : 'live'
  const all = Object.keys(PAGES[page].tabs).map(slug)
  return { page, view: all.includes(view) ? view : all[0] }
}

// Without a single candle, the server has not sent anything yet.
const waiting = (data) => !data.last_candle
const alert = (text) => `<p class="alert">${text}</p>`
const alerts = (data) => (data.problem ? alert(`${esc(data.problem)}. ${data.read_at ? `Showing data from ${whenIst(data.read_at)}.` : 'Nothing has been read yet.'}`) : '')
  + (data.stale && data.read_at && !waiting(data) ? alert('No new candle for more than 15 minutes. The trading program may have stopped.') : '')
  + (data.missing.length && data.read_at && !waiting(data) ? `<p class="note">Not in the dataset yet: ${data.missing.map(esc).join(', ')}</p>` : '')

const strip = ({ total, account, last_candle: last }) => `<dl class="strip">${each([
  ['Net after fees', usdt(money(total.net)), tone(total.net)], ['Finished trades', total.trades], ['Win rate', percent(total.win_rate)],
  ['Today', usdt(money(account?.today_pnl)), tone(account?.today_pnl)], ['Last candle', whenIst(last)],
], ([name, value, look = '']) => `<div><dt>${name}</dt> <dd class="${look}">${value}</dd></div>`)}</dl>`

function message(data) {
  if (!data) return 'Loading…'
  if (data.failed) return esc(data.failed)
  return 'Not connected. Start the dashboard with --gold-dataset OWNER/NAME to see the gold paper trading results.'
}

export function render(state, data) {
  const page = PAGES[state.page]
  const views = Object.keys(page.tabs)
  const view = views.find((label) => slug(label) === state.view)
  const link = (address, label, here) => `<a href="#${address}"${here ? ' aria-current="page"' : ''}>${label}</a>`
  const menu = each(Object.entries(PAGES), ([id, { label, tabs }]) => link(`${id}/${slug(Object.keys(tabs)[0])}`, label, id === state.page))
  const tabs = `<nav class="tabs" aria-label="Tabs">${each(views, (label) => link(`${state.page}/${slug(label)}`, label, label === view))}</nav>`
  return `<header class="top"><a class="brand" href="../" title="Back to the AsOfData dashboard"><span class="logo">SA</span> <span>Strategy Analytics</span></a><p><span>Gold · PAXGUSDT · Bybit</span> ${pill('Demo account', 'warn')}</p></header>
  <nav class="menu" aria-label="Pages"><h2>Dashboard</h2>${menu}</nav>
  <main>${data?.dataset ? `${strip(data)}${tabs}${alerts(data)}${waiting(data) ? body('<p class="empty">Waiting for data from the gold server</p>') : page.tabs[view](data)}` : `${tabs}${body(`<p class="empty">${message(data)}</p>`)}`}</main>`
}
