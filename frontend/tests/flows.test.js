import test, { after } from 'node:test'
import assert from 'node:assert/strict'
import { JSDOM } from 'jsdom'
import React from 'react'
import { createServer } from 'vite'

const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://localhost:5173/#/' })
for (const key of ['window', 'document', 'navigator', 'localStorage', 'sessionStorage', 'HTMLElement', 'Event', 'MutationObserver']) {
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true, writable: true })
}
window.scrollTo = () => {}
window.confirm = () => true
window.HTMLElement.prototype.scrollIntoView = () => {}
globalThis.IS_REACT_ACT_ENVIRONMENT = true
const { render, fireEvent, screen, waitFor, cleanup, within } = await import('@testing-library/react')
const vite = await createServer({ server: { middlewareMode: true }, appType: 'custom' })
const { Routes } = await vite.ssrLoadModule('/src/main.jsx')
const { Store } = await vite.ssrLoadModule('/src/store.jsx')
after(async () => { cleanup(); await vite.close(); dom.window.close() })

test('account, discovery, cart, checkout, tracking, profile and Genie flows', async () => {
  const restaurant = { id: 'R1', name: 'Test Kitchen', city: 'Hyderabad', cuisine: 'Indian',
    rating: '4.5', price_band: 2, is_open: true, open_hours: '10:00-23:00' }
  const dish = { id: 'D1', name: 'Paneer Bowl', veg_type: 'veg', jain_friendly: true,
    allergens: [], price: '1200', available: true }
  const profile = { city: 'Hyderabad', diet: 'veg', allergens: [], default_budget: '500' }
  const user = { id: 1, email: 'student@example.invalid', profile, addresses: [
    { id: 1, address: 'Test address', city: 'Hyderabad', lat: '17.4', lng: '78.5' },
    { id: 2, address: 'Second address', city: 'Hyderabad', lat: null, lng: null }] }
  Object.defineProperty(navigator, 'geolocation', { configurable: true, value: {
    getCurrentPosition: success => success({ coords: { latitude: 17.41, longitude: 78.51 } }),
  } })
  let quantity = 0, version = 0, placed = 0, cancelled = false
  const calls = []
  const cart = () => ({ id: 1, version, restaurant_id: quantity ? 'R1' : null,
    items: quantity ? [{ dish_id: 'D1', name: dish.name, quantity, unit_price: '1200', line_total: String(1200 * quantity) }] : [],
    subtotal: String(1200 * quantity) })
  const order = () => ({ id: 42, status: cancelled ? 'CANCELLED' : 'PLACED', items: [
    { dish_id: 'D1', name: dish.name, quantity: 2, unit_price: '1200', line_total: '2400' }],
    subtotal: '2400', delivery_fee: '30', total: '2430', eta_minutes: 30, delivery_address: 'Test address' })
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (url, options) => {
    const path = new URL(url).pathname
    const body = options.body ? JSON.parse(options.body) : null
    calls.push({ path, method: options.method, body })
    let result
    if (path === '/api/auth/signup' || path === '/api/auth/login') result = { token: 'test-session' }
    else if (path === '/api/auth/me') result = user
    else if (path === '/api/restaurants') result = [restaurant]
    else if (path === '/api/restaurants/R1') result = restaurant
    else if (path === '/api/restaurants/R1/menu') result = [dish]
    else if (path === '/api/cart') result = cart()
    else if (path === '/api/cart/items' && options.method === 'POST') { quantity += body.quantity; version++; result = cart() }
    else if (path === '/api/cart/items/D1') { quantity = options.method === 'DELETE' ? 0 : body.quantity; version++; result = cart() }
    else if (path === '/api/orders/preview') result = { confirmation_id: 'quote', expires_at: new Date(Date.now() + 300000).toISOString(),
      requires_high_value_confirmation: true, delivery_address: 'Test address',
      cart: { ...cart(), delivery_fee: '30', total: '2430', eta_minutes: 30 } }
    else if (path === '/api/orders' && options.method === 'POST') {
      assert.equal(body.confirmed, true); assert.equal(body.high_value_confirmed, true)
      placed++; quantity = 0; version++; result = order()
    } else if (path === '/api/orders/42/cancel') { cancelled = true; result = order() }
    else if (path === '/api/orders/42') result = order()
    else if (path === '/api/profile' && options.method === 'PATCH') { Object.assign(profile, body); result = profile }
    else if (['/api/profile/addresses/1', '/api/profile/addresses/2'].includes(path) && options.method === 'PUT') {
      const address = user.addresses.find(a => String(a.id) === path.split('/').at(-1))
      Object.assign(address, body); result = address
    }
    else if (path === '/api/genie/chat' || path === '/api/genie/chat/stream') result = { conversation_id: '11111111-1111-1111-1111-111111111111',
      message: 'Your cart is empty.', tool_activity: [], confirmation_stage: null }
    else if (path === '/api/genie/reset') result = { ok: true }
    else throw new Error('Unexpected test request: ' + path)
    return new Response(JSON.stringify(result), { status: 200 })
  }
  try {
    render(React.createElement(Store, null, React.createElement(Routes)))
    await screen.findByText('Test Kitchen')
    fireEvent.click(screen.getByRole('button', { name: 'Filters' }))
    fireEvent.change(screen.getByLabelText('Min. rating'), { target: { value: '4' } })
    await waitFor(() => assert(calls.some(c => c.path === '/api/restaurants')))
    fireEvent.click(screen.getByRole('link', { name: 'Sign in' }))
    await screen.findByText('Welcome back')
    fireEvent.click(screen.getByText('Create an account'))
    await screen.findByText('Join the table')
    fireEvent.change(screen.getByLabelText('Email address'), { target: { value: user.email } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'test-password' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }))
    await screen.findByText('Test Kitchen')
    fireEvent.click(screen.getByText('Test Kitchen'))
    await screen.findByText('Paneer Bowl')
    fireEvent.click(screen.getByRole('button', { name: 'Increase quantity' }))
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    await waitFor(() => assert.equal(quantity, 2))
    fireEvent.click(await screen.findByRole('link', { name: /Cart, 2 items/ }))
    await screen.findByText('Order summary')
    const picker = screen.getByLabelText('Delivery address')
    fireEvent.change(picker, { target: { value: '2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Use current location for this address' }))
    await waitFor(() => assert.equal(user.addresses[1].lat, 17.41))
    await waitFor(() => assert.equal(picker.disabled, false))
    fireEvent.change(picker, { target: { value: '1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Decrease quantity' }))
    await waitFor(() => assert.equal(quantity, 1))
    fireEvent.click(screen.getByRole('button', { name: 'Increase quantity' }))
    await waitFor(() => assert.equal(quantity, 2))
    fireEvent.click(screen.getByRole('button', { name: 'Remove Paneer Bowl' }))
    await screen.findByText('Your cart is empty')
    fireEvent.click(screen.getByRole('link', { name: 'Explore restaurants' }))
    await screen.findByText('Test Kitchen')
    fireEvent.click(screen.getByText('Test Kitchen'))
    await screen.findByText('Paneer Bowl')
    fireEvent.click(screen.getByRole('button', { name: 'Increase quantity' }))
    fireEvent.click(screen.getByRole('button', { name: 'Add' }))
    fireEvent.click(await screen.findByRole('link', { name: /Cart, 2 items/ }))
    await screen.findByText('Order summary')
    const review = screen.getByRole('button', { name: 'Review order' })
    await waitFor(() => assert.equal(review.disabled, false))
    fireEvent.click(review)
    await screen.findByText('Review your order')
    const place = await screen.findByRole('button', { name: 'Place confirmed order' })
    assert.equal(place.disabled, true)
    fireEvent.click(screen.getByLabelText('I confirm this order and total.'))
    assert.equal(place.disabled, true)
    assert.equal(placed, 0)
    fireEvent.click(screen.getByLabelText('I additionally confirm the total exceeds ₹2,000.'))
    await waitFor(() => assert.equal(place.disabled, false))
    fireEvent.click(place)
    await screen.findByText('Order #42')
    assert.equal(placed, 1)
    fireEvent.click(screen.getByRole('button', { name: 'Cancel order' }))
    await screen.findByText('CANCELLED')
    fireEvent.click(screen.getByRole('link', { name: 'Profile' }))
    await screen.findByText('Your profile')
    fireEvent.change(screen.getAllByLabelText('City', { exact: true })[0], { target: { value: 'Pune' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save preferences' }))
    await waitFor(() => assert.equal(profile.city, 'Pune'))
    fireEvent.click(screen.getAllByRole('button', { name: 'Edit' })[0])
    fireEvent.change(screen.getByLabelText('Street address'), { target: { value: 'Updated address' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save address' }))
    await screen.findByText('Updated address')
    fireEvent.click(screen.getByRole('button', { name: 'Ask Genie' }))
    const dialog = await screen.findByRole('dialog', { name: 'Genie assistant' })
    fireEvent.change(within(dialog).getByLabelText('Message Genie'), { target: { value: 'Show my cart' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Send message' }))
    await within(dialog).findByText('Your cart is empty.')
    fireEvent.change(within(dialog).getByLabelText('Message Genie'), { target: { value: 'And my total?' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Send message' }))
    await waitFor(() => assert.equal(calls.filter(c => c.path.startsWith('/api/genie/chat')).length, 2))
    assert.equal(calls.filter(c => c.path.startsWith('/api/genie/chat'))[1].body.conversation_id, '11111111-1111-1111-1111-111111111111')
    const reset = within(dialog).getByRole('button', { name: 'Reset conversation' })
    await waitFor(() => assert.equal(reset.disabled, false))
    fireEvent.click(reset)
    await within(dialog).findByRole('heading', { level: 3 })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Close Genie' }))
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    await screen.findByRole('link', { name: 'Sign in' })
    fireEvent.click(screen.getByRole('link', { name: 'Sign in' }))
    await screen.findByText('Welcome back')
    fireEvent.change(screen.getByLabelText('Email address'), { target: { value: user.email } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'test-password' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    await screen.findByRole('link', { name: 'Profile' })
    assert(calls.some(c => c.path === '/api/auth/login'))
    assert(calls.some(c => c.path === '/api/genie/reset'))
  } finally { cleanup(); globalThis.fetch = originalFetch }
})
