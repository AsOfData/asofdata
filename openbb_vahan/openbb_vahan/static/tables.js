import { growthBars, growthStrip, heatmap, lineChart, marketMap, rankedBars, sparkline } from './charts.js'
import { boxes, cell, twoYears } from './desk.js'
import { h } from './dom.js'
import { feed } from './feed.js'
import {
  alike, columnsOf, comparedOf, everyoneOf, exact, growthIn, headlineName, headlinePick, isOver, itemName, itemsOf, kindsOf, lineOf, monthsOf, periodName, pickedOf, plainName,
  promiseStatus, shortPeriod, standingOf, standoutsOf, tableOf, totalOf, wantedOf,
} from './figures.js'
import { dayName, growthByMonth, percent, points, shortDay, signed, YEAR } from './logic.js'
import { change, choices, empty, get, heading, note, panel, table } from './pieces.js'

// The Workbench for a feed of many tables, in the same layout as the one for vehicle registrations. Each table has its own
// unit, and nothing is added across them. Every word about the data itself comes from the feed, so any such feed can be shown here.
const MOST_ROWS = 15 // in a map or a grid
const MOST_NOTES = 9
const MOST_PARTS = 4 // lines in the chart of what makes up the total
const MOST_STRIP = 24 // growth bars that fit under the main chart
export const WATCHED = '★'
export const NOTHING_PICKED = {
  dataset: '', unit: '', kind: '', item: '', period: '', versus: '', show: '', company: '', measure: '', filed: '', filed_kind: '', filed_period: '',
}

const HELP = {
  main: 'The item you picked, as the source printed it. For months, the bright line is the picked year and the grey line the year before; “All we hold” shows every period. A gap is a missing period. Click the chart to pick one. Bars show growth on the same period last year.',
  snap: 'The figure for the period you picked, against earlier ones. “First seen” is the day we collected it. “Known on” can be earlier, if the source gives its own date.',
  mix: 'What the total is made of. Shown only if the parts add up to the total the source printed. “On year” is the change in share, in percentage points.',
  map: 'A bigger box means a bigger number. Green grew on last year, red fell, and stronger colour means a bigger move. Click a box to follow that one.',
  heat: 'Each row is an item and each column a period. Read along a row for a trend. Click a cell to pick that item and period. Blank means last year is not held.',
  stand: 'Items that broke their own pattern in this period. The rules are fixed: a first rise or fall after 4 or more the other way, 4 or more falls in a row, or the highest or lowest of all the periods we hold.',
  shift: '“Share gained” shows who became a bigger part of the total than last year. “Drove growth” splits the growth of the total, so the bars add up to it. Without a real total, it shows each one’s own growth on last year.',
  moves: 'What the latest collection brought for this table: figures we did not have, and figures the source changed.',
  list: 'Click a name to follow it, or a column to sort. The star adds it to your watchlist. Each group has its own unit and accounting standard, so compare only inside a group.',
  every: 'Each period with the value we hold now, and the one before it if the source changed it.',
  firms: 'The same period, added up for each company.',
  revised: 'Past figures of this table that the source later changed, newest first. A model tested on today’s numbers would see them too early.',
}
const KEYS = 'Keys: ← → change the period. / picks an item, R replays, H hides this help, Esc goes back to the total.'

export const td = (...content) => h('td', {}, ...content)
export const num = (value) => h('td', { class: 'num' }, exact(value))
const named = (item) => itemName(item, feed.items)
const plain = (row) => plainName(row, feed.items)
export const same = (names, name = (text) => text) => Object.fromEntries(names.map((text) => [text, name(text)]))
export const unique = (rows, key) => [...new Set(rows.map((row) => row[key]))]
// What a number was before, if the source changed it.
export const earlier = (row) => [num(row.version > 1 ? row.previous_value : null), num(row.version > 1 ? row.difference : null)]
export const review = (status) => (status === 'needs review' ? h('span', { class: 'badge warn', title: 'Read from a scanned page. Nobody has checked it yet.' }, '! needs review') : status ?? '–')
export const field = (label, ...content) => h('div', { class: 'field' }, h('small', {}, label), ...content)
export const select = (label, all, picked, onpick, id) => field(label, h('select', { id, 'aria-label': label, onchange: (event) => onpick(event.target.value) },
  Object.entries(all).map(([value, text]) => h('option', { value, selected: value === picked }, text))))

