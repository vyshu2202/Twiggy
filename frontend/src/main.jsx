import React from 'react'
import { createRoot } from 'react-dom/client'
import { Store, useTwiggy } from './store'
import { Header, Discovery, Loading, State } from './components'
import { AuthPage, ProfilePage } from './account'
import { CartPage, OrderPage, OrdersPage, RestaurantPage } from './commerce'
import { GeniePanel } from './genie'
import './style.css'

export function Routes() {
  const { route, user, booting, notice, needAuth } = useTwiggy()
  const path = route.split('?')[0]
  let page
  if (booting) page = <Loading label="Loading your account…"/>
  else if (path === '/' || path === '/discover') page = <Discovery/>
  else if (path === '/login' || path === '/signup') page = <AuthPage key={path} signup={path === '/signup'}/>
  else if (path.startsWith('/restaurant/')) page = <RestaurantPage key={path} id={decodeURIComponent(path.split('/')[2] || '')}/>
  else if (['/cart', '/checkout', '/profile', '/orders'].includes(path) || /^\/orders\/\d+$/.test(path)) {
    if (!user) page = <main className="narrow page-space"><State title="Sign in to continue"
      action={<button className="primary-button" onClick={needAuth}>Sign in</button>}>Your account keeps your orders and cart private.</State></main>
    else if (path === '/profile') page = <ProfilePage/>
    else if (path === '/cart' || path === '/checkout') page = <CartPage key={path} checkout={path === '/checkout'}/>
    else if (path === '/orders') page = <OrdersPage/>
    else page = <OrderPage key={path} id={path.split('/')[2]}/>
  } else page = <main className="narrow page-space"><State title="Page not found" action={<a className="primary-button" href="#/">Go home</a>}>
    This page is unavailable.</State></main>
  return <><Header/>{page}<GeniePanel key={user?.id || 'guest'}/>
    {notice && <div className="toast" role="status">{notice}</div>}</>
}
const root = document.getElementById('root')
if (root) createRoot(root).render(<Store><Routes/></Store>)
