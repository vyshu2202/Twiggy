import React, { useEffect, useState } from 'react'
import { Brand, Icon, foodImage } from './visuals'
import { cities, go, useTwiggy } from './store'
import { money, query, request } from './api'
import { useResource } from './store'

export function Header() {
  const { user, cart, city, setCity, route, needAuth, setChatOpen } = useTwiggy()
  return <header className="site-header"><div className="header-inner">
    <a href="#/" className="brand-link" aria-label="Twiggy home"><Brand/></a>
    <nav className="main-nav" aria-label="Main navigation">
      <a className={route === '/' || route.startsWith('/discover') ? 'active' : ''} href="#/">Discover</a>
      <a className={route.startsWith('/orders') ? 'active' : ''} href="#/orders">Track order</a>
    </nav>
    <div className="header-actions">
      <label className="city-select"><Icon name="pin" size={18}/><select aria-label="Delivery city" value={city}
        onChange={e => { setCity(e.target.value); if (route.startsWith('/discover')) go('/discover') }}>
        {[...new Set([city, ...cities])].map(c => <option key={c}>{c}</option>)}
      </select><Icon name="down" size={15}/></label>
      <button className="icon-button mobile-genie" aria-label="Open Genie" onClick={() => needAuth() && setChatOpen(true)}><Icon name="spark"/></button>
      <a className="cart-link" href="#/cart" aria-label={`Cart, ${cart?.items?.reduce((n, i) => n + i.quantity, 0) || 0} items`}>
        <Icon name="bag"/><span>{cart?.items?.reduce((n, i) => n + i.quantity, 0) || 0}</span>
      </a>
      <a className="account-link" aria-label={user ? 'Profile' : 'Sign in'} href={user ? '#/profile' : '#/login'}><Icon name="user" size={18}/>
        <span>{user ? 'Profile' : 'Sign in'}</span></a>
    </div>
  </div></header>
}

