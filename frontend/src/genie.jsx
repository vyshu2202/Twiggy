import React, { useEffect, useRef, useState } from 'react'
import { request } from './api'
import { ErrorBox } from './components'
import { useTwiggy } from './store'
import { Icon } from './visuals'
import { money } from './api'
import { genieErrorMessage } from './genieErrors'

const suggestions = ['Find vegetarian food near me', 'Show my cart', 'Track my order']
function ActivityResult({ activity }) {
  const result = activity.result
  const summary = result?.cart || (Array.isArray(result?.items) ? result : null)
  if (activity.is_error || !summary || !Array.isArray(summary.items)) return null
  return <div className="activity-result">
    {result.restaurant?.name && <strong>{result.restaurant.name}</strong>}
    {result.id && result.status && <strong>Order #{result.id} · {result.status.replaceAll('_', ' ')}</strong>}
    {summary.items.map((item, i) => <div key={i} className="summary-line">
      <span>{item.quantity} × {item.name}</span><span>{money(item.line_total)}</span></div>)}
    <div className="summary-line"><strong>{summary.total != null ? 'Total' : 'Subtotal'}</strong>
      <strong>{money(summary.total ?? summary.subtotal)}</strong></div>
    {summary.eta_minutes != null && <small>Estimated {summary.eta_minutes} min</small>}
    {result.delivery_address && <small>Deliver to {result.delivery_address}</small>}
  </div>
}
export function GeniePanel() {
  const { user, chatOpen, setChatOpen, needAuth, refreshCart, rememberOrder } = useTwiggy()
  const key = user ? `twiggy.chat.${user.id}` : ''
  const [messages, setMessages] = useState([])
  const [id, setId] = useState(null)
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const end = useRef(null)
  const field = useRef(null)
  useEffect(() => {
    setMessages([]); setId(null); setInput(''); setError('')
    if (!key) return
    try {
      const saved = JSON.parse(sessionStorage.getItem(key) || '{}')
      setMessages(Array.isArray(saved.messages) ? saved.messages : [])
      setId(saved.id || null)
    } catch { sessionStorage.removeItem(key) }
  }, [key])
  useEffect(() => {
    if (chatOpen) { field.current?.focus(); end.current?.scrollIntoView({ block: 'nearest' }) }
  }, [chatOpen, messages, busy])
  useEffect(() => {
    if (!chatOpen) return
    const onKey = e => { if (e.key === 'Escape') setChatOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [chatOpen])
  async function send(value = input) {
    const text = value.trim()
    if (!text || busy || !user) return
    const next = [...messages, { role: 'user', text }]
    setMessages(next); setInput(''); setBusy(true); setError('')
    try {
      const data = await request('/api/genie/chat', { method: 'POST', body: { message: text, conversation_id: id } })
      if (typeof data?.message !== 'string' || !data.conversation_id || !Array.isArray(data.tool_activity))
        throw new Error('Unexpected Genie response.')
      const updated = [...next, { role: 'genie', text: data.message, activity: data.tool_activity,
        stage: data.confirmation_stage }]
      setMessages(updated); setId(data.conversation_id)
      sessionStorage.setItem(key, JSON.stringify({ id: data.conversation_id, messages: updated.slice(-40) }))
      for (const a of data.tool_activity) {
        if (a.name === 'place_order' && !a.is_error && a.result?.id) rememberOrder(a.result.id)
      }
      if (data.tool_activity.some(a => ['add_to_cart', 'place_order'].includes(a.name))) await refreshCart().catch(() => {})
    } catch (err) { setError(genieErrorMessage(err)) } finally { setBusy(false) }
  }
  async function reset() {
    if (busy) return
    setBusy(true); setError('')
    try {
      if (id) await request('/api/genie/reset', { method: 'POST', body: { conversation_id: id } })
      setMessages([]); setId(null); sessionStorage.removeItem(key)
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  if (!chatOpen) return <button className="genie-launch" onClick={() => needAuth() && setChatOpen(true)}>
    <Icon name="spark" size={21}/> Ask Genie</button>
  const stage = messages.at(-1)?.stage
  return <div className="chat-layer"><section className="chat-panel" role="dialog" aria-modal="true" aria-label="Genie assistant">
    <div className="chat-header"><span className="spark-tile"><Icon name="spark" size={24}/></span>
      <div><strong>Genie</strong><small>Your Twiggy food assistant</small></div>
      <button className="icon-button" aria-label="Close Genie" onClick={() => setChatOpen(false)}><Icon name="close"/></button></div>
    <div className="chat-messages">
      {!messages.length && <div className="chat-welcome"><span className="state-icon"><Icon name="spark" size={25}/></span>
        <h3>What sounds good?</h3><p>Ask me to find dishes, review your cart or track an order.</p>
        {suggestions.map(s => <button key={s} onClick={() => send(s)}>{s} <Icon name="arrow" size={15}/></button>)}</div>}
      {messages.map((m, i) => <div className={`bubble ${m.role}`} key={i}>
        <small>{m.role === 'user' ? 'You' : 'Genie'}</small><div>{m.text}</div>
        {m.activity?.length > 0 && <details><summary>Tool activity ({m.activity.length})</summary>
          {m.activity.map((a, n) => <div className="activity-line" key={n}>{a.name.replaceAll('_', ' ')}
            {a.is_error ? ' · failed' : ' · completed'}<ActivityResult activity={a}/></div>)}</details>}
      </div>)}
      {busy && <div className="bubble genie"><small>Genie</small><span className="typing">Thinking<span>…</span></span></div>}
      <div ref={end}/>
    </div>
    <div className="chat-footer"><ErrorBox error={error}/>
      {stage && <button className="small-primary" disabled={busy}
        onClick={() => send(stage === 'high_value' ? 'confirm high value order' : 'confirm order')}>
        {stage === 'high_value' ? 'Confirm high-value order' : 'Confirm order'}</button>}
      <form onSubmit={e => { e.preventDefault(); send() }}><input ref={field} aria-label="Message Genie" placeholder="Ask Genie anything…"
        maxLength={4000} value={input} onChange={e => setInput(e.target.value)} disabled={busy}/>
        <button className="small-primary" aria-label="Send message" disabled={busy || !input.trim()}><Icon name="send" size={18}/></button></form>
      <button className="text-link" disabled={busy} onClick={reset}>Reset conversation</button>
    </div>
  </section></div>
}
