import { h, s } from './dom.js'
import { axisRange } from './logic.js'

const short = new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 })
const PAD = { left: 62, right: 24, top: 14, bottom: 26 }

// Redraws when its box changes width.
function responsive(className, draw) {
  const box = h('div', { class: className })
  let width = 0
  new ResizeObserver(([entry]) => {
    const next = Math.floor(entry.contentRect.width)
    if (next && next !== width) {
      width = next
      box.replaceChildren(...draw(width))
    }
  }).observe(box)
  return box
}

const legend = (series) => h('div', { class: 'legend' }, series.map((line) =>
  h('span', {}, h('i', { color: line.color }), line.name)))

function drawAxes(svg, { labels, x, y, low, high, width, height, format }) {
  for (let i = 0; i <= 4; i += 1) {
    const value = low + ((high - low) * i) / 4
    svg.append(
      s('line', { class: i ? 'grid' : 'axis', x1: PAD.left, x2: width - PAD.right, y1: y(value), y2: y(value) }),
      s('text', { x: PAD.left - 8, y: y(value) + 4, 'text-anchor': 'end' }, format(value)),
    )
  }
  const every = Math.ceil(labels.length / Math.max(2, Math.floor((width - PAD.left - PAD.right) / 56)))
  labels.forEach((text, i) => {
    if (i % every === 0) svg.append(s('text', { x: x(i), y: height - 6, 'text-anchor': 'middle' }, text))
  })
}

function drawLine(svg, line, { x, y, step }) {
  const { values, open, color } = line
  const dots = step && values.length <= 12
  let path = ''
  values.forEach((value, i) => {
    if (value == null || i === open) return
    const joined = path && values[i - 1] != null
    path += joined && step ? `H${x(i)}V${y(value)}` : `${joined ? 'L' : 'M'}${x(i)},${y(value)}`
  })
  svg.append(s('path', { class: 'line', d: path, stroke: color }))
  values.forEach((value, i) => {
    if (value == null) return
    const alone = values[i - 1] == null && values[i + 1] == null
    if (i === open) svg.append(s('circle', { class: 'open', cx: x(i), cy: y(value), r: 4.5, stroke: color }))
    else if (dots || alone) svg.append(s('circle', { class: 'dot', cx: x(i), cy: y(value), r: 4.5, fill: color }))
  })
}

// A vertical guide and a box with every line's value, at the place nearest the pointer.
function addTip(svg, { labels, series, x, width, height, exact }) {
  const guide = s('line', { class: 'guide', y1: PAD.top, y2: height - PAD.bottom, visibility: 'hidden' })
  const tip = h('div', { class: 'tip', hidden: true })
  const row = (line, i) => h('div', {}, h('i', { color: line.color }), line.name,
    h('span', {}, line.values[i] == null ? '–' : exact(line.values[i]) + (i === line.open ? ' so far' : '')))
  svg.append(guide)
  svg.addEventListener('pointermove', (event) => {
    const at = event.clientX - svg.getBoundingClientRect().left
    const nearest = Math.round(((at - PAD.left) / (width - PAD.left - PAD.right)) * (labels.length - 1))
    const i = Math.max(0, Math.min(labels.length - 1, nearest))
    guide.setAttribute('x1', x(i))
    guide.setAttribute('x2', x(i))
    guide.setAttribute('visibility', 'visible')
    tip.replaceChildren(h('b', {}, labels[i]), ...series.map((line) => row(line, i)))
    tip.hidden = false
    tip.style.left = `${x(i) > width / 2 ? x(i) - tip.offsetWidth - 12 : x(i) + 12}px`
  })
  svg.addEventListener('pointerleave', () => {
    tip.hidden = true
    guide.setAttribute('visibility', 'hidden')
  })
  return tip
}

// series: [{ name, color, values, open }]. `open` is the place of an unfinished month, drawn as a hollow dot.
export function lineChart({
  labels, series, label, height = 250, format = (v) => short.format(v), exact = format, fromZero = true, step = false,
}) {
  const chart = responsive('chart', (width) => {
    const [low, high] = axisRange(series.flatMap((line) => line.values.filter((v) => v != null)), fromZero)
    const inner = { width: width - PAD.left - PAD.right, height: height - PAD.top - PAD.bottom }
    const x = (i) => PAD.left + (labels.length === 1 ? inner.width / 2 : (i / (labels.length - 1)) * inner.width)
    const y = (v) => PAD.top + inner.height - ((v - low) / (high - low)) * inner.height
    const svg = s('svg', { width, height, role: 'img', 'aria-label': label })
    drawAxes(svg, { labels, x, y, low, high, width, height, format })
    series.forEach((line) => drawLine(svg, line, { x, y, step }))
    return [svg, addTip(svg, { labels, series, x, width, height, exact })]
  })
  return h('div', {}, series.length > 1 && legend(series), chart)
}

// Bars either side of zero. rows: [{ name, value, text, title, onclick }]
export function growthBars(rows) {
  const most = Math.max(...rows.map((row) => Math.abs(row.value ?? 0)), 0.01)
  return h('div', { class: 'growth' }, rows.map((row) => {
    const bar = h('i', { class: row.value < 0 ? 'fall' : 'rise' })
    bar.style.width = `${(Math.abs(row.value ?? 0) / most) * 50}%`
    return h('button', { type: 'button', title: row.title, onclick: row.onclick },
      h('span', { class: 'name' }, row.name), h('span', { class: 'track' }, bar), h('span', { class: 'num' }, row.text))
  }))
}

// rows: [{ name, value, text, title }]
export function rankedBars(rows) {
  const most = Math.max(...rows.map((row) => row.value), 1)
  return h('div', { class: 'ranked' }, rows.map((row) => {
    const bar = h('i', {})
    bar.style.width = `${(row.value / most) * 100}%`
    return h('div', { title: row.title }, h('span', { class: 'name' }, row.name),
      h('span', { class: 'track' }, bar), h('span', { class: 'num' }, row.text))
  }))
}

export function sparkline(values, width = 96, height = 26) {
  const known = values.filter((v) => v != null)
  const svg = s('svg', { class: 'spark', width, height, 'aria-hidden': 'true' })
  if (known.length < 2) return svg
  const low = Math.min(...known)
  const spread = Math.max(...known) - low || 1
  const point = (v, i) => [3 + (i / (values.length - 1)) * (width - 8), height - 4 - ((v - low) / spread) * (height - 8)]
  let path = ''
  values.forEach((v, i) => {
    if (v != null) path += `${path && values[i - 1] != null ? 'L' : 'M'}${point(v, i)}`
  })
  svg.append(s('path', { d: path }))
  if (values.at(-1) != null) {
    const [cx, cy] = point(values.at(-1), values.length - 1)
    svg.append(s('circle', { cx, cy, r: 2.5 }))
  }
  return svg
}
