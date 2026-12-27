import test, { after, beforeEach } from 'node:test'
import assert from 'node:assert/strict'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'
import { request, query, money, session, ApiError } from '../src/api.js'
import { canPlaceOrder } from '../src/checkout.js'

const storage = new Map()
globalThis.sessionStorage = {
  getItem: key => storage.get(key) ?? null,
  setItem: (key, value) => storage.set(key, value),
  removeItem: key => storage.delete(key),
}
let events = []
globalThis.window = { dispatchEvent: event => events.push(event.type) }
const vite = await createServer({ server: { middlewareMode: true }, appType: 'custom' })
after(() => vite.close())
beforeEach(() => { storage.clear(); events = [] })

test('query preserves zero and omits empty values', () => {
  assert.equal(query({ city: 'New Delhi', budget: 0, empty: '', none: null }), 'city=New+Delhi&budget=0')
  assert.match(money(1250), /1,250/)
})
test('requests send the current session and JSON body', async () => {
  session.set('test-session')
  const original = globalThis.fetch
  globalThis.fetch = async (url, options) => {
    assert.match(url, /\/api\/cart\/items$/)
    assert.equal(options.headers.Authorization, 'Bearer test-session')
    assert.deepEqual(JSON.parse(options.body), { dish_id: 'D1', quantity: 2 })
    return new Response(JSON.stringify({ items: [] }), { status: 200 })
  }
  try { assert.deepEqual(await request('/api/cart/items', { method: 'POST', body: { dish_id: 'D1', quantity: 2 } }), { items: [] }) }
  finally { globalThis.fetch = original }
})
test('request errors are readable and expired sessions return to sign-in', async () => {
  const original = globalThis.fetch
  session.set('expired')
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: 'Session expired' }), { status: 401 })
  try {
    await assert.rejects(request('/api/cart'), err => err instanceof ApiError && err.status === 401)
    assert.equal(session.get(), null)
    assert.deepEqual(events, ['twiggy:unauthorized'])
  } finally { globalThis.fetch = original }
})
test('connection failure is reported without a successful response', async () => {
  const original = globalThis.fetch
  globalThis.fetch = async () => { throw new TypeError('offline') }
  try { await assert.rejects(request('/api/restaurants'), err => err.status === 0 && /Cannot reach/.test(err.message)) }
  finally { globalThis.fetch = original }
})

test('validation errors identify the field without echoing submitted values', async () => {
  const original = globalThis.fetch
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: [
    { loc: ['body', 'lat'], msg: 'Input should be less than or equal to 90', input: 'private value' },
  ] }), { status: 422 })
  try { await assert.rejects(request('/api/profile/addresses'), err => /lat: Input should/.test(err.message) && !err.message.includes('private value')) }
  finally { globalThis.fetch = original }
})
test('checkout requires a current quote and both confirmations for high totals', () => {
  const now = Date.now()
  const quote = { confirmation_id: 'quote', expires_at: new Date(now + 60000).toISOString(), requires_high_value_confirmation: true }
  assert.equal(canPlaceOrder(quote, false, false, false, now), false)
  assert.equal(canPlaceOrder(quote, true, false, false, now), false)
  assert.equal(canPlaceOrder(quote, true, true, false, now), true)
  assert.equal(canPlaceOrder(quote, true, true, true, now), false)
  assert.equal(canPlaceOrder(quote, true, true, false, now + 60000), false)
  assert.equal(canPlaceOrder(null, true, true), false)
})
test('restaurant cards and quantity controls render from API values', async () => {
  const { RestaurantCard } = await vite.ssrLoadModule('/src/components.jsx')
  const { Quantity } = await vite.ssrLoadModule('/src/commerce.jsx')
  const html = renderToStaticMarkup(React.createElement(RestaurantCard, { restaurant: {
    id: 'R1', name: 'Test Kitchen', cuisine: 'Indian', city: 'Hyderabad',
    rating: '4.5', is_open: false, price_band: 2, eta_minutes: 25,
  } }))
  assert.match(html, /Test Kitchen/)
  assert.match(html, /Closed/)
  assert.match(html, /25 min/)
  assert.match(html, /restaurant\/R1/)
  const quantity = renderToStaticMarkup(React.createElement(Quantity, { value: 1, onChange: () => {} }))
  assert.match(quantity, /disabled/)
})

test('time-of-day Genie suggestions adapt to hour', async () => {
  const { timeSuggestions } = await vite.ssrLoadModule('/src/genie.jsx')
  assert.match(timeSuggestions(8).title, /breakfast/i)
  assert.match(timeSuggestions(13).title, /lunch/i)
  assert.match(timeSuggestions(18).title, /snack/i)
  assert.match(timeSuggestions(21).title, /dinner/i)
  assert.match(timeSuggestions(2).title, /late-night/i)
})

test('voice transcript helper ignores interim entries and deduplicates repeated results', async () => {
  const { extractFinalTranscript } = await vite.ssrLoadModule('/src/genie.jsx')
  const make = (text, isFinal = true) => Object.assign([{ transcript: text }], { isFinal })
  assert.equal(extractFinalTranscript([
    make('order', false),
    make('order', true),
    make('order', true),
    make('order chicken', true),
    make('order chicken biryani', true),
  ]), 'order chicken biryani')
  assert.equal(extractFinalTranscript([
    make('order chicken biryani', true),
    make('no peanuts', true),
  ]), 'order chicken biryani no peanuts')
  assert.equal(extractFinalTranscript([make('still listening', false)]), '')
})
