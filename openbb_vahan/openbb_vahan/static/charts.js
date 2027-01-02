import { h, s } from './dom.js'
import { axisRange, strength, treemap } from './logic.js'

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

function drawAxes(svg, { labels, x, y, low, high, width, height, format, room }) {
  for (let i = 0; i <= 4; i += 1) {
    const value = low + ((high - low) * i) / 4
    svg.append(
      s('line', { class: i ? 'grid' : 'axis', x1: PAD.left, x2: width - PAD.right, y1: y(value), y2: y(value) }),
      s('text', { x: PAD.left - 8, y: y(value) + 4, 'text-anchor': 'end' }, format(value)),
    )
  }
  const every = Math.ceil(labels.length / Math.max(2, Math.floor((width - PAD.left - PAD.right) / room)))
  labels.forEach((text, i) => {
    if (i % every === 0) svg.append(s('text', { x: x(i), y: height - 6, 'text-anchor': 'middle' }, text))
  })
}

function drawLine(svg, line, { x, y, step, floor }) {
  const { values, open, color } = line
  const dots = step && values.length <= 12
  let path = ''
  values.forEach((value, i) => {
    if (value == null || i === open) return
    const joined = path && values[i - 1] != null
    path += joined && step ? `H${x(i)}V${y(value)}` : `${joined ? 'L' : 'M'}${x(i)},${y(value)}`
  })
  const drawn = values.flatMap((value, i) => (value == null || i === open ? [] : [i]))
  if (line.area && drawn.length > 1 && drawn.at(-1) - drawn[0] === drawn.length - 1) {
    svg.append(s('path', { class: 'area', d: `${path}L${x(drawn.at(-1))},${floor}L${x(drawn[0])},${floor}Z`, fill: color }))
  }
  svg.append(s('path', { class: 'line', d: path, stroke: color }))
  values.forEach((value, i) => {
    if (value == null) return
    const alone = values[i - 1] == null && values[i + 1] == null
    if (i === open) svg.append(s('circle', { class: 'open', cx: x(i), cy: y(value), r: 4.5, stroke: color }))
    else if (dots || alone) svg.append(s('circle', { class: 'dot', cx: x(i), cy: y(value), r: 4.5, fill: color }))
  })
}

// Lights up one month in every chart that shows the year by month.
const light = (i) => document.querySelectorAll('[data-m]').forEach((node) => node.classList.toggle('lit', node.dataset.m === String(i)))

// The chosen months shaded, and named moments such as a festival marked.
function drawMarks(svg, { picked, marks, x, width, height }) {
  const half = (x(1) - x(0)) / 2
  for (const i of picked) {
    const [from, to] = [Math.max(PAD.left, x(i) - half), Math.min(width - PAD.right, x(i) + half)]
    svg.append(s('rect', { class: 'chosen', x: from, y: PAD.top, width: to - from, height: height - PAD.top - PAD.bottom }))
  }
  const byMonth = [...marks].sort((a, b) => a.at - b.at)
  for (const [i, { at, text }] of byMonth.entries()) {
    const side = marks.length < 2 ? 'middle' : i ? 'start' : 'end' // apart, so neighbours never overlap
    svg.append(s('line', { class: 'mark', x1: x(at), x2: x(at), y1: PAD.top, y2: height - PAD.bottom }), s('text', { class: 'mark-text', x: x(at), y: PAD.top - 3, 'text-anchor': side }, text))
  }
}

// A vertical guide and a box with every line's value, at the place nearest the pointer.
function addTip(svg, { labels, series, x, width, height, exact, onpick }) {
  const guide = s('line', { class: 'guide', y1: PAD.top, y2: height - PAD.bottom, visibility: 'hidden' })
  const tip = h('div', { class: 'tip', hidden: true })
  const row = (line, i) => h('div', {}, h('i', { color: line.color }), line.name,
    h('span', {}, line.values[i] == null ? '–' : exact(line.values[i]) + (i === line.open ? ' so far' : '')))
  svg.append(guide)
  const nearest = (event) => {
    const at = event.clientX - svg.getBoundingClientRect().left
    const i = Math.round(((at - PAD.left) / (width - PAD.left - PAD.right)) * (labels.length - 1))
    return Math.max(0, Math.min(labels.length - 1, i))
  }
  if (onpick) svg.addEventListener('click', (event) => onpick(nearest(event)))
  svg.addEventListener('pointermove', (event) => {
    const i = nearest(event)
    if (onpick) light(i)
    guide.setAttribute('x1', x(i))
    guide.setAttribute('x2', x(i))
    guide.setAttribute('visibility', 'visible')
    tip.replaceChildren(h('b', {}, labels[i]), ...series.map((line) => row(line, i)))
    tip.hidden = false
    tip.style.left = `${x(i) > width / 2 ? x(i) - tip.offsetWidth - 12 : x(i) + 12}px`
  })
  svg.addEventListener('pointerleave', () => {
    tip.hidden = true
    if (onpick) light(null)
    guide.setAttribute('visibility', 'hidden')
  })
  return tip
}

