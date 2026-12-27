import React, { useEffect, useMemo, useRef, useState } from 'react'
import { money, streamRequest, request } from './api'
import { ErrorBox } from './components'
import { go, useTwiggy } from './store'
import { Icon } from './visuals'
import { genieErrorMessage } from './genieErrors'

export function timeSuggestions(hour = new Date().getHours()) {
  if (hour >= 5 && hour < 12) return {
    title: 'Good morning! Ready for breakfast?',
    chips: ['Light vegetarian breakfast under ₹250', 'Find South Indian dosa nearby', 'Show my cart'],
  }
  if (hour >= 12 && hour < 17) return {
    title: 'Good afternoon! What sounds good for lunch?',
    chips: ['Find vegetarian food under ₹300', 'Veg wala spicy khana 300 ke andar', 'Show my cart'],
  }
  if (hour >= 17 && hour < 20) return {
    title: 'Evening snack time!',
    chips: ['Evening snacks or street food under ₹200', 'Find spicy chaat nearby', 'Show my cart'],
  }
  if (hour >= 20 && hour < 24) return {
    title: 'Dinner time! What are you craving?',
    chips: ['Find dinner options under ₹500', 'Veg wala mild khana 400 ke andar', 'Track my order'],
  }
  return {
    title: 'Late-night cravings?',
    chips: ['Quick late-night food under ₹300', 'Show my cart', 'Track my order'],
  }
}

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

export function extractFinalTranscript(results) {
  const parts = []
  for (let i = 0; i < (results?.length || 0); i += 1) {
    const result = results[i]
    if (!result?.isFinal) continue
    const chunk = result[0]?.transcript?.replace(/\s+/g, ' ').trim()
    if (!chunk) continue
    const prev = parts.at(-1)
    if (prev && chunk.toLowerCase().startsWith(prev.toLowerCase())) {
      // Some browsers emit cumulative final results; keep the fuller phrase.
      parts[parts.length - 1] = chunk
    } else if (!prev || prev.toLowerCase() !== chunk.toLowerCase()) {
      parts.push(chunk)
    }
  }
  return parts.join(' ').trim()
}

function speakText(text) {
  try {
    const synth = globalThis.window?.speechSynthesis
    if (!synth || !text) return
    synth.cancel()
    const utterance = new SpeechSynthesisUtterance(text.slice(0, 600))
    utterance.lang = 'en-IN'
    synth.speak(utterance)
  } catch { /* Speech output is optional. */ }
}

