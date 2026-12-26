// Builds each Strategy Analytics page as text, so it can be tested without a browser.
import * as data from './data.js'

const esc = (text) => String(text).replace(/[&<>"]/g, (mark) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[mark])
const each = (list, draw) => list.map(draw).join('')
const slug = (label) => label.toLowerCase().replace(/[^a-z0-9]+/g, '-')

// ---- Pieces -------------------------------------------------------------------------------------

const TONES = {
  Active: 'good', Ready: 'good', Filled: 'good', OK: 'good', Performance: 'good',
  Generating: 'warn', Pending: 'warn', Warning: 'warn', Paused: 'warn', Attribution: 'warn', Risk: 'bad', Summary: 'info', Closed: 'info',
}
const GRADE_TONES = { A: 'good', B: 'warn', C: 'bad' }
const pill = (text, tone = TONES[text]) => `<span class="pill ${tone}">${esc(text)}</span>`
const grade = (letter) => `<span class="grade ${GRADE_TONES[letter]}">${letter}</span>`
const bar = (share, tone, label) => `<progress class="${tone}" max="100" value="${share}" aria-label="${esc(label)}"></progress>`
const strong = (text) => `<b>${esc(text)}</b>`

const grid = (name, columns, rows, none) => `<div class="scroll"><table class="${name}"><thead><tr>${each(columns, (c) => `<th scope="col">${esc(c)}</th>`)}</tr></thead><tbody>${
  rows.length ? each(rows, (cells) => `<tr>${each(cells, (cell) => `<td>${cell}</td>`)}</tr>`) : `<tr><td class="none" colspan="${columns.length}">${none}</td></tr>`}</tbody></table></div>`

const CELLS = { Status: (text) => pill(text), Type: (text) => (text in TONES ? pill(text) : esc(text)), Grade: grade, Symbol: strong, Side: strong }
const plain = ({ columns, rows }) => () => `<section class="body dark">${grid('rows', columns, rows.map((row) => row.map((cell, i) => (CELLS[columns[i]] ?? esc)(cell))))}</section>`

const select = (name, all, values, picked) => `<select id="${name}" name="${name}"><option value="">${all}</option>${each(values, (v) => `<option value="${v}"${v === picked ? ' selected' : ''}>${v}</option>`)}</select>`
const card = (title, content) => `<section class="card"><h3>${esc(title)}</h3>${content}</section>`
const facts = (rows) => `<dl class="facts">${each(rows, ([name, value]) => `<div><dt>${esc(name)}:</dt> <dd>${value}</dd></div>`)}</dl>`

// ---- Live performance ---------------------------------------------------------------------------

const matches = (row, wanted) => Object.entries(wanted).every(([key, value]) => !value || row[key] === value)
const distinct = (rows, key) => [...new Set(rows.map((row) => row[key]))].sort()

export const positions = ({ strategy, grade, symbol }) => data.POSITIONS.filter((row) => matches(row, { strategy, grade, symbol }))

function drawPositions({ filters }) {
  const choice = (name, label, all) => `<label for="${name}">${label}:</label>${select(name, all, distinct(data.POSITIONS, name), filters[name])}`
  return `<section class="body dark"><form class="filters" data-apply="now">${choice('strategy', 'Strategy', 'All Strategies')}${choice('grade', 'Grade', 'All Grades')}${choice('symbol', 'Symbol', 'All Symbols')}</form>${
    grid('positions', ['Status', 'Strategy', 'Symbol', 'Side', 'Entry Price', 'Current Price', 'Position Size', 'Unrealized P&L', '% P&L', 'Grade', 'Entry Time', 'Progress'],
      positions(filters).map((p) => [pill('Active'), p.strategy, strong(p.symbol), strong(p.side), p.entry, p.current, p.size, p.pnl, p.change, grade(p.grade), p.time, bar(p.progress, 'info', `${p.symbol} progress`)]),
      'No positions match these filters.')}</section>`
}

// ---- Analytics and risk -------------------------------------------------------------------------

function chart({ usual, height, tone, title, label, figures, lines }, range = usual) {
  const points = lines[range]
  return `<section class="part"><div class="chart-head"><h2>${title}</h2>${each(Object.keys(lines), (r) => `<button id="range-${r}" type="button" data-range="${r}" aria-pressed="${r === range}">${r}</button>`)}</div>
    <div class="chart-frame"><div class="chart ${tone}"><dl class="figures">${each(figures, ([value, name]) => `<div><dd>${value}</dd> <dt>${esc(name)}</dt></div>`)}</dl><p>${label}</p>
    <svg viewBox="0 0 400 ${height}" preserveAspectRatio="none" role="img" aria-label="${title}, ${range}"><defs><linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0"/><stop offset="1"/></linearGradient></defs>
    <polygon fill="url(#fade)" points="${points} 400,${height} 0,${height}"/><polyline vector-effect="non-scaling-stroke" points="${points}"/></svg></div></div></section>`
}

const columns = (main, side) => `<div class="columns"><div>${main}</div><aside>${side}</aside></div>`
const numbers = (name, rows) => `<div class="${name}">${each(rows, ([value, label]) => `<div><strong>${value}</strong> <span>${label}</span></div>`)}</div>`

const drawEquity = ({ range }) => columns(
  `${chart(data.EQUITY, range)}<section class="part"><h2>Performance Analysis</h2>${numbers('tiles', data.PERFORMANCE)}</section>`,
  card('Risk Analysis', facts(data.RISK_ANALYSIS))
  + card('Performance Attribution', `<ul class="grades">${each(data.GRADES, ([letter, value]) => `<li>${pill(`Grade ${letter}`, GRADE_TONES[letter])} <b>${value}</b></li>`)}</ul>${bar(75, 'good', 'Share of profit from grade A')}`)
  + card('Time Analysis', numbers('times', data.TIME_ANALYSIS))
  + card('Strategy Breakdown', facts(data.STRATEGY_SPLIT)))

const correlationTone = (value) => (value === 1 ? 'bad' : value > 0.7 ? 'warn' : 'good')
const correlation = () => `<table class="matrix"><tbody>${each(data.CORRELATION, (row, at) => `<tr>${each(row, (cell, i) => (at && i ? `<td class="${correlationTone(cell)}">${cell.toFixed(2)}</td>` : `<th scope="${at ? 'row' : 'col'}">${cell}</th>`))}</tr>`)}</tbody></table>`
const limits = () => `<section class="part"><h2>Risk Monitoring &amp; Controls</h2><div class="limits">${each(data.LIMITS, ([name, value, limit, share, tone]) => `<div class="limit ${tone}"><h3>${name}</h3><strong>${value}</strong> <span>Limit: ${limit}</span>${bar(share, tone, name)}</div>`)}</div></section>`
const riskSide = () => card('Risk Alerts', each(data.ALERTS, ([title, text]) => `<div class="alert"><h4>${title}</h4> <p>${text}</p></div>`)) + card('Risk Metrics', facts(data.RISK_METRICS)) + card('Asset Correlation', correlation())

// ---- Reports ------------------------------------------------------------------------------------

export const reports = ({ type, strategy, status, from, to }) => data.REPORTS.filter((row) => matches(row, { type, strategy, status }) && (!from || row.date >= from) && (!to || row.date <= to))

const action = (name) => `<button type="button" data-action="${name}">${name}</button>`

// A tab for one type, or one status, has already made that choice.
const drawReports = (fixed = {}) => ({ filters }) => {
  const field = (label, name, control) => `<div class="field"><label for="${name}">${label}</label>${control}</div>`
  const choice = (label, name, all) => (name in fixed ? '' : field(label, name, select(name, all, distinct(data.REPORTS, name).filter((v) => v !== all), filters[name])))
  const day = (label, name, usual) => field(label, name, `<input id="${name}" name="${name}" type="date" value="${esc(filters[name] ?? usual)}">`)
  return `<form class="report-filters">${choice('Report Type', 'type', 'All Types')}${choice('Strategy', 'strategy', 'All Strategies')}${day('Date From', 'from', '2024-01-01')}${day('Date To', 'to', '2024-12-31')}${choice('Status', 'status', 'All Status')}<button id="apply" class="apply" type="submit">Apply Filters</button></form><section class="body">${
    grid('reports', ['Report Name', 'Type', 'Strategy', 'Period', 'Generated', 'Status', 'Size', 'Actions'],
      reports({ ...filters, ...fixed }).map((r) => [strong(r.name), pill(r.type), r.strategy, r.period, r.generated, pill(r.status), r.size, `<div class="actions">${r.status === 'Ready' ? ['View', 'Download', 'Share'].map(action).join(' ') : action('Cancel')}</div>`]),
      'No reports match these filters.')}</section>`
}

// ---- The four pages, their tabs and their menus ---------------------------------------------------

const tables = (list) => Object.fromEntries(Object.entries(list).map(([label, table]) => [label, plain(table)]))
const TRADING = { Trading: ['Strategies', 'Signals', 'Conditional', 'Accounts'], Settings: ['Preferences', 'Users'] }

const PAGES = {
  live: { label: 'Live Performance', role: 'Algo Analytics', menu: TRADING, tabs: { 'Active Positions': drawPositions, ...tables(data.LIVE_TABLES) }, more: tables(data.TRADING_TABLES) },
  analytics: { label: 'Analytics', role: 'Algo Analytics', menu: TRADING, tabs: { 'Equity Curve': drawEquity, ...tables(data.ANALYTICS_TABLES) }, more: tables(data.TRADING_TABLES) },
  risk: {
    label: 'Risk Management', role: 'Risk Management',
    menu: { 'Risk Controls': ['Position Limits', 'Loss Limits', 'Exposure Limits', 'Correlation Limits'], Settings: ['Risk Parameters', 'Alerts'] },
    tabs: {
      'Drawdown Analysis': ({ range }) => columns(chart(data.DRAWDOWN, range) + limits(), riskSide()),
      'Risk Controls': () => columns(limits() + plain(data.RISK_TABLES['Exposure Limits'])(), riskSide()),
      'VaR Analysis': plain(data.RISK_TABLES['VaR Analysis']), 'Stress Testing': plain(data.RISK_TABLES['Stress Testing']),
      'Correlation Matrix': () => `<section class="body dark">${correlation()}</section>`,
    },
    more: tables(data.RISK_TABLES),
  },
  reports: {
    label: 'Reports', role: 'Report Center',
    menu: { 'Report Types': ['Performance Reports', 'Risk Reports', 'Attribution Analysis', 'Custom Reports'], Settings: ['Templates', 'Scheduling', 'Distribution'] },
    tabs: {
      'All Reports': drawReports(), Performance: drawReports({ type: 'Performance' }), 'Risk Analysis': drawReports({ type: 'Risk' }),
      Attribution: drawReports({ type: 'Attribution' }), Scheduled: drawReports({ status: 'Generating' }),
    },
    more: {
      'Performance Reports': drawReports({ type: 'Performance' }), 'Risk Reports': drawReports({ type: 'Risk' }),
      'Attribution Analysis': drawReports({ type: 'Attribution' }), 'Custom Reports': drawReports({ type: 'Summary' }), ...tables(data.REPORT_TABLES),
    },
  },
}

const views = ({ tabs, menu }) => [...Object.keys(tabs), ...Object.values(menu).flat()]

/** What an address such as #risk/stress-testing asks for. Anything unknown opens the first page or tab. */
export function open(address) {
  const [asked, view] = address.replace(/^#/, '').split('/')
  const page = Object.hasOwn(PAGES, asked) ? asked : 'live'
  const all = views(PAGES[page]).map(slug)
  return { page, view: all.includes(view) ? view : all[0], filters: {} }
}

export function render(state) {
  const page = PAGES[state.page]
  const view = views(page).find((label) => slug(label) === state.view)
  const inTabs = Object.hasOwn(page.tabs, view)
  const link = (address, label, here) => `<a href="#${address}"${here ? ' aria-current="page"' : ''}>${label}</a>`
  const group = (title, links) => `<h2>${title}</h2>${links}`
  const firstOf = (id) => `${id}/${slug(Object.keys(PAGES[id].tabs)[0])}`
  const draw = inTabs ? page.tabs[view] : page.more[view]
  return `<header class="top"><a class="brand" href="../" title="Back to the AsOfData dashboard"><span class="logo">SA</span> <span>Strategy Analytics</span></a><p><span class="live" title="Sample data only. Nothing here is live.">Live Trading</span> <span class="who">Jane | ${page.role}</span></p></header>
  <nav class="menu" aria-label="Pages">${group('Dashboard', each(Object.entries(PAGES), ([id, { label }]) => link(firstOf(id), label, inTabs && id === state.page)))}${
    each(Object.entries(page.menu), ([title, labels]) => group(title, each(labels, (label) => link(`${state.page}/${slug(label)}`, label, label === view))))}</nav>
  <main><dl class="strip">${each(data.STRIPS[state.page], ([name, value, tone = '']) => `<div><dt>${esc(name)}</dt> <dd class="${tone}">${value}</dd></div>`)}</dl>
  <nav class="tabs" aria-label="Tabs">${each(Object.keys(page.tabs), (label) => `${link(`${state.page}/${slug(label)}`, label, label === view)} `)}</nav>${draw(state)}</main>`
}
