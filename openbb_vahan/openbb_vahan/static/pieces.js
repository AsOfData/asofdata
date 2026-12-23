import { change, h } from './dom.js'
import { feed } from './feed.js'
import { monthName, number, time } from './logic.js'

// Parts shared by the workbench and the detail pages.
export async function get(path, params = {}) {
  const reply = await fetch(`/api/${path}?${new URLSearchParams({ ...(feed && { feed: feed.id }), ...params })}`)
  const body = await reply.json().catch(() => ({}))
  if (!reply.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `the server answered ${reply.status}`)
  return body
}

export const tile = (label, value, ...more) => h('div', { class: 'tile' }, h('small', {}, label), h('strong', {}, value), ...more)
export const panel = (title, ...content) => h('section', { class: 'panel' }, h('h2', {}, title), ...content)
export const note = (...text) => h('p', { class: 'note' }, ...text)
export const empty = (text) => h('p', { class: 'empty' }, text)
export const checkBadge = () => h('span', { class: 'badge warn', title: 'Not every source name behind this company is fully checked' }, '! match to check')
export const heading = (title, sub, ...side) => h('div', { class: 'title' }, h('div', {}, h('h1', {}, title), h('div', { class: 'sub' }, sub)), ...side)

export const table = (columns, rows) => h('div', { class: 'scroll' }, h('table', {},
  h('thead', {}, h('tr', {}, columns.map(([label, kind]) => h('th', { class: kind }, label)))), h('tbody', {}, rows)))

export const options = (choices, picked, onpick) => Object.entries(choices).map(([key, label]) =>
  h('button', { type: 'button', 'aria-pressed': String(key === String(picked)), onclick: () => onpick(key) }, label))
export const choices = (all, picked, onpick) => h('div', { class: 'segment', role: 'group' }, options(all, picked, onpick))

export { change }

// When we knew a number, the fingerprint of its original file, and a button that checks the file again.
export function proof(month) {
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
  return h('div', {},
    h('dl', { class: 'proof' },
      h('dt', {}, 'Number'), h('dd', {}, h('b', {}, number(month.value)), ` for ${monthName(month.month)}`, month.complete ? '' : ' so far; the month was not over'),
      h('dt', {}, 'We knew it at'), h('dd', {}, time(snapshot.known_at)),
      h('dt', {}, 'Original file'), h('dd', {}, h('code', {}, snapshot.sha256))),
    h('button', { type: 'button', onclick: verify }, 'Verify this number’s file'), result)
}
