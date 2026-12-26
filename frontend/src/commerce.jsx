import React, { useEffect, useState } from 'react'
import { money, request } from './api'
import { ErrorBox, Loading, PageTitle, State } from './components'
import { go, useResource, useTwiggy } from './store'
import { foodImage, Icon } from './visuals'
import { canPlaceOrder } from './checkout'
import { currentCoordinates, hasCoordinates } from './location'

const dietName = type => ({ veg: 'Vegetarian', egg: 'Egg', nonveg: 'Non-vegetarian' }[type] || type)
export function RestaurantPage({ id }) {
  const { cartAction, cartBusy, toast } = useTwiggy()
  const restaurant = useResource(`/api/restaurants/${encodeURIComponent(id)}`)
  const menu = useResource(`/api/restaurants/${encodeURIComponent(id)}/menu`)
  const [quantities, setQuantities] = useState({})
  const [category, setCategory] = useState('all')
  if (restaurant.loading) return <main className="container page-space"><Loading/></main>
  if (restaurant.error) return <main className="container page-space"><ErrorBox error={restaurant.error} retry={restaurant.reload}/></main>
  const r = restaurant.data
  if (!r) return null
  const dishes = Array.isArray(menu.data) ? menu.data : []
  const types = [...new Set(dishes.map(d => d.veg_type))]
  async function add(dish) {
    const result = await cartAction('/api/cart/items', 'POST', { dish_id: dish.id, quantity: quantities[dish.id] || 1 })
    if (result) { toast('Added to your cart.'); setQuantities(q => ({ ...q, [dish.id]: 1 })) }
  }
  return <main className="container page-space">
    <a href="#/discover" className="back-link"><Icon name="back" size={17}/> Back to discovery</a>
    <section className="restaurant-banner"><img src={foodImage(r.cuisine + ' ' + r.name)} alt=""/>
      <div><div className="eyebrow"><span/> RESTAURANT</div><h1>{r.name}</h1>
        <p>{r.cuisine} · {r.city} · {r.open_hours}</p>
        <div className="banner-tags"><span><Icon name="star" size={15}/>{Number(r.rating).toFixed(1)}</span>
          <span>{r.is_open ? 'Open now' : 'Closed'}</span></div></div></section>
    <div className="section-heading"><div><div className="eyebrow"><span/> AVAILABLE DISHES</div><h2>Explore the menu</h2></div></div>
    <div className="tabs"><button className={category === 'all' ? 'active' : ''} onClick={() => setCategory('all')}>All dishes</button>
      {types.map(t => <button key={t} className={category === t ? 'active' : ''} onClick={() => setCategory(t)}>{dietName(t)}</button>)}</div>
    {menu.loading ? <Loading/> : menu.error ? <ErrorBox error={menu.error} retry={menu.reload}/> :
      !dishes.length ? <State title="No available dishes">This restaurant has no available menu items right now.</State> :
      <><p className="section-note">Food photography is illustrative.</p><div className="dish-grid">
        {dishes.filter(d => category === 'all' || d.veg_type === category).map(d => <article className="dish-card" key={d.id}>
          <img src={foodImage(d.name)} alt="" loading="lazy"/><div className="dish-content">
            <div className="diet-tag"><i className={d.veg_type === 'nonveg' ? 'nonveg' : ''}/>{dietName(d.veg_type)}
              {d.jain_friendly && ' · Jain friendly'}</div><h3>{d.name}</h3>
            <p className="muted">{d.allergens?.length ? `Allergens: ${d.allergens.join(', ')}` : 'No allergens listed'}</p>
            <div className="dish-bottom"><strong>{money(d.price)}</strong>
              {r.is_open && d.available ? <div className="inline-actions">
                <Quantity value={quantities[d.id] || 1} min={1} onChange={n => setQuantities(q => ({ ...q, [d.id]: n }))}/>
                <button className="small-primary" disabled={cartBusy} onClick={() => add(d)}>Add</button>
              </div> : <span className="muted">Ordering unavailable</span>}</div>
          </div></article>)}</div></>}
  </main>
}

export function Quantity({ value, onChange, min = 1, disabled = false }) {
  return <span className="quantity"><button type="button" aria-label="Decrease quantity" disabled={disabled || value <= min}
    onClick={() => onChange(value - 1)}><Icon name="minus" size={14}/></button><b>{value}</b>
    <button type="button" aria-label="Increase quantity" disabled={disabled || value >= 100}
      onClick={() => onChange(value + 1)}><Icon name="plus" size={14}/></button></span>
}

