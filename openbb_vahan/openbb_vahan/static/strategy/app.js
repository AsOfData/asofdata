import { open, render } from './pages.js'

const app = document.getElementById('app')
const message = document.getElementById('message')
let state = open(location.hash)
let hiding

function draw() {
  const focused = document.activeElement?.id
  app.innerHTML = render(state) // our own made-up text only, and no inline scripts can run here
  if (focused) document.getElementById(focused)?.focus()
}

function say(text) {
  message.textContent = text
  message.hidden = false
  clearTimeout(hiding)
  hiding = setTimeout(() => { message.hidden = true }, 3000)
}

const choose = (form) => {
  state = { ...state, filters: Object.fromEntries(new FormData(form)) }
  draw()
}

app.addEventListener('click', ({ target }) => {
  const button = target.closest('button')
  if (button?.dataset.range) {
    state = { ...state, range: button.dataset.range }
    draw()
  } else if (button?.dataset.action) say(`${button.dataset.action}: this is sample data, so nothing happens.`)
})
app.addEventListener('change', ({ target }) => { if (target.form?.dataset.apply === 'now') choose(target.form) })
app.addEventListener('submit', (event) => {
  event.preventDefault()
  choose(event.target)
})
window.addEventListener('hashchange', () => {
  state = open(location.hash)
  draw()
  window.scrollTo(0, 0)
})
draw()
