import { open, render } from './pages.js'

const LOOK_AGAIN = 60_000

const app = document.getElementById('app')
let state = open(location.hash)
let data = null
let drawn = ''

function draw() {
  const html = render(state, data) // everything from the files is escaped there
  if (html === drawn) return // so a table being read does not jump
  drawn = html
  const focused = document.activeElement?.getAttribute?.('href')
  app.innerHTML = html
  if (focused) app.querySelector(`a[href="${CSS.escape(focused)}"]`)?.focus()
}

async function load() {
  try {
    const reply = await fetch('../api/gold')
    if (!reply.ok) throw new Error(`error ${reply.status}`)
    data = await reply.json()
  } catch (error) {
    const reason = `The dashboard server did not answer (${error.message})`
    data = data?.dataset ? { ...data, problem: reason } : { failed: reason }
  }
  draw()
}

window.addEventListener('hashchange', () => {
  state = open(location.hash)
  draw()
  window.scrollTo(0, 0)
})
document.addEventListener('visibilitychange', () => { if (!document.hidden) load() })
setInterval(load, LOOK_AGAIN)
draw()
load()