// Every period we hold of one item.
export function chart(rows, label, more = {}) {
  const { periods, values } = lineOf(rows)
  return lineChart({
    labels: periods.map((period) => periodName(period, rows[0].period_type)), series: [{ name: label, color: 'var(--accent)', values, area: !values.some((value) => value < 0) }],
    exact, label, room: periods[0].includes(' to ') ? 120 : 72, height: more.height, picked: more.period ? [periods.indexOf(more.period)] : [],
    onpick: more.onperiod && ((i) => values[i] != null && more.onperiod(periods[i])),
  })
}

// ---- What is picked -----------------------------------------------------------------------------

// The feed's tables, and the one on show if the view needs it. asked: only while replaying, so the latest is always the latest.
// since: the collection before, if there is one.
export async function loadTables(picks, view, asked, now, since) {
  const overview = await get('tables', asked)
  if (view !== 'desk' || !overview.datasets.length) return { ...overview, asked, now }
  const { dataset, unit } = tableOf(overview.datasets, picks)
  const figuresIn = (of) => get('figures', { dataset: dataset.id, unit: of, ...asked, ...(since && { since }) })
  const others = feed.lists_all_units ? dataset.units.filter((other) => other !== unit && !other.includes('(')) : [] // not a company's own conversion
  const [figures, changes, ...more] = await Promise.all([figuresIn(unit), get('changes', { dataset: dataset.id, ...asked }), ...others.map(figuresIn)])
  return { ...overview, asked, now, since, dataset, unit, figures, changes, more, ...pickedOf(figures.rows, wantedOf(picks, feed.start), now) }
}

const starId = (item) => `${feed.id}: ${item}`

export function tableTools(view, picks, { onpick, stepper, starred }) {
  if (!view.figures) return []
  const { datasets, dataset, unit, figures, kind, item, period } = view
  const kinds = kindsOf(figures.rows)
  const rows = figures.rows.filter((row) => row.period_type === kind)
  const periods = rows.filter((row) => row.item === item).map((row) => row.period).sort()
  const others = unique(alike(rows, item), 'item').filter((name) => name !== item).sort()
  const watching = unique(figures.rows, 'item').some((name) => starred.has(starId(name)))
  return [
    select('Table', Object.fromEntries(datasets.map((d) => [d.id, d.title])), dataset.id, (id) => onpick({ dataset: id, unit: '', kind: '', item: '', period: '', versus: '', show: '' })),
    dataset.units.length > 1 && select('Unit', same(dataset.units), unit, (next) => onpick({ unit: next, kind: '', item: '', period: '', versus: '', show: '' })),
    Object.keys(kinds).length > 1 && field('By', choices(kinds, kind, (next) => onpick({ kind: next, period: '' }))),
    select(feed.item_word ?? 'Item', same(unique(rows, 'item').sort(), named), item, (next) => onpick({ item: next, versus: '' }), 'item'),
    field('Period', ...stepper(periods, period, (name) => periodName(name, kind), (next) => onpick({ period: next }))),
    others.length > 0 && select('Compare with', { '': 'Nothing', ...same(others, named) }, others.includes(picks.versus) ? picks.versus : '', (next) => onpick({ versus: next })),
    watching && field('Show', choices({ '': 'All', [WATCHED]: `${WATCHED} Watchlist` }, picks.show, (next) => onpick({ show: next }))),
  ]
}

// ---- The workbench ------------------------------------------------------------------------------

function headlineBar({ headlines }, onpick) {
  return h('div', { class: 'headlines' }, headlines.map((line) => h('button', { type: 'button', onclick: () => onpick({ ...NOTHING_PICKED, ...headlinePick(line) }) },
    `${headlineName(line)}: ${exact(line.value)} ${line.unit} `, change(line.on_year), line.on_year != null && ' on last year')))
}

