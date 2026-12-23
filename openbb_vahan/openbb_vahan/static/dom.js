import { signed } from './logic.js'

// Small helpers. Text always goes in as text, never as HTML, because names come from an outside site.
const SVG = 'http://www.w3.org/2000/svg'

function fill(node, attributes, children) {
  for (const [key, value] of Object.entries(attributes || {})) {
    if (value == null || value === false) continue
    if (key.startsWith('on')) node.addEventListener(key.slice(2), value)
    else if (key === 'color') node.style.background = value
    else node.setAttribute(key, value === true ? '' : value)
  }
  node.append(...children.flat(Infinity).filter((child) => child != null && child !== false))
  return node
}

export const h = (tag, attributes, ...children) => fill(document.createElement(tag), attributes, children)
export const s = (tag, attributes, ...children) => fill(document.createElementNS(SVG, tag), attributes, children)

// A change with its direction, never by colour alone.
export function change(value) {
  if (value == null) return h('span', { class: 'delta' }, '–')
  const way = value > 0 ? 'up' : value < 0 ? 'down' : ''
  return h('span', { class: `delta ${way}` }, `${{ up: '▲ ', down: '▼ ' }[way] || ''}${signed(value)}`)
}
