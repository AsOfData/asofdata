const NAMES = { idea: 'Your idea', equal: 'All in equal parts', nifty: 'NIFTY 50' }
const $ = (id) => document.getElementById(id)
const pct = (v, digits = 1) => `${v > 0 ? '+' : v < 0 ? '\u2212' : ''}${Math.abs(v * 100).toFixed(digits)}%`
const day = (iso) => new Date(`${iso}T00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })

function h(tag, props = {}, ...children) {
  const node = document.createElement(tag)
  for (const [name, value] of Object.entries(props)) node.setAttribute(name, value)
  node.append(...children)
  return node
}
function s(tag, props, ...children) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag)
  for (const [name, value] of Object.entries(props)) node.setAttribute(name, value)
  node.append(...children)
  return node
}
const table = (heads, rows) => h('div', { class: 'scroll' }, h('table', {},
  h('thead', {}, h('tr', {}, ...heads.map((t) => h('th', { scope: 'col' }, t)))),
  h('tbody', {}, ...rows.map((row) => h('tr', {}, ...row.map((cell) => cell instanceof Node && cell.tagName === 'TD' ? cell : h('td', {}, cell)))))))
const named = (key) => h('td', {}, h('span', { class: `key ${key}` }), NAMES[key])

async function ask(path, body) {
  const reply = await fetch(path, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const found = await reply.json().catch(() => ({ detail: 'The test stopped with an error. The window that runs this page shows why.' }))
  if (!reply.ok) throw new Error(typeof found.detail === 'string' ? found.detail : 'Check the numbers and dates, then try again.')
  return found
}

function chart(lines) {
  const [W, H, left, right, top, bottom] = [980, 340, 46, 132, 12, 28]
  const keys = Object.keys(NAMES)
  const all = keys.flatMap((k) => lines[k])
  // Equal steps up the chart are equal percentages, so early and late years can be compared.
  const [low, high] = [Math.log(Math.min(...all) * 0.96), Math.log(Math.max(...all) * 1.04)]
  const x = (i) => left + (i / (lines.day.length - 1)) * (W - left - right)
  const y = (v) => top + ((high - Math.log(v)) / (high - low)) * (H - top - bottom)
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'What 1 rupee became. The same numbers are in the table by year.' })
  for (const v of [0.25, 0.5, 1, 2, 4, 8, 16, 32]) {
    if (Math.log(v) < low || Math.log(v) > high) continue
    svg.append(s('line', { class: 'grid', x1: left, x2: W - right, y1: y(v), y2: y(v) }), s('text', { x: left - 8, y: y(v) + 4, 'text-anchor': 'end' }, `₹${v}`))
  }
  let shown = -99
  lines.day.forEach((d, i) => {
    if (i && d.slice(0, 4) !== lines.day[i - 1].slice(0, 4) && x(i) - shown > 50 && x(i) < W - right - 20) {
      svg.append(s('text', { x: x(i), y: H - 8, 'text-anchor': 'middle' }, d.slice(0, 4))); shown = x(i)
    }
  })
  const ends = keys.map((k) => ({ k, y: y(lines[k].at(-1)) })).sort((a, b) => a.y - b.y)
  ends.forEach((e, i) => { if (i) e.y = Math.max(e.y, ends[i - 1].y + 16) })
  for (const { k, y: at } of ends) {
    svg.append(s('path', { class: k, d: lines[k].map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join('') }),
      s('text', { class: 'name', x: W - right + 8, y: at + 4 }, NAMES[k]))
  }
  const line = s('line', { class: 'grid', y1: top, y2: H - bottom, visibility: 'hidden' })
  svg.append(line)
  const tip = h('div', { class: 'tip', hidden: '' })
  const box = h('div', { class: 'chart' }, svg, tip)
  svg.addEventListener('pointermove', (event) => {
    const frame = svg.getBoundingClientRect()
    const i = Math.max(0, Math.min(lines.day.length - 1, Math.round((((event.clientX - frame.left) / frame.width) * W - left) / (W - left - right) * (lines.day.length - 1))))
    line.setAttribute('x1', x(i)); line.setAttribute('x2', x(i)); line.setAttribute('visibility', 'visible')
    tip.replaceChildren(day(lines.day[i]), ...keys.map((k) => h('div', {}, h('span', { class: `key ${k}` }), NAMES[k], h('b', {}, `₹${lines[k][i].toFixed(2)}`))))
    tip.hidden = false
    const px = (x(i) / W) * frame.width
    // The page's rules forbid style attributes, but setting one property from here is allowed.
    tip.style.left = `${px > frame.width / 2 ? px - tip.offsetWidth - 12 : px + 12}px`
  })
  svg.addEventListener('pointerleave', () => { tip.hidden = true; line.setAttribute('visibility', 'hidden') })
  return box
}

function verdict({ results, luck, tried }) {
  const ahead = results.idea.yearly - results.equal.yearly
  const first = `Your idea earned ${pct(results.idea.yearly)} a year after costs. Holding all the same shares in equal parts earned ${pct(results.equal.yearly)}.`
  const beat = `Before costs it did better than ${Math.round(luck * 100)} of 100 random picks.`
  const then = ahead <= 0 ? 'So choosing with this signal did not help.'
    : luck >= 0.95 ? 'That is hard to explain by luck alone, but it needs checking on days not seen yet.'
      : 'So this could easily be luck.'
  return `${first} ${beat} ${then}${tried > 5 ? ` You have now tried ${tried} different ideas: the more you try, the more likely it is that one looks good by chance.` : ''}`
}

function show(found) {
  const { results, years, changes } = found
  const keys = Object.keys(NAMES)
  $('result').replaceChildren(
    h('p', { class: 'verdict' }, verdict(found)),
    ...(found.leader ? [h('p', {}, `${found.leader.share} alone made ${Math.round(found.leader.profit * 100)}% of the profit, and was up to ${Math.round(found.leader.most_held * 100)}% of the money at one time. ${found.leader.profit > 0.4 ? 'So this result rests mostly on one share.' : ''}`)] : []),
    table(['', 'A year', 'Worst fall', 'Yearly swing', '₹1 became'], keys.map((k) => [named(k), pct(results[k].yearly), pct(results[k].worst_fall), pct(results[k].swing).slice(1), `₹${results[k].grew_to.toFixed(2)}`])),
    h('h3', {}, `What ₹1 became, ${day(found.start)} to ${day(found.end)}`), chart(found.lines),
    h('h3', {}, 'Each year'),
    table(['', ...Object.keys(years.idea)], keys.map((k) => [named(k), ...Object.values(years[k]).map((v) => pct(v, 0))])),
    h('p', { class: 'quiet' }, `${found.shares} shares to choose from. Trading cost ${pct(found.cost_a_year).slice(1)} a year. Data: ${found.plugin}.`),
    h('details', {}, h('summary', {}, `Every change of shares (${changes.length})`),
      table(['Day', 'Bought', 'Sold'], changes.map((c) => [day(c.day), h('td', { class: 'words' }, c.bought.join(', ') || 'nothing'), h('td', { class: 'words' }, c.sold.join(', ') || 'nothing')]))))
  $('result').hidden = false
}

function showModels(found) {
  if (!found) return $('models').replaceChildren(h('p', { class: 'quiet' }, 'Not run yet. This fills in when all the prices have been downloaded and the models have been trained.'))
  const [from, to] = found.periods.test
  const words = ({ gain, sure }) => Math.abs(sure) < 2 ? 'no clear difference' : gain > 0 ? 'clearly better' : 'clearly worse'
  const says = Object.entries(found.gains).map(([model, g]) => `${model}: ${words(g.all)} over all ${found.shares} shares, and ${words(g.group)} on the ${found.group} vehicle makers.`)
  $('models').replaceChildren(
    h('p', { class: 'verdict' }, `With our Vahan data added. ${says.join(' ')}`),
    table(['Model', 'Learned from', 'Order score', 'Vehicle makers only', 'A year', 'Worst fall', 'Cost a year'], [
      ...found.runs.map((r) => [r.model, r.data === 'prices' ? 'Prices' : 'Prices and Vahan', r.rank_ic.toFixed(3), r.group_rank_ic.toFixed(3), pct(r.result.yearly), pct(r.result.worst_fall), pct(r.cost_a_year).slice(1)]),
      ['All in equal parts', '', '', '', pct(found.equal.yearly), pct(found.equal.worst_fall), ''],
      ['NIFTY 50', '', '', '', pct(found.nifty.yearly), pct(found.nifty.worst_fall), '']]),
    h('p', { class: 'quiet' }, `Scored from ${day(from)} to ${day(to)}, which the models never saw. They learned on ${found.periods.train[0].slice(0, 4)} to ${found.periods.train[1].slice(0, 4)}. Each held ${found.hold} shares and replaced up to ${found.swap} a day. Order score: 0 is chance and 1 is perfect; 0.03 to 0.05 is already good for daily share prices. Run on ${found.ran}.`))
}

function showFeeds(feeds) {
  const withData = feeds.filter((f) => f.tables.length)
  const seen = (f) => f.last_collected ? new Date(f.last_collected).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' }) : 'not collected yet'
  $('feeds').replaceChildren(
    h('p', {}, `${feeds.length} feeds, ${withData.length} with data. Read from our private Hugging Face dataset when this page's program started.`),
    table(['Feed', 'Tables', 'Companies', 'From', 'To', 'Last collected (IST)'], feeds.map((f) => [
      `${f.number} · ${f.name}`, String(f.tables.length), String(f.companies.length), f.first ? day(f.first) : '\u2013', f.last ? day(f.last) : '\u2013', seen(f)])),
    h('p', { class: 'quiet' }, 'Being listed here does not make a feed a signal. The signals you can test are in the form above.'))
}