// series: [{ name, color, values, open }]. `open` is the place of an unfinished month, drawn as a hollow dot.
export function lineChart({
  labels, series, label, height = 250, format = (v) => short.format(v), exact = format, fromZero = true, step = false, named = true,
  picked = [], marks = [], onpick = null, room = 56, // pixels for each label below
}) {
  const chart = responsive('chart', (width) => {
    const [low, high] = axisRange(series.flatMap((line) => line.values.filter((v) => v != null)), fromZero)
    const inner = { width: width - PAD.left - PAD.right, height: height - PAD.top - PAD.bottom }
    const x = (i) => PAD.left + (labels.length === 1 ? inner.width / 2 : (i / (labels.length - 1)) * inner.width)
    const y = (v) => PAD.top + inner.height - ((v - low) / (high - low)) * inner.height
    const svg = s('svg', { width, height, role: 'img', 'aria-label': label, class: onpick && 'pickable' })
    if (labels.length > 1) drawMarks(svg, { picked, marks, x, width, height })
    drawAxes(svg, { labels, x, y, low, high, width, height, format, room })
    series.forEach((line) => drawLine(svg, line, { x, y, step, floor: height - PAD.bottom }))
    return [svg, addTip(svg, { labels, series, x, width, height, exact, onpick })]
  })
  return h('div', {}, named && series.length > 1 && legend(series), chart)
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
    return h(row.onclick ? 'button' : 'div', { type: row.onclick && 'button', title: row.title, onclick: row.onclick }, h('span', { class: 'name' }, row.name),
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

// ---- Workbench ----------------------------------------------------------------------------------

const FULL_COLOR = 0.4 // growth of 40% or more gets the strongest colour

function tint(node, growth) {
  const power = strength(growth, FULL_COLOR)
  node.style.background = `color-mix(in srgb, var(${power < 0 ? '--fall' : '--rise'}) ${Math.round(12 + Math.abs(power) * 48)}%, var(--surface))`
  if (growth == null) node.style.background = 'var(--raised)'
  return node
}

// Small bars under the main chart, in line with its months.
export function growthStrip(labels, values) {
  const height = 74
  return responsive('chart strip', (width) => {
    const most = Math.max(...values.map((v) => Math.abs(v ?? 0)), 0.05)
    const slot = (width - PAD.left - PAD.right) / (labels.length - 1)
    const bar = Math.min(26, slot * 0.6)
    const middle = height / 2
    const svg = s('svg', { width, height, role: 'img', 'aria-label': 'Growth on last year by month' }, s('line', { class: 'axis', x1: PAD.left - bar / 2, x2: width - PAD.right + bar / 2, y1: middle, y2: middle }))
    values.forEach((value, i) => {
      if (value == null) return
      const tall = Math.max(1, (Math.abs(value) / most) * (middle - 14))
      const x = PAD.left + i * slot
      svg.append(s('rect', { 'data-m': i, class: value < 0 ? 'fall' : 'rise', x: x - bar / 2, y: value < 0 ? middle : middle - tall, width: bar, height: tall, rx: 2 }),
        s('text', { x, y: value < 0 ? middle + tall + 11 : middle - tall - 4, 'text-anchor': 'middle' }, `${value > 0 ? '+' : ''}${Math.round(value * 100)}%`))
    })
    return [svg]
  })
}

// items: [{ name, label, value, growth, text, title, picked }]. `label` is what to show, if that is not the name
export function marketMap(items, onpick, height = 330) {
  return responsive('map-box', (width) => {
    const tiles = treemap(items, width, height).map((tile) => {
      const label = tile.label ?? tile.name
      const roomy = tile.height > 40 && tile.width > 16 + label.length * 8
      const node = tint(h('button', { type: 'button', title: `${tile.title} (${tile.text})`, 'aria-label': `${tile.title} (${tile.text})`, class: `${roomy ? '' : 'tiny'} ${tile.picked ? 'picked' : ''}`, onclick: () => onpick(tile.name) },
        roomy && [h('b', {}, label), h('span', {}, tile.text)]), tile.growth)
      Object.assign(node.style, { left: `${tile.x}px`, top: `${tile.y}px`, width: `${tile.width - 2}px`, height: `${tile.height - 2}px` })
      node.style.fontSize = `${Math.max(11, Math.min(20, Math.sqrt(tile.width * tile.height) / 13))}px`
      return node
    })
    const field = h('div', { class: 'map' }, tiles)
    field.style.height = `${height}px`
    return [field]
  })
}

// rows: [{ name, label, title, values }], one value for each label. Every cell also prints its number.
export function heatmap(labels, rows, { symbol, picked, onpick, oncell }) {
  const mark = (i) => (picked.includes(i) ? 'chosen' : '')
  const cells = (row) => row.values.map((value, i) => tint(h('td', {
    'data-m': i, class: mark(i), onpointerenter: () => light(i), onclick: value != null && ((event) => { event.stopPropagation(); oncell(row.name, i) }),
  }, value == null ? '' : `${value > 0 ? '+' : ''}${Math.round(value * 100)}`), value))
  return h('div', { class: 'scroll', onpointerleave: () => light(null) }, h('table', { class: 'heatmap' },
    h('thead', {}, h('tr', {}, h('th', {}), labels.map((text, i) => h('th', { 'data-m': i, class: mark(i) }, text)))),
    h('tbody', {}, rows.map((row) => h('tr', { class: `link ${row.name === symbol ? 'picked' : ''}`, onclick: () => onpick(row.name) },
      h('td', {}, h('button', { type: 'button', class: 'linkish', title: row.title }, row.label ?? row.name)), cells(row))))))
}