export function GeniePanel() {
  const { user, cart, chatOpen, setChatOpen, needAuth, refreshCart, rememberOrder } = useTwiggy()
  const key = user ? `twiggy.chat.${user.id}` : ''
  const [messages, setMessages] = useState([])
  const [id, setId] = useState(null)
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [liveTools, setLiveTools] = useState([])
  const [streamingText, setStreamingText] = useState('')
  const [error, setError] = useState('')
  const [listening, setListening] = useState(false)
  const [voiceReply, setVoiceReply] = useState(false)
  const [cartExpanded, setCartExpanded] = useState(false)
  const recognitionRef = useRef(null)
  const end = useRef(null)
  const field = useRef(null)
  const meal = useMemo(() => timeSuggestions(), [chatOpen])
  const cartCount = cart?.items?.reduce((n, i) => n + i.quantity, 0) || 0

  useEffect(() => {
    setMessages([]); setId(null); setInput(''); setError(''); setLiveTools([]); setStreamingText('')
    if (!key) return
    try {
      const saved = JSON.parse(sessionStorage.getItem(key) || '{}')
      setMessages(Array.isArray(saved.messages) ? saved.messages : [])
      setId(saved.id || null)
    } catch { sessionStorage.removeItem(key) }
  }, [key])
  useEffect(() => {
    if (chatOpen) { field.current?.focus(); end.current?.scrollIntoView({ block: 'nearest' }) }
  }, [chatOpen, messages, busy, streamingText, liveTools])
  useEffect(() => {
    if (!chatOpen) return
    const onKey = e => { if (e.key === 'Escape') setChatOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [chatOpen])
  useEffect(() => () => {
    try { recognitionRef.current?.stop() } catch { /* ignore */ }
  }, [])

  function toggleVoiceInput() {
    const SpeechRec = globalThis.window?.SpeechRecognition || globalThis.window?.webkitSpeechRecognition
    if (!SpeechRec) {
      setError('Voice input is not supported in this browser. Try Chrome or Edge.')
      return
    }
    if (listening) {
      try { recognitionRef.current?.stop() } catch { /* ignore */ }
      setListening(false)
      return
    }
    setError('')
    const previous = recognitionRef.current
    if (previous) {
      previous.onresult = null
      previous.onerror = null
      previous.onend = null
      try { previous.abort() } catch { /* ignore */ }
    }
    const baseInput = input.trim()
    const recognition = new SpeechRec()
    recognition.lang = 'en-IN'
    recognition.continuous = false
    recognition.interimResults = false
    recognition.maxAlternatives = 1
    recognition.onresult = event => {
      const spoken = extractFinalTranscript(event.results)
      if (!spoken) return
      // Replace the spoken segment against the pre-recording text so repeated events never append duplicates.
      setInput(baseInput ? `${baseInput} ${spoken}` : spoken)
    }
    recognition.onerror = () => {
      setError('Could not capture voice input. Check microphone permissions and try again.')
      setListening(false)
    }
    recognition.onend = () => {
      if (recognitionRef.current === recognition) recognitionRef.current = null
      setListening(false)
    }
    recognitionRef.current = recognition
    setListening(true)
    try { recognition.start() } catch {
      setListening(false)
      setError('Could not start voice recognition.')
    }
  }

  async function send(value = input) {
    const text = value.trim()
    if (!text || busy || !user) return
    const next = [...messages, { role: 'user', text }]
    setMessages(next); setInput(''); setBusy(true); setError(''); setLiveTools([]); setStreamingText('')
    try {
      const data = await streamRequest('/api/genie/chat/stream', { message: text, conversation_id: id }, {
        onEvent: event => {
          if (event.type === 'tool') {
            setLiveTools(prev => [...prev, { name: event.name, is_error: event.is_error, status: event.status }])
          } else if (event.type === 'delta') {
            setStreamingText(prev => prev + (event.text || ''))
          }
        },
      })
      if (typeof data?.message !== 'string' || !data.conversation_id || !Array.isArray(data.tool_activity))
        throw new Error('Unexpected Genie response.')
      const updated = [...next, { role: 'genie', text: data.message, activity: data.tool_activity,
        stage: data.confirmation_stage }]
      setMessages(updated); setId(data.conversation_id)
      sessionStorage.setItem(key, JSON.stringify({ id: data.conversation_id, messages: updated.slice(-40) }))
      if (voiceReply) speakText(data.message)
      for (const a of data.tool_activity) {
        if (a.name === 'place_order' && !a.is_error && a.result?.id) rememberOrder(a.result.id)
      }
      if (data.tool_activity.some(a => ['add_to_cart', 'place_order'].includes(a.name))) await refreshCart().catch(() => {})
    } catch (err) { setError(genieErrorMessage(err)) } finally { setBusy(false); setLiveTools([]); setStreamingText('') }
  }
  async function reset() {
    if (busy) return
    setBusy(true); setError('')
    try {
      if (id) await request('/api/genie/reset', { method: 'POST', body: { conversation_id: id } })
      setMessages([]); setId(null); setLiveTools([]); setStreamingText(''); sessionStorage.removeItem(key)
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  if (!chatOpen) return <button className="genie-launch" onClick={() => needAuth() && setChatOpen(true)}>
    <Icon name="spark" size={21}/> Ask Genie</button>
  const stage = messages.at(-1)?.stage
  return <div className="chat-layer"><section className="chat-panel" role="dialog" aria-modal="true" aria-label="Genie assistant">
    <div className="chat-header"><span className="spark-tile"><Icon name="spark" size={24}/></span>
      <div><strong>Genie</strong><small>English · Hinglish · Voice</small></div>
      <button type="button" className={`icon-button voice-toggle ${voiceReply ? 'active' : ''}`}
        aria-label={voiceReply ? 'Mute voice replies' : 'Enable voice replies'}
        aria-pressed={voiceReply}
        title={voiceReply ? 'Voice replies on' : 'Voice replies off'}
        onClick={() => {
          setVoiceReply(v => !v)
          if (voiceReply) try { globalThis.window?.speechSynthesis?.cancel() } catch { /* ignore */ }
        }}>{voiceReply ? '🔊' : '🔇'}</button>
      <button className="icon-button" aria-label="Close Genie" onClick={() => setChatOpen(false)}><Icon name="close"/></button></div>
    {cartCount > 0 && <div className="live-cart-bar">
      <button type="button" className="live-cart-toggle" onClick={() => setCartExpanded(v => !v)} aria-expanded={cartExpanded}>
        <Icon name="bag" size={16}/><span>Live cart · {cartCount} {cartCount === 1 ? 'item' : 'items'} · {money(cart.subtotal)}</span>
      </button>
      <button type="button" className="text-link" onClick={() => { setChatOpen(false); go('/cart') }}>Review</button>
      {cartExpanded && <div className="live-cart-items">
        {cart.items.map(item => <div key={item.dish_id} className="summary-line">
          <span>{item.quantity} × {item.name}</span><span>{money(item.line_total)}</span></div>)}
      </div>}
    </div>}
    <div className="chat-messages">
      {!messages.length && <div className="chat-welcome"><span className="state-icon"><Icon name="spark" size={25}/></span>
        <h3>{meal.title}</h3><p>Ask in English, Hinglish, or tap the mic to find dishes, review your cart or track an order.</p>
        {meal.chips.map(s => <button key={s} onClick={() => send(s)}>{s} <Icon name="arrow" size={15}/></button>)}</div>}
      {messages.map((m, i) => <div className={`bubble ${m.role}`} key={i}>
        <small>{m.role === 'user' ? 'You' : 'Genie'}</small><div>{m.text}</div>
        {m.activity?.length > 0 && <details><summary>Tool activity ({m.activity.length})</summary>
          {m.activity.map((a, n) => <div className="activity-line" key={n}>{a.name.replaceAll('_', ' ')}
            {a.is_error ? ' · failed' : ' · completed'}<ActivityResult activity={a}/></div>)}</details>}
      </div>)}
      {busy && <div className="bubble genie"><small>Genie</small>
        {liveTools.length > 0 && <div className="live-tools">
          {liveTools.map((t, i) => <span key={i} className={`tool-pill ${t.is_error ? 'err' : 'ok'}`}>
            {t.name.replaceAll('_', ' ')} · {t.status}</span>)}
        </div>}
        {streamingText ? <div>{streamingText}</div> : <span className="typing">Thinking<span>…</span></span>}
      </div>}
      <div ref={end}/>
    </div>
    <div className="chat-footer"><ErrorBox error={error}/>
      {stage && <button className="small-primary" disabled={busy}
        onClick={() => send(stage === 'high_value' ? 'confirm high value order' : 'confirm order')}>
        {stage === 'high_value' ? 'Confirm high-value order' : 'Confirm order'}</button>}
      <form onSubmit={e => { e.preventDefault(); send() }}>
        <button type="button" className={`icon-button mic-button ${listening ? 'listening' : ''}`}
          aria-label={listening ? 'Stop listening' : 'Speak message'}
          title={listening ? 'Listening… click to stop' : 'Speak your order'}
          disabled={busy} onClick={toggleVoiceInput}>{listening ? '⏺' : '🎤'}</button>
        <input ref={field} aria-label="Message Genie" placeholder={listening ? 'Listening…' : 'Ask Genie (English / Hinglish)…'}
          maxLength={4000} value={input} onChange={e => setInput(e.target.value)} disabled={busy}/>
        <button className="small-primary" aria-label="Send message" disabled={busy || !input.trim()}><Icon name="send" size={18}/></button></form>
      <button className="text-link" disabled={busy} onClick={reset}>Reset conversation</button>
    </div>
  </section></div>
}
