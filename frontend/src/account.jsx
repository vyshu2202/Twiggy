import React, { useState } from 'react'
import { request } from './api'
import { ErrorBox, PageTitle } from './components'
import { cities, go, useTwiggy } from './store'
import { Icon } from './visuals'
import { currentCoordinates } from './location'

const diets = ['veg', 'nonveg', 'jain', 'eggetarian']
const label = s => ({ veg: 'Vegetarian', nonveg: 'Non-vegetarian', jain: 'Jain', eggetarian: 'Eggetarian' }[s] || s)
function Preferences({ value, onChange }) {
  const update = (key, val) => onChange({ ...value, [key]: val })
  return <div className="form-grid">
    <label>City<input required maxLength="100" list="city-options" value={value.city} onChange={e => update('city', e.target.value)}/>
      <datalist id="city-options">{cities.map(c => <option key={c} value={c}/>)}</datalist></label>
    <label>Dietary preference<select value={value.diet} onChange={e => update('diet', e.target.value)}>
      {diets.map(d => <option key={d} value={d}>{label(d)}</option>)}</select></label>
    <label>Allergens <small>Comma-separated</small><input value={value.allergens} onChange={e => update('allergens', e.target.value)}
      placeholder="Peanuts, dairy"/></label>
    <label>Default budget (₹)<input type="number" required min="0" step="0.01" value={value.default_budget}
      onChange={e => update('default_budget', e.target.value)}/></label>
  </div>
}
const profileBody = p => ({ city: p.city.trim(), diet: p.diet, default_budget: Number(p.default_budget),
  allergens: p.allergens.split(',').map(s => s.trim()).filter(Boolean) })