function compareChart(mine, other, kind) {
  const { periods, lines } = comparedOf(mine, other)
  if (!periods.length) return empty('These two have no periods in common that can be compared.')
  return [lineChart({
    labels: periods.map((period) => periodName(period, kind)), height: 300, room: 72, label: 'Two items compared', fromZero: !lines.flat().some((value) => value < 0), exact: (value) => value.toFixed(1),
    series: [[mine, 'var(--accent)'], [other, 'var(--series-2)']].map(([rows, color], i) => ({ name: plain(rows[0]), color, values: lines[i] })),
  }), note(`Both start at 100 in ${periodName(periods[0], kind)}, so you compare how they moved, not their size.`)]
}

// Two years of months, one above the other, as for vehicles.
function yearChart({ item, kind, period, now }, mine, onpick) {
  const months = monthsOf(mine, period, now)
  const year = period.slice(0, 4)
  const names = YEAR.map((_, i) => `${year}-${String(i + 1).padStart(2, '0')}`)
  return [lineChart({
    labels: YEAR, series: twoYears(months, (m) => m.value), height: 232, label: `${item} by month`, exact, picked: [names.indexOf(period)],
    onpick: (i) => mine.some((row) => row.period === names[i] && row.value != null) && onpick({ period: names[i] }),
  }), h('div', { class: 'strip-label' }, `Growth on last year, ${periodName(period, kind).slice(-4)}`), growthStrip(YEAR, growthByMonth(months))]
}

function longChart({ kind, period }, mine, onpick) {
  const { periods } = lineOf(mine)
  const grown = growthIn(mine, periods)
  return [chart(mine, named(mine[0].item), { height: 232, period, onperiod: (next) => onpick({ period: next }) }),
    periods.length > 1 && periods.length <= MOST_STRIP && grown.some((value) => value != null)
      && [h('div', { class: 'strip-label' }, 'Growth on last year'), growthStrip(periods.map((name) => periodName(name, kind)), grown)]]
}

function shareChart(rows, mine, { period, kind }, onpick) {
  const { periods } = lineOf(mine)
  const shares = periods.map((name) => {
    const [total, own] = [totalOf(rows, name), mine.find((row) => row.period === name)]
    return total && own?.value != null ? own.value / total.value : null
  })
  return lineChart({
    labels: periods.map((name) => periodName(name, kind)), height: 300, room: 72, label: 'Share of the total', format: (v) => percent(v), exact: (v) => percent(v, 2), picked: [periods.indexOf(period)],
    series: [{ name: 'Share of the total', color: 'var(--accent)', values: shares, area: true }], onpick: (i) => shares[i] != null && onpick({ period: periods[i] }),
  })
}

function mainPanel(box, view, { rows, mine, own, now }, actions) {
  const { item, kind, period, unit, figures } = view
  const { picks, onpick, onopen, look, onlook } = actions
  const other = rows.filter((row) => row.item === picks.versus && row.item !== item)
  const looks = { ...(kind === 'month' && { year: 'This year and last' }), all: 'All we hold', ...(own?.share != null && { share: 'Share of total' }) }
  const shown = Object.hasOwn(looks, look) ? look : Object.keys(looks)[0]
  const share = shown === 'share' && !other.length
  const draw = { year: () => yearChart(view, mine, onpick), all: () => longChart(view, mine, onpick), share: () => shareChart(rows, mine, view, onpick) }[shown]
  return box(h('span', {}, named(item), ' ', h('small', {}, `${figures.title} · ${unit}`)), 'main', [
    onopen && now.row.company && h('button', { type: 'button', class: 'linkish', onclick: () => onopen(now.row.company) }, 'Full page →'),
    picks.item && h('button', { type: 'button', class: 'linkish', 'aria-label': 'Clear the item', onclick: () => onpick({ item: '', versus: '' }) }, '✕'),
    !other.length && Object.keys(looks).length > 1 && choices(looks, shown, onlook),
  ],
  h('div', { class: 'quote' }, h('strong', {}, share ? percent(own.share, 2) : exact(now.value)), h('span', { class: 'sub' }, share ? periodName(period, kind) : `${unit}, ${periodName(period, kind)}`),
    h('dl', {}, h('dt', {}, 'On last year'), h('dd', {}, share ? points(own.share_gained, 2) : change(now.on_year)),
      !share && [h('dt', {}, 'On the one before'), h('dd', {}, change(now.on_previous))])),
  other.length ? compareChart(mine, other, kind) : draw(),
  unit.includes('as printed') && note('From the source’s old reports, which print fewer digits.'))
}