export function Loading({ label = 'Loading…' }) {
  return <div className="loading" role="status"><span className="spinner"/>{label}</div>
}
export function State({ title, children, action }) {
  return <div className="state-box"><div className="state-icon"><Icon name="bowl" size={25}/></div>
    <h3>{title}</h3><p>{children}</p>{action}</div>
}
export function ErrorBox({ error, retry }) {
  return error ? <div className="error-box" role="alert"><span>{error}</span>{retry && <button onClick={retry}>Try again</button>}</div> : null
}
export function PageTitle({ eyebrow, title, children }) {
  return <div className="page-title"><div className="eyebrow"><span/> {eyebrow}</div><h1>{title}</h1>{children && <p>{children}</p>}</div>
}
export function RestaurantCard({ restaurant: r }) {
  return <a className="restaurant-card" href={`#/restaurant/${encodeURIComponent(r.id)}`}>
    <div className="card-photo"><img src={foodImage(r.cuisine + ' ' + r.name)} alt="" loading="lazy"/>
      <span className={`status-pill ${r.is_open ? 'open' : 'closed'}`}><i/>{r.is_open ? 'Open now' : 'Closed'}</span>
    </div>
    <div className="card-body"><div className="card-heading"><h3>{r.name}</h3>
      <span className="rating"><Icon name="star" size={14}/>{Number(r.rating).toFixed(1)}</span></div>
      <p>{r.cuisine} <span>·</span> {r.city}</p>
      <div className="card-meta"><span><Icon name="clock" size={15}/>{r.eta_minutes != null ? `${r.eta_minutes} min` : 'ETA at checkout'}</span>
        <span className="price-band">{'₹'.repeat(Math.min(4, Math.max(1, r.price_band)))}</span></div>
    </div>
  </a>
}
export function SearchBar({ initial = '', onSearch }) {
  const [value, setValue] = useState(initial)
  useEffect(() => setValue(initial), [initial])
  return <form className="search-bar" onSubmit={e => { e.preventDefault(); onSearch(value.trim()) }}>
    <Icon name="search" size={21}/><input aria-label="Search restaurants or dishes" placeholder="Search restaurants or dishes"
      value={value} onChange={e => setValue(e.target.value)}/>
    <button type="submit">Search <Icon name="arrow" size={17}/></button>
  </form>
}
const cuisineList = [
  ['South Indian', 'bowl', 'peach'], ['North Indian', 'leaf', 'sage'], ['Biryani', 'bowl', 'gold'],
  ['Chinese', 'fire', 'rose'], ['Healthy', 'leaf', 'sage'], ['Street Food', 'fire', 'peach'],
  ['Seafood', 'bowl', 'blue'], ['Desserts', 'spark', 'gold'],
]
export function Discovery() {
  const { route, city, user, needAuth, setChatOpen } = useTwiggy()
  const url = new URL(route, 'http://twiggy.local')
  const q = url.searchParams.get('q') || ''
  const initialCuisine = url.searchParams.get('cuisine') || ''
  const landing = url.pathname === '/'
  const [cuisine, setCuisine] = useState(initialCuisine)
  const [diet, setDiet] = useState(user?.profile?.diet || '')
  const [rating, setRating] = useState('')
  const [budget, setBudget] = useState('')
  const [eta, setEta] = useState('')
  const [filters, setFilters] = useState(false)
  const [limit, setLimit] = useState(8)
  const [matches, setMatches] = useState(null)
  const [matching, setMatching] = useState(false)
  const address = user?.addresses?.find(a => a.lat != null && a.lng != null && a.city.toLowerCase() === city.toLowerCase())
  useEffect(() => { setCuisine(initialCuisine); setLimit(8) }, [initialCuisine, q, city])
  const params = new URLSearchParams(query({ city, cuisine, diet, rating, budget,
    max_eta: eta && address ? eta : '', lat: address?.lat, lng: address?.lng }))
  user?.profile?.allergens?.forEach(a => params.append('allergens', a))
  const path = '/api/restaurants?' + params.toString()
  const { data, loading, error, reload } = useResource(path)
  useEffect(() => {
    let active = true
    setMatches(null)
    if (!q || !Array.isArray(data)) { setMatching(false); return }
    setMatching(true)
    const term = q.toLowerCase()
    const found = new Set(data.filter(r => `${r.name} ${r.cuisine}`.toLowerCase().includes(term)).map(r => r.id))
    const remaining = data.filter(r => !found.has(r.id))
    async function findDishes() {
      for (let i = 0; i < remaining.length && active; i += 5) {
        await Promise.all(remaining.slice(i, i + 5).map(async r => {
          try {
            const menu = await request(`/api/restaurants/${encodeURIComponent(r.id)}/menu`)
            if (Array.isArray(menu) && menu.some(d => d.name.toLowerCase().includes(term))) found.add(r.id)
          } catch { /* A failed menu does not match the search. */ }
        }))
      }
      if (active) { setMatches(found); setMatching(false) }
    }
    findDishes()
    return () => { active = false }
  }, [q, data])
  function search(value) { go('/discover' + (value ? '?' + query({ q: value }) : '')) }
  function resetFilters() { setCuisine(''); setDiet(user?.profile?.diet || ''); setRating(''); setBudget(''); setEta('') }
  const list = Array.isArray(data) ? data.filter(r => !q || matches?.has(r.id)) : []
  return <main className="container discovery">
    {landing ? <section className="hero">
      <div className="hero-copy"><div className="eyebrow"><span/> FOOD DISCOVERY, MADE PERSONAL</div>
        <h1>Find your next<br/> <em>favorite meal.</em></h1>
        <p>Discover local kitchens, explore delicious menus, and let Genie guide your food journey.</p>
        <SearchBar onSearch={search}/>
      </div>
      <div className="hero-image"><img src={foodImage('', true)} alt="A colorful freshly prepared meal"/>
        <button className="hero-genie" onClick={() => needAuth() && setChatOpen(true)}>
          <span className="spark-tile"><Icon name="spark" size={22}/></span>
          <span><strong>Meet Genie</strong><small>Your AI food companion</small></span><Icon name="chevron" size={17}/>
        </button>
      </div>
    </section> : <section className="discover-heading"><div><div className="eyebrow"><span/> EXPLORE TWIGGY</div>
      <h1>{q ? `Results for “${q}”` : `Discover in ${city}`}</h1></div><SearchBar initial={q} onSearch={search}/></section>}
    {landing && <section className="cuisine-section">
      <div className="section-heading"><div><div className="eyebrow"><span/> EXPLORE THE MENU</div><h2>Browse by cuisine</h2></div>
        <a className="text-link" href="#/discover">All cuisines <Icon name="arrow" size={16}/></a></div>
      <div className="cuisine-grid">{cuisineList.map(([name, icon, color]) =>
        <button key={name} className={`cuisine-chip ${color}`} onClick={() => go('/discover?' + query({ cuisine: name }))}>
          <span><Icon name={icon} size={23}/></span>{name}</button>)}</div>
    </section>}
    <section className="restaurants-section">
      <div className="section-heading"><div><div className="eyebrow"><span/> {landing ? 'LOCAL FAVORITES' : 'RESTAURANT RESULTS'}</div>
        <h2>{q ? 'Matching restaurants' : `Restaurants in ${city}`}</h2></div>
        <button className={`outline-button ${filters ? 'selected' : ''}`} onClick={() => setFilters(v => !v)} aria-expanded={filters}>
          <Icon name="filter" size={17}/> Filters</button></div>
      {filters && <div className="filter-panel">
        <label>Cuisine<select value={cuisine} onChange={e => setCuisine(e.target.value)}><option value="">All cuisines</option>
          {cuisineList.map(([name]) => <option key={name}>{name}</option>)}</select></label>
        <label>Diet<select value={diet} onChange={e => setDiet(e.target.value)}><option value="">Any diet</option>
          {['veg', 'nonveg', 'jain', 'eggetarian'].map(d => <option key={d} value={d}>{d}</option>)}</select></label>
        <label>Min. rating<select value={rating} onChange={e => setRating(e.target.value)}><option value="">Any rating</option>
          <option value="4">4.0+</option><option value="4.5">4.5+</option></select></label>
        <label>Max dish price<input type="number" min="0" placeholder="₹ Any" value={budget} onChange={e => setBudget(e.target.value)} /></label>
        <label>Max ETA (min)<input type="number" min="1" placeholder="Any" value={eta} disabled={!address} onChange={e => setEta(e.target.value)}/></label>
        <button className="text-link" onClick={resetFilters}>Reset</button>
        {!address && <small>Add a geocoded address in <a href="#/profile">Profile</a> to filter by ETA.</small>}
      </div>}
      {loading || matching ? <Loading label={matching ? 'Searching menus…' : 'Finding local restaurants…'}/> :
        error ? <ErrorBox error={error} retry={reload}/> :
        !list.length ? <State title="No restaurants found" action={<button className="outline-button" onClick={() => {
          resetFilters(); if (q) go('/discover')
        }}>Reset search and filters</button>}>
          Try another city or broaden your search. Restaurants appear when they have available matching dishes.</State> :
        <><p className="section-note">Food photography is illustrative.</p><div className="restaurant-grid">
          {list.slice(0, limit).map(r => <RestaurantCard key={r.id} restaurant={r}/>)}</div>
          {list.length > limit && <div className="center"><button className="outline-button" onClick={() => setLimit(n => n + 8)}>Show more <Icon name="down" size={16}/></button></div>}</>}
    </section>
  </main>
}