const form = $('idea')
const choices = await ask('/api/choices')
$('reader').textContent = choices.assistant.name
$('company').textContent = choices.assistant.company
form.signal.append(...choices.signals.map((c) => h('option', { value: c.column }, c.label)))
if (choices.signals.some((c) => c.column === 'vahan_growth_3m')) form.signal.value = 'vahan_growth_3m'
form.end.value = form.end.max = form.start.max = choices.last
showFeeds(choices.feeds)
const about = () => {
  const c = choices.signals.find((x) => x.column === form.signal.value)
  $('about').textContent = `${c.about}. Covers ${c.shares} shares, from ${day(c.first)}.`
}
form.signal.addEventListener('change', about)
about()
let last = null // the test on the page, so that "now with 5 shares" can change it
const buttons = document.querySelectorAll('button')

async function run() {
  $('state').className = 'quiet'
  $('state').textContent = 'Qlib is running the test. Ten years take about half a minute.'
  $('result').hidden = true
  const { signal, best, hold, cost, start, end } = Object.fromEntries(new FormData(form))
  last = { signal, best, hold: Number(hold), cost: Number(cost), start, end }
  show(await ask('/api/test', last))
  $('state').textContent = ''
}

// One thing at a time: Qlib runs one test, and a second click would only wait behind it.
async function busy(event, work) {
  event.preventDefault()
  for (const b of buttons) b.disabled = true
  try {
    await work()
  } catch (error) {
    $('state').className = 'wrong'
    $('state').textContent = error.message
  } finally {
    for (const b of buttons) b.disabled = false
  }
}

form.addEventListener('submit', (event) => busy(event, async () => { $('read').hidden = true; await run() }))
$('ask').addEventListener('submit', (event) => busy(event, async () => {
  $('read').hidden = true
  $('state').className = 'quiet'
  $('state').textContent = `${choices.assistant.name} is reading your question.`
  const found = await ask('/api/ask', { question: new FormData($('ask')).get('question'), before: last })
  $('state').textContent = ''
  $('read').replaceChildren(h('p', {}, found.idea ? found.understood : found.answer),
    ...(found.idea && found.assumed.length ? [h('p', { class: 'quiet' }, `I chose: ${found.assumed.join('; ')}.`)] : []))
  $('read').hidden = false
  if (!found.idea) return
  for (const [name, value] of Object.entries(found.idea)) form[name].value = value
  about()
  await run()
}))
showModels(await ask('/api/models'))
