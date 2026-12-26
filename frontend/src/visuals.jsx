import React from 'react'

const paths = {
  search: <><circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/></>,
  pin: <><path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></>,
  bag: <><path d="M5 8h14l1 13H4L5 8Z"/><path d="M9 9V6a3 3 0 0 1 6 0v3"/></>,
  user: <><circle cx="12" cy="8" r="4"/><path d="M4 21c0-5 3.5-8 8-8s8 3 8 8"/></>,
  spark: <><path d="m12 2 2.4 7.6L22 12l-7.6 2.4L12 22l-2.4-7.6L2 12l7.6-2.4L12 2Z"/></>,
  leaf: <><path d="M20 3C9 2 3 7 4 14c1 6 8 8 13 2 3-4 3-9 3-13Z"/><path d="M3 22c3-8 8-12 15-16"/></>,
  star: <path d="m12 3 2.8 5.8 6.4.9-4.6 4.5 1.1 6.3-5.7-3-5.7 3 1.1-6.3L2.8 9.7l6.4-.9L12 3Z"/>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/></>,
  chevron: <path d="m9 18 6-6-6-6"/>,
  down: <path d="m6 9 6 6 6-6"/>,
  arrow: <><path d="M3 12h17m-6-6 6 6-6 6"/></>,
  filter: <><path d="M3 6h18M3 12h18M3 18h18"/><circle cx="8" cy="6" r="2" fill="currentColor"/><circle cx="16" cy="12" r="2" fill="currentColor"/></>,
  plus: <path d="M12 5v14M5 12h14"/>,
  minus: <path d="M5 12h14"/>,
  close: <path d="m6 6 12 12M18 6 6 18"/>,
  send: <><path d="m3 3 19 9-19 9 4-9-4-9Z"/><path d="M7 12h15"/></>,
  receipt: <><path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z"/><path d="M9 8h6M9 12h6"/></>,
  bowl: <><path d="M3 12h18c-1 5-4 8-9 8s-8-3-9-8ZM8 4c-2 2 2 3 0 5m5-7c-2 2 2 4 0 7m5-5c-2 2 2 3 0 5"/></>,
  check: <path d="m4 12 5 5L20 6"/>,
  grid: <><rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/></>,
  fire: <path d="M12 2c2 5-1 7 2 10 2-2 3-4 3-6 6 5 6 15-5 16C2 21 1 13 6 8c0 4 2 5 3 5 2-4 1-7 3-11Z"/>,
  back: <path d="M21 12H4m6-6-6 6 6 6"/>,
  trash: <><path d="M4 7h16M9 7V4h6v3M7 7l1 14h8l1-14M10 10v7m4-7v7"/></>,
}
export function Icon({ name, size = 20, className = '' }) {
  return <svg className={className} width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>
}
export function Brand() {
  return <span className="brand"><span className="brand-mark"><svg viewBox="0 0 36 36" aria-hidden="true">
    <path d="M9 28C15 21 20 15 27 8" fill="none" stroke="currentColor" strokeWidth="2.7" strokeLinecap="round"/>
    <path d="M16 21C8 20 7 14 9 9c7 1 11 5 7 12ZM20 17c-1-8 4-12 12-12 0 8-4 13-12 12Z" fill="currentColor"/>
  </svg></span><span>Twiggy<span className="brand-dot">.</span></span></span>
}

// Illustrative editorial photography. Catalog records do not provide images.
const photos = {
  hero: 'photo-1546069901-ba9599a7e63c',
  indian: 'photo-1565557623262-b8c6c1d21c74',
  biryani: 'photo-1567337710282-00832b415979',
  chinese: 'photo-1569718212165-3a8278d5f624',
  healthy: 'photo-1512621776951-a57141f2eefd',
  seafood: 'photo-1510130387422-82bed34b37e9',
  street: 'photo-1565299624946-b28f40a0ae38',
  dessert: 'photo-1551024506-0bccd828d307',
  grill: 'photo-1555939594-58d7cb561ad1',
}
export function foodImage(text = '', hero = false) {
  const s = text.toLowerCase()
  const key = hero ? 'hero' : /biryani|rice/.test(s) ? 'biryani' :
    /chinese|noodle|thai|asian/.test(s) ? 'chinese' : /healthy|salad|veg|jain/.test(s) ? 'healthy' :
    /seafood|fish|prawn/.test(s) ? 'seafood' : /dessert|sweet|cake|coffee/.test(s) ? 'dessert' :
    /street|pizza/.test(s) ? 'street' : /grill|tandoor/.test(s) ? 'grill' : 'indian'
  return `https://images.unsplash.com/${photos[key]}?auto=format&fit=crop&w=${hero ? 1400 : 760}&q=85`
}
