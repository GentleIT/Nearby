// Клиент REST API (Go) и WebSocket-потока обновлений.

// Цвета категорий подобраны под бело-оранжево-синюю гамму: насыщенные, различимые на карте
export const CATEGORIES = {
  concert: { icon: '🎸', label: 'Концерты', color: '#ff6b1a' },
  exhibition: { icon: '🖼', label: 'Выставки', color: '#7a5af8' },
  lecture: { icon: '🎓', label: 'Лекции', color: '#2357e8' },
  market: { icon: '🛍', label: 'Маркеты', color: '#f5a524' },
  sport: { icon: '⚽', label: 'Спорт', color: '#12b76a' },
  party: { icon: '🪩', label: 'Вечеринки', color: '#e8457a' },
  theatre: { icon: '🎭', label: 'Театр', color: '#9b51e0' },
  cinema: { icon: '🎬', label: 'Кино', color: '#475467' },
  kids: { icon: '🧸', label: 'Детям', color: '#0ba5ec' },
  festival: { icon: '🎪', label: 'Фестивали', color: '#f04438' },
  standup: { icon: '🎤', label: 'Стендап', color: '#d444f1' },
  workshop: { icon: '🛠', label: 'Мастер-классы', color: '#0e9384' },
  other: { icon: '✨', label: 'Другое', color: '#8a94a6' },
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

export function fmtTime(iso) {
  const d = new Date(iso)
  const opt = { timeZone: 'Asia/Almaty', day: 'numeric', month: 'short' }
  const hm = d.toLocaleTimeString('ru-RU', { timeZone: 'Asia/Almaty', hour: '2-digit', minute: '2-digit' })
  return hm === '00:00' ? d.toLocaleDateString('ru-RU', opt) : d.toLocaleString('ru-RU', { ...opt, hour: '2-digit', minute: '2-digit' })
}

export const fmtPrice = (e) =>
  e.is_free ? 'бесплатно' : e.price_min ? `от ${Math.round(e.price_min).toLocaleString('ru-RU')} ₸` : 'цена не указана'

// Время не указано, если у афиши 00:00 (в schema.org часто только дата)
export const hasTime = (iso) =>
  new Date(iso).toLocaleTimeString('ru-RU', { timeZone: 'Asia/Almaty', hour: '2-digit', minute: '2-digit' }) !== '00:00'

// Файл .ics для «Добавить в календарь»
export function downloadIcs(e) {
  const z = (iso) => new Date(iso).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '')
  const d = (iso) => new Date(iso).toLocaleDateString('sv-SE', { timeZone: 'Asia/Almaty' }).replace(/-/g, '')
  const esc = (t) => String(t || '').replace(/[\\;,]/g, (c) => `\\${c}`).replace(/\n/g, '\\n')
  const timed = hasTime(e.starts_at)
  const end = e.ends_at || new Date(+new Date(e.starts_at) + 2 * 3600e3).toISOString()
  const lines = [
    'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Nearby//Almaty events//RU', 'BEGIN:VEVENT',
    `UID:${e.id}@nearby`, `DTSTAMP:${z(new Date().toISOString())}`,
    timed ? `DTSTART:${z(e.starts_at)}` : `DTSTART;VALUE=DATE:${d(e.starts_at)}`,
    timed ? `DTEND:${z(end)}` : `DTEND;VALUE=DATE:${d(new Date(+new Date(e.starts_at) + 864e5).toISOString())}`,
    `SUMMARY:${esc(e.title)}`, `LOCATION:${esc(e.place_name)}`,
    `DESCRIPTION:${esc((e.description || '').slice(0, 500))}`,
    e.ticket_url ? `URL:${e.ticket_url}` : null,
    'END:VEVENT', 'END:VCALENDAR',
  ].filter(Boolean)
  const url = URL.createObjectURL(new Blob([lines.join('\r\n')], { type: 'text/calendar' }))
  const a = Object.assign(document.createElement('a'), { href: url, download: 'event.ics' })
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
