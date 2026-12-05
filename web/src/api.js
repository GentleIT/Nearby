// Клиент REST API (Go) и WebSocket-потока обновлений.

export const CATEGORIES = {
  concert: { label: 'Концерты', color: '#e4572e' },
  exhibition: { label: 'Выставки', color: '#7b5ea7' },
  lecture: { label: 'Лекции', color: '#2e86ab' },
  market: { label: 'Маркеты', color: '#f2a541' },
  sport: { label: 'Спорт', color: '#3bb273' },
  party: { label: 'Вечеринки', color: '#d1495b' },
  theatre: { label: 'Театр', color: '#8d6a9f' },
  cinema: { label: 'Кино', color: '#4c5c68' },
  kids: { label: 'Детям', color: '#57c4e5' },
  festival: { label: 'Фестивали', color: '#ff7f11' },
  standup: { label: 'Стендап', color: '#b5179e' },
  workshop: { label: 'Мастер-классы', color: '#118ab2' },
  other: { label: 'Другое', color: '#8a8a8a' },
}

function qs(params) {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '' || (Array.isArray(v) && !v.length)) continue
    p.set(k, Array.isArray(v) ? v.join(',') : String(v))
  }
  return p.toString()
}

async function get(path, params = {}) {
  const r = await fetch(`${path}?${qs(params)}`)
  if (!r.ok) throw new Error(`${path}: ${r.status}`)
  return r.json()
}

export const api = {
  stats: () => get('/api/stats'),
  // Go-API оборачивает списки в объекты: {"events": [...]}, {"cells": [...]} и т.д.
  events: (f) => get('/api/events', f).then((r) => r.events || []),
  event: (id) => get(`/api/events/${id}`),
  heatmap: (f, precision) => get('/api/heatmap', { ...f, precision }).then((r) => r.cells || []),
  timeline: (f) => get('/api/timeline', f).then((r) => r.buckets || []),
  bursts: (hours = 24) => get('/api/bursts', { hours }).then((r) => r.bursts || []),
  async chat(question) {
    const r = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
    })
    if (!r.ok) throw new Error(`chat: ${r.status}`)
    return r.json()
  },
}

export function subscribe(onMessage) {
  let ws, stopped = false, retry
  const connect = () => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws'
    ws = new WebSocket(`${proto}://${location.host}/ws`)
    ws.onmessage = (e) => { try { onMessage(JSON.parse(e.data)) } catch { /* пропускаем битые сообщения */ } }
    ws.onclose = () => { if (!stopped) retry = setTimeout(connect, 3000) }
  }
  connect()
  return () => { stopped = true; clearTimeout(retry); ws?.close() }
}

export const fmtTime = (iso) =>
  new Date(iso).toLocaleString('ru-RU', { timeZone: 'Asia/Almaty', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

export const fmtPrice = (e) =>
  e.is_free ? 'бесплатно' : e.price_min ? `от ${Math.round(e.price_min).toLocaleString('ru-RU')} ₸` : 'цена не указана'