function partBar(part) {
  const bar = h('div', { class: 'part-bar' }, h('i'))
  bar.firstChild.style.width = `${part * 100}%`
  return bar
}

function snapshotPanel(box, view, { mine, own, now }) {
  const { kind, period, unit } = view
  const best = mine.filter((row) => row.value != null).reduce((top, row) => (top && top.value >= row.value ? top : row), null)
  const { row } = now
  const running = mine.find((r) => !isOver(r.period, view.now, kind))
  return box('Snapshot', 'snap', h('span', { class: 'sub' }, periodName(period, kind)),
    h('div', { class: 'cells' },
      cell('Figure', exact(now.value), unit),
      running ? cell(`${periodName(running.period, kind)} so far`, exact(running.value), 'not over yet') : cell('Status', review(row.status), 'as the source says'),
      cell('On last year', change(now.on_year), now.before == null ? 'not held' : `was ${exact(now.before)}`),
      cell('On the one before', change(now.on_previous), now.on_previous == null ? 'not held' : 'the period before'),
      cell('Highest we hold', exact(best?.value), best ? periodName(best.period, kind) : ''),
      cell('Before the source changed it', exact(row.version > 1 ? row.previous_value : null), row.version > 1 ? `now ${exact(row.value)}` : 'never changed'),
      cell('First seen', shortDay(row.first_seen), dayName(row.first_seen).slice(-4)),
      cell('Known on', shortDay(row.known_on), row.known_from)),
    own?.share != null && h('div', { class: 'part' }, h('span', {}, 'This one', h('b', {}, percent(own.share))), h('span', {}, h('b', {}, percent(1 - own.share)), 'Rest of the total'), partBar(own.share)))
}

// What the total is made of, over time. Only for a table whose parts add up to the source's own total.
function mixPanel(box, { kind, period }, { rows, items }, onpick) {
  const periods = lineOf(rows.filter((row) => row.period <= period)).periods.slice(-MOST_STRIP)
  const totals = periods.map((name) => totalOf(rows, name))
  const top = items.slice(0, MOST_PARTS)
  const value = (item, name) => rows.find((row) => row.item === item && row.period === name)?.value
  const rest = items.slice(MOST_PARTS)
  const restOf = (key) => (rest.every((row) => row[key] != null) ? rest.reduce((all, row) => all + row[key], 0) : null)
  const color = (i) => `var(--series-${i + 1})`
  const line = (name, share, gained, paint) => [h('span', {}, h('i', { color: paint }), name), h('b', {}, percent(share)), h('span', { class: 'sub' }, points(gained))]
  return box('What makes up the total', 'mix', h('span', { class: 'sub' }, periodName(period, kind)),
    lineChart({
      labels: periods.map((name) => periodName(name, kind)), height: 190, room: 72, label: 'Share of the total by period', named: false, format: (v) => percent(v, 0), exact: (v) => percent(v),
      series: top.map((row, i) => ({ name: plain(row), color: color(i), values: totals.map((total, at) => (total && value(row.item, periods[at]) != null ? value(row.item, periods[at]) / total.value : null)) })),
    }),
    h('div', { class: 'families' }, h('small', {}, periodName(period, kind)), h('small', {}, 'Share'), h('small', {}, 'On year'),
      top.map((row, i) => line(h('button', { type: 'button', class: 'linkish', onclick: () => onpick({ item: row.item }) }, plain(row)), row.share, row.share_gained, color(i))),
      rest.length > 0 && line(`${rest.length} others`, restOf('share'), restOf('share_gained'), 'var(--last-year)')))
}

// Says why a panel holds one thing only, so that it does not look broken.
const alone = (items) => items.length === 1 && note(`${plain(items[0])} is the only one here with this unit${items[0].standard ? ' and accounting standard' : ''}, so there is nothing to set beside it. Pick another in the list below.`)

