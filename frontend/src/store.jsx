import React, { createContext, useContext, useEffect, useRef, useState } from 'react'
import { request, session } from './api'

const Context = createContext(null)
export const useTwiggy = () => useContext(Context)
export const cities = ['Hyderabad', 'Bengaluru', 'Mumbai', 'Delhi', 'Chennai', 'Pune']
export const go = path => { window.location.hash = path }
const currentRoute = () => window.location.hash.slice(1) || '/'

export function Store({ children }) {
  const [route, setRoute] = useState(currentRoute)
  const [user, setUser] = useState(null)
  const [booting, setBooting] = useState(!!session.get())
  const [cart, setCart] = useState(null)
  const [city, setCityState] = useState(() => localStorage.getItem('twiggy.city') || 'Hyderabad')
  const [chatOpen, setChatOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const [cartBusy, setCartBusy] = useState(false)
  const busy = useRef(false)
  const timer = useRef(null)

  function toast(message) {
    setNotice(message)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setNotice(''), 4000)
  }
  function setCity(value) {
    setCityState(value); localStorage.setItem('twiggy.city', value)
  }
  function clearAuth() {
    session.clear(); setUser(null); setCart(null); setChatOpen(false)
    Object.keys(sessionStorage).filter(k => k.startsWith('twiggy.chat.') || k.startsWith('twiggy.orders.'))
      .forEach(k => sessionStorage.removeItem(k))
  }
  async function refreshUser() {
    const data = await request('/api/auth/me')
    if (!data?.profile || !Array.isArray(data.addresses)) throw new Error('Invalid profile response.')
    setUser(data); setCity(data.profile.city)
    return data
  }
  async function refreshCart() {
    const data = await request('/api/cart')
    if (!Array.isArray(data?.items)) throw new Error('Invalid cart response.')
    setCart(data); return data
  }
  async function signIn(token) {
    session.set(token)
    try { await refreshUser(); await refreshCart() }
    catch (error) { clearAuth(); throw error }
  }
  function signOut() { clearAuth(); go('/'); toast('Signed out.') }
  function needAuth() {
    if (session.get() && user) return true
    sessionStorage.setItem('twiggy.return', currentRoute())
    go('/login'); return false
  }
  async function cartAction(path, method, body) {
    if (!needAuth() || busy.current) return null
    busy.current = true; setCartBusy(true)
    try {
      const data = await request(path, { method, body })
      if (!Array.isArray(data?.items)) throw new Error('Invalid cart response.')
      setCart(data); return data
    } catch (error) { toast(error.message); return null }
    finally { busy.current = false; setCartBusy(false) }
  }
  function rememberOrder(id) {
    if (!user || !Number.isInteger(Number(id))) return
    const key = `twiggy.orders.${user.id}`
    const old = JSON.parse(sessionStorage.getItem(key) || '[]')
    sessionStorage.setItem(key, JSON.stringify([Number(id), ...old.filter(x => x !== Number(id))].slice(0, 20)))
  }
  useEffect(() => {
    const onHash = () => { setRoute(currentRoute()); window.scrollTo(0, 0) }
    const unauthorized = () => { clearAuth(); toast('Your session expired. Please sign in again.'); go('/login') }
    window.addEventListener('hashchange', onHash)
    window.addEventListener('twiggy:unauthorized', unauthorized)
    if (session.get()) {
      refreshUser().then(() => refreshCart()).catch(() => clearAuth()).finally(() => setBooting(false))
    }
    return () => {
      window.removeEventListener('hashchange', onHash)
      window.removeEventListener('twiggy:unauthorized', unauthorized)
    }
  }, [])
  return <Context.Provider value={{ route, user, booting, cart, cartBusy, city, setCity, chatOpen, setChatOpen,
    notice, toast, signIn, signOut, needAuth, refreshUser, refreshCart, cartAction, rememberOrder }}>
    {children}
  </Context.Provider>
}

export function useResource(path) {
  const [state, setState] = useState({ data: null, loading: !!path, error: '' })
  const [version, setVersion] = useState(0)
  useEffect(() => {
    if (!path) { setState({ data: null, loading: false, error: '' }); return }
    const controller = new AbortController()
    setState(previous => ({ data: previous.path === path ? previous.data : null, path, loading: true, error: '' }))
    request(path, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setState({ data, path, loading: false, error: '' })
    }).catch(error => {
      if (!controller.signal.aborted) setState({ data: null, loading: false, error: error.message })
    })
    return () => controller.abort()
  }, [path, version])
  return { ...state, reload: () => setVersion(v => v + 1) }
}