function useQuote(cart, addressId) {
  const [quote, setQuote] = useState(null)
  const [quoteKey, setQuoteKey] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [version, setVersion] = useState(0)
  const key = `${cart?.id}:${cart?.version}:${addressId}:${version}`
  useEffect(() => {
    setQuote(null); setError('')
    if (!cart?.items?.length || !addressId) { setLoading(false); return }
    const controller = new AbortController()
    setLoading(true)
    request('/api/orders/preview', { method: 'POST', body: { address_id: Number(addressId) }, signal: controller.signal })
      .then(data => {
        if (!data?.confirmation_id || !data?.cart?.items) throw new Error('Invalid order preview.')
        if (!controller.signal.aborted) { setQuote(data); setQuoteKey(key) }
      }).catch(err => { if (!controller.signal.aborted) setError(err.message) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [cart?.id, cart?.version, addressId, version])
  return { quote: quoteKey === key ? quote : null, error, loading, refresh: () => setVersion(v => v + 1) }
}
function Totals({ cart, quote }) {
  const values = quote?.cart || cart
  return <div className="totals"><div><span>Item subtotal</span><strong>{money(values?.subtotal || 0)}</strong></div>
    <div><span>Delivery charge</span><strong>{quote ? money(values.delivery_fee) : 'Select address'}</strong></div>
    <div className="total-line"><span>Total</span><strong>{quote ? money(values.total) : '—'}</strong></div>
    {quote && <p className="muted"><Icon name="clock" size={16}/> Estimated {values.eta_minutes} min</p>}</div>
}
function AddressPicker({ value, onChange, onLocation, locating, locationError }) {
  const { user } = useTwiggy()
  const selected = user.addresses.find(a => String(a.id) === String(value))
  return <div className="form-stack"><label>Delivery address<select value={value || ''} disabled={locating} onChange={e => onChange(e.target.value)}>
    <option value="">Select an address</option>{user.addresses
      .map(a => <option key={a.id} value={a.id}>{a.address}, {a.city}{hasCoordinates(a) ? '' : ' · location needed'}</option>)}</select></label>
    {selected && !hasCoordinates(selected) && <><p className="muted">Delivery needs a location for this address.</p>
      <button type="button" className="outline-button" disabled={locating} onClick={onLocation}>
        {locating ? 'Getting location…' : 'Use current location for this address'}</button>
      <small className="muted">Use this only when you are at the selected delivery address.</small></>}
    <ErrorBox error={locationError}/>
    <a className="text-link" href="#/profile">Manage addresses <Icon name="arrow" size={14}/></a></div>
}
export function CartPage({ checkout = false }) {
  const { cart, user, cartBusy, cartAction, refreshCart, refreshUser, rememberOrder, toast } = useTwiggy()
  const [addressId, setAddressId] = useState(() => String((user.addresses.find(hasCoordinates) || user.addresses[0])?.id || ''))
  const [locating, setLocating] = useState(false)
  const [locationError, setLocationError] = useState('')
  const selectedAddress = user.addresses.find(a => String(a.id) === addressId)
  const { quote, error, loading, refresh } = useQuote(cart, hasCoordinates(selectedAddress) ? addressId : '')
  async function setCurrentLocation() {
    if (!selectedAddress || locating) return
    setLocating(true); setLocationError('')
    try {
      const coords = await currentCoordinates()
      await request(`/api/profile/addresses/${selectedAddress.id}`, { method: 'PUT', body: {
        address: selectedAddress.address, city: selectedAddress.city, ...coords } })
      await refreshUser(); toast('Delivery location saved.')
    } catch (err) { setLocationError(err.message) } finally { setLocating(false) }
  }
  const [confirmed, setConfirmed] = useState(false)
  const [high, setHigh] = useState(false)
  const [placing, setPlacing] = useState(false)
  const [placeError, setPlaceError] = useState('')
  useEffect(() => { setConfirmed(false); setHigh(false) }, [quote?.confirmation_id])
  async function place() {
    if (!quote || !confirmed || placing || (quote.requires_high_value_confirmation && !high)) return
    if (new Date(quote.expires_at).getTime() <= Date.now()) {
      setPlaceError('Preview expired. Review the new total before confirming.'); refresh(); return
    }
    setPlacing(true); setPlaceError('')
    try {
      const order = await request('/api/orders', { method: 'POST', body: {
        confirmation_id: quote.confirmation_id, confirmed: true, high_value_confirmed: high } })
      if (!Number.isInteger(order?.id)) throw new Error('Unexpected order response. Check your order status before retrying.')
      rememberOrder(order.id); await refreshCart().catch(() => {})
      toast(`Order #${order.id} placed.`); go(`/orders/${order.id}`)
    } catch (err) {
      setPlaceError(err.status === 0 ? 'Placement status is unknown. Check your orders and cart before retrying.' : err.message)
      setConfirmed(false); setHigh(false); refresh()
    } finally { setPlacing(false) }
  }
  return <main className="container page-space"><PageTitle eyebrow={checkout ? 'ORDER REVIEW' : 'YOUR BASKET'}
    title={checkout ? 'Review your order' : 'Your cart'}>{checkout ? 'Check every detail before confirming.' : 'Your selected dishes, all in one place.'}</PageTitle>
    {!cart ? <Loading/> : !cart.items.length ? <State title="Your cart is empty"
      action={<a className="primary-button" href="#/discover">Explore restaurants <Icon name="arrow" size={16}/></a>}>
      Add a dish from a restaurant menu to get started.</State> :
      <div className="checkout-layout"><section className="panel form-stack">
        <h2>{checkout ? 'Order items' : 'Cart items'}</h2>
        {cart.items.map(item => <div className="cart-row" key={item.dish_id}>
          <div><h3>{item.name}</h3><p className="muted">{money(item.unit_price)} each</p></div>
          {checkout ? <span>× {item.quantity}</span> : <div className="inline-actions">
            <Quantity value={item.quantity} disabled={cartBusy} onChange={n => cartAction(
              `/api/cart/items/${encodeURIComponent(item.dish_id)}`, 'PATCH', { quantity: n })}/>
            <button className="icon-button" aria-label={`Remove ${item.name}`} disabled={cartBusy}
              onClick={() => cartAction(`/api/cart/items/${encodeURIComponent(item.dish_id)}`, 'DELETE')}><Icon name="trash" size={18}/></button>
          </div>}<strong>{money(item.line_total)}</strong>
        </div>)}
        <AddressPicker value={addressId} onChange={id => { setAddressId(id); setLocationError('') }}
          onLocation={setCurrentLocation} locating={locating} locationError={locationError}/>
      </section><aside className="panel form-stack"><h2>Order summary</h2>
        {loading ? <Loading label="Calculating delivery…"/> : <Totals cart={cart} quote={quote}/>}
        <ErrorBox error={error} retry={refresh}/><ErrorBox error={placeError}/>
        {checkout ? <>
          <label className="check-label"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/>
            I confirm this order and total.</label>
          {quote?.requires_high_value_confirmation && <label className="check-label"><input type="checkbox" checked={high}
            onChange={e => setHigh(e.target.checked)}/> I additionally confirm the total exceeds ₹2,000.</label>}
          <button className="primary-button" disabled={!canPlaceOrder(quote, confirmed, high, placing)}
            onClick={place}>{placing ? 'Placing order…' : 'Place confirmed order'} <Icon name="arrow" size={17}/></button>
          <a className="text-link" href="#/cart">Back to cart</a></> :
          <button className="primary-button" disabled={!quote || loading} onClick={() => go('/checkout')}>
            Review order <Icon name="arrow" size={17}/></button>}
      </aside></div>}
  </main>
}

const stages = ['PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED']
export function OrdersPage() {
  const { user } = useTwiggy()
  const [id, setId] = useState('')
  const recent = JSON.parse(sessionStorage.getItem(`twiggy.orders.${user.id}`) || '[]')
  return <main className="narrow page-space"><PageTitle eyebrow="ORDER TRACKING" title="Track an order">
    Enter an order number to see its latest status.</PageTitle><div className="panel form-stack">
      <form className="form-stack" onSubmit={e => { e.preventDefault(); if (Number(id) > 0) go(`/orders/${Number(id)}`) }}>
        <label>Order number<input type="number" min="1" step="1" required value={id} onChange={e => setId(e.target.value)}/></label>
        <button className="primary-button">Track order <Icon name="arrow" size={16}/></button></form>
      {!!recent.length && <><h3>Orders in this session</h3>{recent.map(n => <a key={n} className="text-link" href={`#/orders/${n}`}>Order #{n} <Icon name="chevron" size={16}/></a>)}</>}
    </div></main>
}
export function OrderPage({ id }) {
  const resource = useResource(`/api/orders/${encodeURIComponent(id)}`)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const { toast } = useTwiggy()
  useEffect(() => {
    const timer = setInterval(resource.reload, 15000)
    return () => clearInterval(timer)
  }, [])
  async function cancel() {
    if (!window.confirm('Cancel this order?')) return
    setBusy(true); setError('')
    try { await request(`/api/orders/${id}/cancel`, { method: 'POST' }); resource.reload(); toast('Order cancelled.') }
    catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  const order = resource.data
  return <main className="narrow page-space"><PageTitle eyebrow="ORDER TRACKING" title={`Order #${id}`}/>
    {resource.loading && !order ? <Loading/> : resource.error ? <ErrorBox error={resource.error} retry={resource.reload}/> : order &&
      <section className="panel form-stack"><div className="order-status"><Icon name="receipt"/> {order.status.replaceAll('_', ' ')}</div>
        {order.status !== 'CANCELLED' && <ol className="progress">{stages.map((s, i) =>
          <li key={s} className={i <= stages.indexOf(order.status) ? 'done' : ''}><i/>{s.replaceAll('_', ' ')}</li>)}</ol>}
        <p className="muted">{order.delivery_address} · ETA {order.eta_minutes} min</p>
        {order.items.map(i => <div className="summary-line" key={i.dish_id}><span>{i.quantity} × {i.name}</span><strong>{money(i.line_total)}</strong></div>)}
        <div className="summary-line"><span>Delivery</span><strong>{money(order.delivery_fee)}</strong></div>
        <div className="summary-line total-line"><span>Total</span><strong>{money(order.total)}</strong></div>
        <ErrorBox error={error}/>{['PLACED', 'ACCEPTED'].includes(order.status) &&
          <button className="outline-button danger-text" disabled={busy} onClick={cancel}>Cancel order</button>}
      </section>}
  </main>
}