function mapPanel(box, { kind, period, item, figures, unit }, items, onpick) {
  const below = items.filter((row) => row.value <= 0)
  const drawn = items.length > 1 ? items.filter((row) => row.value > 0) : [] // one box alone says nothing
  const title = figures.title.split(',')[0]
  return box('Market map', 'map', h('span', { class: 'sub' }, `${periodName(period, kind)} · size: ${title[0].toLowerCase()}${title.slice(1)} · colour: growth`), drawn.length
    ? marketMap(drawn.map((row) => ({ name: row.item, label: plain(row), value: row.value, growth: row.on_year, text: signed(row.on_year), title: `${plain(row)}: ${exact(row.value)} ${unit}`, picked: row.item === item })), (next) => onpick({ item: next }))
    : items.length !== 1 && empty('No figures above zero for this period.'), alone(items),
  below.length > 0 && note(`Zero or below, so without a box: ${below.map((row) => `${plain(row)} ${exact(row.value)}`).join(', ')}.`))
}

function heatPanel(box, { kind, period, item }, rows, items, onpick) {
  const periods = columnsOf(rows, period)
  const shown = items.slice(0, MOST_ROWS).map((row) => ({ name: row.item, label: plain(row), title: row.item, values: growthIn(rows.filter((r) => r.item === row.item), periods) }))
  const side = h('span', { class: 'sub' }, kind === 'month' ? `${period.slice(0, 4)}, %` : '%')
  return box('Growth on last year, period by period', 'heat', side, kind === 'date' ? empty('These are counts on a day, which do not fall on the same day each year.') : [
    heatmap(periods.map((name) => shortPeriod(name, kind)), shown, {
      symbol: item, picked: [periods.indexOf(period)], onpick: (next) => onpick({ item: next }), oncell: (next, i) => onpick({ item: next, period: periods[i] }),
    }), items.length > MOST_ROWS && note(`The ${MOST_ROWS} largest of ${items.length}.`)])
}

function standoutsPanel(box, { kind, period }, rows, items, onpick) {
  const shown = new Map(items.map((row) => [row.item, row]))
  const found = standoutsOf(rows, period, exact).filter((one) => shown.has(one.item))
  return box('Worth a look', 'stand', h('span', { class: 'sub' }, periodName(period, kind)), found.length ? [
    h('div', { class: 'stands' }, found.slice(0, MOST_NOTES).map((one) => h('button', { type: 'button', onclick: () => onpick({ item: one.item }) },
      h('i', { class: one.good ? 'up' : 'down' }, one.good ? '▲' : '▼'), h('b', {}, plain(shown.get(one.item))), h('span', {}, one.text)))),
    found.length > MOST_NOTES && note(`${found.length - MOST_NOTES} more not shown.`),
  ] : empty('Nothing broke its own pattern.'))
}

function shiftPanel(box, { kind, period }, rows, items, total, { shift, onshift, onpick }) {
  const name = periodName(period, kind)
  const bars = (key, text) => items.filter((row) => row[key] != null).sort((a, b) => b[key] - a[key])
    .map((row) => ({ name: plain(row), value: row[key], text: text(row[key]), title: `${plain(row)}: ${exact(row.value)}`, onclick: () => onpick({ item: row.item }) }))
  const most = (rows) => (rows.length > MOST_ROWS ? [...rows.slice(0, 8), ...rows.slice(-7)] : rows)
  const few = (rows) => rows.length > MOST_ROWS && note(`The 8 highest and 7 lowest of ${rows.length}.`)
  if (!total) {
    const own = bars('on_year', (value) => signed(value))
    return box('Who is growing', 'shift', h('span', { class: 'sub' }, name), own.length ? [growthBars(most(own)), few(own), alone(items), note('Each one’s own growth on last year. There is no total to take a share of.')] : empty('Last year is not held for this period.'))
  }
  const side = choices({ share_gained: 'Share gained', contribution: 'Drove growth' }, shift, onshift)
  const shown = bars(shift, (value) => points(value, 2))
  const grown = standingOf(rows.filter((row) => row.item === total.item), period).on_year
  const rest = shift === 'contribution' && grown != null ? grown - shown.reduce((sum, row) => sum + row.value, 0) : 0
  const others = Math.abs(rest) > 0.00005 ? [{ name: 'Everyone else', value: rest, text: points(rest, 2), title: 'Everything not listed here' }] : []
  return box('Who is winning', 'shift', side, shown.length ? [growthBars([...most(shown), ...others]), few(shown), note(shift === 'contribution'
    ? `The total changed ${signed(grown)} in ${name}. The bars of all items add up to that.` : `Change in share of the total, ${name} against last year.`)]
    : empty('Last year is not held for this period.'))
}