export function AuthPage({ signup = false }) {
  const { city, signIn } = useTwiggy()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [profile, setProfile] = useState({ city, diet: 'veg', allergens: '', default_budget: 500 })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(e) {
    e.preventDefault(); setError(''); setBusy(true)
    try {
      const data = await request(`/api/auth/${signup ? 'signup' : 'login'}`, { method: 'POST', auth: false,
        body: { email, password, ...(signup ? { profile: profileBody(profile) } : {}) } })
      if (typeof data?.token !== 'string') throw new Error('Invalid login response.')
      await signIn(data.token)
      const next = sessionStorage.getItem('twiggy.return') || '/'
      sessionStorage.removeItem('twiggy.return'); go(next.startsWith('/') && !next.startsWith('//') ? next : '/')
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  return <main className="narrow page-space"><PageTitle eyebrow="YOUR TWIGGY ACCOUNT" title={signup ? 'Join the table' : 'Welcome back'}>
    {signup ? 'Create an account to personalize your food discovery.' : 'Sign in to access your cart, orders and Genie.'}</PageTitle>
    <form className="panel form-stack" onSubmit={submit}>
      <label>Email address<input type="email" required autoComplete="email" value={email} onChange={e => setEmail(e.target.value)}/></label>
      <label>Password<input type="password" required minLength={signup ? 8 : 1} maxLength={128}
        autoComplete={signup ? 'new-password' : 'current-password'} value={password} onChange={e => setPassword(e.target.value)}/></label>
      {signup && <><h3>Food preferences</h3><Preferences value={profile} onChange={setProfile}/></>}
      <ErrorBox error={error}/>
      <button className="primary-button" disabled={busy}>{busy ? 'Please wait…' : signup ? 'Create account' : 'Sign in'} <Icon name="arrow" size={18}/></button>
      <p className="muted">{signup ? 'Already have an account?' : 'New to Twiggy?'} {' '}
        <a href={signup ? '#/login' : '#/signup'}>{signup ? 'Sign in' : 'Create an account'}</a></p>
    </form></main>
}

const blankAddress = city => ({ address: '', city, lat: '', lng: '' })
export function ProfilePage() {
  const { user, refreshUser, signOut, toast } = useTwiggy()
  const [profile, setProfile] = useState(() => ({ ...user.profile, allergens: user.profile.allergens.join(', ') }))
  const [address, setAddress] = useState(() => blankAddress(user.profile.city))
  const [editing, setEditing] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [locating, setLocating] = useState(false)
  async function run(fn, message) {
    setBusy(true); setError('')
    try { await fn(); await refreshUser(); toast(message) }
    catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  function saveProfile(e) { e.preventDefault(); run(() => request('/api/profile', {
    method: 'PATCH', body: profileBody(profile) }), 'Profile updated.') }
  function saveAddress(e) {
    e.preventDefault()
    if ((address.lat === '') !== (address.lng === '')) { setError('Provide both coordinates or leave both blank.'); return }
    const body = { ...address, lat: address.lat === '' ? null : Number(address.lat), lng: address.lng === '' ? null : Number(address.lng) }
    run(async () => {
      await request(editing ? `/api/profile/addresses/${editing}` : '/api/profile/addresses',
        { method: editing ? 'PUT' : 'POST', body })
      setEditing(null); setAddress(blankAddress(user.profile.city))
    }, 'Address saved.')
  }
  async function useLocation() {
    setLocating(true); setError('')
    try {
      const coords = await currentCoordinates()
      setAddress(previous => ({ ...previous, ...coords }))
      toast('Location added to the address form. Save to keep it.')
    } catch (err) { setError(err.message) } finally { setLocating(false) }
  }
  return <main className="container page-space"><div className="title-row"><PageTitle eyebrow="ACCOUNT" title="Your profile">
    Manage your food preferences and delivery addresses.</PageTitle>
    <button className="outline-button" onClick={signOut}>Sign out</button></div>
    <ErrorBox error={error}/>
    <div className="profile-layout"><form className="panel form-stack" onSubmit={saveProfile}>
      <h2>Food preferences</h2><p className="muted">{user.email}</p>
      <Preferences value={profile} onChange={setProfile}/>
      <button className="primary-button" disabled={busy}>Save preferences</button>
    </form><section className="panel form-stack"><h2>Delivery addresses</h2>
      {!user.addresses.length && <p className="muted">Add an address to calculate delivery and place orders.</p>}
      {user.addresses.map(a => <div className="address-card" key={a.id}><strong>{a.address}</strong>
        <p>{a.city} · {a.lat != null ? 'Exact location set' : 'Standard delivery estimate'}</p>
        <div className="inline-actions"><button className="text-link" onClick={() => {
          setEditing(a.id); setAddress({ address: a.address, city: a.city, lat: a.lat ?? '', lng: a.lng ?? '' })
        }}>Edit</button><button className="text-link danger-text" disabled={busy} onClick={() => {
          if (window.confirm('Delete this address?')) run(async () => {
            await request(`/api/profile/addresses/${a.id}`, { method: 'DELETE' })
            if (editing === a.id) { setEditing(null); setAddress(blankAddress(user.profile.city)) }
          }, 'Address deleted.')
        }}>Delete</button></div></div>)}
      <form className="form-stack" onSubmit={saveAddress}>
        <h3>{editing ? 'Edit address' : 'Add an address'}</h3>
        <label>Street address<input required maxLength="1000" value={address.address}
          placeholder="House/Flat no., street, landmark"
          onChange={e => setAddress({ ...address, address: e.target.value })}/></label>
        <label>City<input required maxLength="100" list="address-city-options" value={address.city}
          onChange={e => setAddress({ ...address, city: e.target.value })}/>
          <datalist id="address-city-options">{cities.map(c => <option key={c} value={c}/>)}</datalist></label>
        <button type="button" className="outline-button" disabled={locating || busy} onClick={useLocation}>
          {locating ? 'Getting location…' : 'Use my current location (optional)'}</button>
        <small className="muted">Coordinates are optional. Add your location for exact distance-based delivery fees and ETA, or save using just your address and city.</small>
        <details className="optional-coords">
          <summary>Optional: enter coordinates manually</summary>
          <div className="form-grid"><label>Latitude<input type="number" min="-90" max="90" step="any" value={address.lat}
            onChange={e => setAddress({ ...address, lat: e.target.value })}/></label>
            <label>Longitude<input type="number" min="-180" max="180" step="any" value={address.lng}
              onChange={e => setAddress({ ...address, lng: e.target.value })}/></label></div>
          <small className="muted">Leave both blank to use a standard delivery estimate. Use up to six decimal places if entered.</small>
        </details>
        <button className="primary-button" disabled={busy}>{editing ? 'Save address' : 'Add address'}</button>
        {editing && <button type="button" className="outline-button" onClick={() => {
          setEditing(null); setAddress(blankAddress(user.profile.city))
        }}>Cancel edit</button>}
      </form>
    </section></div></main>
}