function movesPanel(box, { since, figures }, { seen, onseen, onpick }) {
  const side = choices({ new: 'New figures', changed: 'Changed figures' }, seen, onseen)
  const make = (...content) => box('Since the last collection', 'moves', side, ...content)
  if (!since) return make(empty('Needs an earlier collection to compare with. Each daily run adds one.'))
  const rows = figures.moved.filter((row) => (row.version > 1) === (seen === 'changed'))
  const pick = (row) => () => onpick({ item: row.item, kind: row.period_type, period: row.period, versus: '' })
  const sign = (row) => (seen === 'new' ? ['', '•'] : row.difference > 0 ? ['up', '▲'] : ['down', '▼'])
  return make(rows.length ? h('div', { class: 'stands' }, rows.slice(0, MOST_NOTES).map((row) => h('button', { type: 'button', onclick: pick(row) },
    h('i', { class: sign(row)[0] }, sign(row)[1]), h('b', {}, plain(row)),
    h('span', {}, `${periodName(row.period, row.period_type)}: ${seen === 'changed' ? `${exact(row.previous_value)} → ` : ''}${exact(row.value)}`)))) : empty(seen === 'new' ? 'No new figures in this table.' : 'Nothing in this table was changed.'),
  rows.length > MOST_NOTES && note(`${rows.length - MOST_NOTES} more not shown.`), note(`Since ${dayName(since)}.`))
}

function listPanel(box, view, items, { order, onorder, onpick, starred, onstar }, keep) {
  const { kind, period, item, unit, figures, more } = view
  const first = items[0]?.standard
  const own = { standard: first, unit, items: items.map((row) => ({ ...row, period, period_type: kind })) }
  const tables = [{ unit, rows: figures.rows }, ...more.map((other) => ({ unit: other.unit, rows: other.rows }))]
  const groups = feed.lists_all_units ? [own, ...everyoneOf(tables, kind, period, view.now).filter((group) => group.unit !== unit || group.standard !== first)] : [own]
  const kept = groups.map((group) => ({ ...group, items: group.items.filter(keep) })).filter((group) => group.items.length)
  const shares = items.some((row) => row.share != null)
  const sorts = { item: [feed.item_word ?? 'Item', ''], value: ['Figure', 'num'], on_year: ['On last year', 'num'], on_previous: ['On the one before', 'num'], ...(shares && { share: ['Share', 'num'], share_gained: ['Share gained', 'num'] }) }
  const by = Object.hasOwn(sorts, order) ? order : 'value'
  const sorted = (rows) => (by === 'item' ? [...rows].sort((a, b) => a.item.localeCompare(b.item)) : by === 'value' ? rows : [...rows].sort((a, b) => (b[by] ?? -Infinity) - (a[by] ?? -Infinity)))
  const head = Object.entries(sorts).map(([id, [label, type]]) => [h('button', { type: 'button', onclick: () => onorder(id) }, label + (by === id ? ' ↓' : '')), type])
  const star = (row) => h('button', {
    type: 'button', class: 'star', 'aria-pressed': String(starred.has(starId(row.item))), 'aria-label': `Watch ${row.item}`, onclick: (event) => { event.stopPropagation(); onstar(starId(row.item)) },
  }, starred.has(starId(row.item)) ? '★' : '☆')
  const columns = [['', ''], ...head, ['Period', ''], ['Trend', ''], ['', '']]
  const line = (group) => (row) => h('tr', { class: `link ${row.item === item && group.unit === unit ? 'picked' : ''}`, onclick: () => onpick({ unit: group.unit, item: row.item, kind: row.period_type, period: row.period, versus: '' }) },
    td(star(row)), td(h('button', { type: 'button', class: 'linkish' }, plain(row)), ' ', h('span', { class: 'sub' }, feed.companies[row.company]?.name)), num(row.value), h('td', { class: 'num' }, change(row.on_year)), h('td', { class: 'num' }, change(row.on_previous)),
    shares && [h('td', { class: 'num' }, percent(row.share, 2)), h('td', { class: 'num' }, points(row.share_gained, 2))],
    td(periodName(row.period, row.period_type)), td(sparkline(row.trend)), td(row.status === 'needs review' && review(row.status)))
  const title = (group) => h('tr', { class: 'group' }, h('td', { colspan: columns.length }, [group.standard, group.unit].filter(Boolean).join(' · ')))
  return box(feed.item_word ? 'Companies' : 'Items', 'list', h('span', { class: 'sub' }, `${kept.reduce((count, group) => count + group.items.length, 0)} listed · click one to follow it`),
    kept.length ? table(columns, kept.flatMap((group) => [groups.length > 1 && title(group), ...sorted(group.items).map(line(group))].filter(Boolean))) : empty('None on your watchlist here.'))
}

function everyPanel(box, mine, { item, kind, period }, onpick) {
  return box('Every period', 'every', h('span', { class: 'sub' }, named(item)), table([['Period', ''], ['Value', 'num'], ['On last year', 'num'], ['Status', ''], ['First seen', ''], ['Known on', ''], ['Known from', ''], ['Earlier value', 'num'], ['Difference', 'num']],
    [...mine].reverse().map((row) => h('tr', { class: `link ${row.period === period ? 'picked' : ''}`, onclick: () => onpick({ period: row.period }) },
      td(h('button', { type: 'button', class: 'linkish' }, periodName(row.period, kind))), num(row.value), h('td', { class: 'num' }, change(standingOf(mine, row.period).on_year)),
      td(review(row.status)), td(dayName(row.first_seen)), td(dayName(row.known_on)), td(row.known_from), earlier(row)))))
}

const changeRows = (rows, withTable) => table([['Known on', ''], ...(withTable ? [['Table', '']] : []), ['Item', ''], ['Period', ''], ['Before', 'num'], ['After', 'num'], ['Difference', 'num'], ['Unit', ''], ['Known from', ''], ['First seen', '']],
  rows.map((row) => h('tr', {}, td(dayName(row.known_on)), withTable && td(row.title), td(named(row.item)), td(periodName(row.period, row.period_type)), num(row.previous_value), num(row.value), num(row.difference), td(row.unit), td(row.known_from), td(dayName(row.first_seen)))))

const firmBars = (rows) => rankedBars(rows.map((row) => ({ name: row.company, value: row.value, text: exact(row.value), title: `${row.company}: ${exact(row.value)}` })))

export function drawTables(view, actions) {
  if (!view.figures) return [empty('Nothing had been collected by then.')]
  const { figures, item, kind, period, unit, changes } = view
  const { onpick, picks, starred } = actions
  const box = boxes(actions, HELP)
  const rows = alike(figures.rows, item).filter((row) => row.period_type === kind)
  const mine = rows.filter((row) => row.item === item)
  const keep = picks.show === WATCHED ? (row) => starred.has(starId(row.item)) : () => true
  const all = itemsOf(rows, period)
  const items = all.filter(keep)
  const total = totalOf(rows, period)
  const now = standingOf(mine, period)
  const about = { rows, mine, now, items: all, own: all.find((row) => row.item === item) }
  const firms = kind === 'month' && figures.by_company?.months[period]
  return [
    headlineBar(view, onpick),
    actions.help && h('p', { class: 'how' }, KEYS),
    h('div', { class: `desk many ${total ? '' : 'no-mix'}` },
      mainPanel(box, view, about, actions), snapshotPanel(box, view, about), total && mixPanel(box, view, about, onpick),
      mapPanel(box, view, items.slice(0, 40), onpick), heatPanel(box, view, rows, items, onpick),
      standoutsPanel(box, view, rows, items, onpick), shiftPanel(box, view, rows, items, total, actions), movesPanel(box, view, actions),
      listPanel(box, view, all, actions, keep),
      everyPanel(box, mine, view, onpick),
      firms && box('By company', 'firms', h('span', { class: 'sub' }, `${periodName(period, kind)}, ${unit}`), firmBars(firms), note(figures.by_company.note)),
      box('What the source changed', `revised${firms ? '' : ' alone'}`, h('span', { class: 'sub' }, `${figures.title} · ${exact(changes.total)} changes`),
        changes.rows.length ? changeRows(changes.rows) : empty('Nothing in this table has changed yet.'))),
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
