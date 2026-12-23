// Демо-режим: сайт на сохранённых событиях. Нужен только Node.js 18+, без npm install,
// без Docker и без базы данных. Повторяет ответы Go-API (services/api), которые использует сайт.
import { createHash } from 'node:crypto'
import { spawn } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { readFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { extname, join, normalize, sep } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { freePort } from '../scripts/ports.js'

const HERE = fileURLToPath(new URL('.', import.meta.url))
const SITE = join(HERE, 'site')
const DAY = 864e5
const ALMATY = { minLon: 76.7, minLat: 43.1, maxLon: 77.15, maxLat: 43.4 }

const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.png': 'image/png',
}

// Снимок со временем устаревает, поэтому даты сдвигаются на целое число недель:
// дни недели сохраняются, а сайт показывает об этом плашку.
export function shiftSnapshot(snap, now = Date.now()) {
  const weeks = Math.max(0, Math.floor((now - Date.parse(snap.taken_at)) / (7 * DAY)))
  const move = (iso) => (iso ? new Date(Date.parse(iso) + weeks * 7 * DAY).toISOString() : iso)
  const events = snap.events.map((e) => {
    const x = { ...e, starts_at: move(e.starts_at) }
    if (e.ends_at) x.ends_at = move(e.ends_at)
    return x
  })
  return { ...snap, events, shifted_days: weeks * 7 }
}

const almatyDay = (iso) => new Date(iso).toLocaleDateString('sv-SE', { timeZone: 'Asia/Almaty' })

// Те же условия, что Filter.where в services/api/internal/store/store.go
export function select(events, params, now = Date.now()) {
  const from = params.get('from') ? Date.parse(params.get('from')) : now - DAY / 4
  const to = params.get('to') ? Date.parse(params.get('to')) : now + 14 * DAY
  const bbox = params.get('bbox')?.split(',').map(Number)
  const cats = params.get('category')?.split(',').filter(Boolean)
  const cred = Number(params.get('min_cred')) || 0
  const free = ['1', 'true'].includes(params.get('free'))
  const q = params.get('q')?.trim().toLowerCase()
  return events.filter((e) => {
    const start = Date.parse(e.starts_at)
    const end = e.ends_at ? Date.parse(e.ends_at) : start + DAY / 8
    if (end < from || start > to) return false
    if (bbox && (e.lon < bbox[0] || e.lat < bbox[1] || e.lon > bbox[2] || e.lat > bbox[3])) return false
    if (cats?.length && !cats.includes(e.category)) return false
    if (e.credibility < cred || (free && !e.is_free)) return false
    return !q || [e.title, e.description, e.place_name].some((t) => t?.toLowerCase().includes(q))
  }).sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at))
}

// Теплокарта: сетка 2^precision × 2^precision, упрощённая замена квадродерева из Go-API
export function heatmap(events, precision) {
  const n = 2 ** Math.min(12, Math.max(1, precision))
  const w = (ALMATY.maxLon - ALMATY.minLon) / n
  const h = (ALMATY.maxLat - ALMATY.minLat) / n
  const cells = new Map()
  for (const e of events) {
    const x = Math.floor((e.lon - ALMATY.minLon) / w)
    const y = Math.floor((e.lat - ALMATY.minLat) / h)
    const key = `${x}:${y}`
    const c = cells.get(key) || { cell: key, lat: ALMATY.minLat + (y + 0.5) * h, lon: ALMATY.minLon + (x + 0.5) * w, count: 0, weight: 0 }
    c.count += 1
    c.weight += 0.3 + 0.7 * e.credibility
    cells.set(key, c)
  }
  return [...cells.values()]
}

export function timeline(events) {
  const days = new Map()
  for (const e of events) days.set(almatyDay(e.starts_at), (days.get(almatyDay(e.starts_at)) || 0) + 1)
  return [...days].sort(([a], [b]) => a.localeCompare(b)).map(([d, count]) => ({ day: `${d}T00:00:00Z`, count }))
}

export function createDemo(snapshot) {
  const brief = (e) => { const { sources, ...rest } = e; void sources; return rest }

  function api(path, params) {
    const snap = shiftSnapshot(snapshot)
    const found = () => select(snap.events, params)
    if (path === '/api/health') return { status: 'ok', demo: true }
    if (path === '/api/stats') {
      return {
        ...snap.stats, posts_today: 0, events: snap.events.length,
        upcoming: snap.events.filter((e) => Date.parse(e.starts_at) >= Date.now()).length,
        demo: true, taken_at: snap.taken_at, shifted_days: snap.shifted_days,
      }
    }
    if (path === '/api/events') {
      const list = found().slice(0, Number(params.get('limit')) || 500).map(brief)
      return { events: list, count: list.length }
    }
    if (path.startsWith('/api/events/')) return snap.events.find((e) => e.id === decodeURIComponent(path.slice(12)))
    if (path === '/api/heatmap') return { cells: heatmap(found(), Number(params.get('precision')) || 8) }
    if (path === '/api/timeline') return { buckets: timeline(found()) }
    if (path === '/api/bursts') return { bursts: [] }
    if (path === '/api/chat') {
      return { text: 'Это демо-версия на сохранённых данных, ассистент в ней не работает. Он доступен в полной версии: npm run full и ключ Claude в файле .env.', event_ids: [] }
    }
    return undefined
  }

  const server = createServer(async (req, res) => {
    const json = (code, body) => {
      res.writeHead(code, { 'Content-Type': TYPES['.json'] })
      res.end(JSON.stringify(body))
    }
    try {
      const url = new URL(req.url, 'http://localhost')
      if (url.pathname.startsWith('/api/')) {
        const body = api(url.pathname, url.searchParams)
        return body === undefined ? json(404, { error: 'not found' }) : json(200, body)
      }
      const rel = normalize(decodeURIComponent(url.pathname)).replace(/^[\\/]+/, '') || 'index.html'
      const file = join(SITE, rel)
      if (!file.startsWith(SITE + sep)) return json(403, { error: 'forbidden' })
      const data = await readFile(file).catch(() => null)
      if (data) {
        res.writeHead(200, { 'Content-Type': TYPES[extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-cache' })
        return res.end(data)
      }
      if (extname(rel)) return json(404, { error: 'not found' })
      res.writeHead(200, { 'Content-Type': TYPES['.html'], 'Cache-Control': 'no-cache' })
      res.end(await readFile(join(SITE, 'index.html')))
    } catch (e) {
      json(400, { error: String(e.message || e) })
    }
  })

  // Живых обновлений в демо нет: принимаем WebSocket и молчим, чтобы сайт не переподключался
  server.on('upgrade', (req, socket) => {
    const key = req.headers['sec-websocket-key']
    if (!key) return socket.destroy()
    const accept = createHash('sha1').update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`).digest('base64')
    socket.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`)
    socket.on('error', () => socket.destroy())
    socket.on('data', (d) => { if ((d[0] & 0x0f) === 8) socket.end() })
  })
  return server
}

export function openBrowser(url) {
  if (process.env.NO_OPEN || process.env.CI) return
  const [cmd, args] = process.platform === 'win32' ? ['cmd', ['/c', 'start', '', url]]
    : process.platform === 'darwin' ? ['open', [url]] : ['xdg-open', [url]]
  spawn(cmd, args, { stdio: 'ignore', detached: true }).on('error', () => {}).unref()
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const snapshot = JSON.parse(readFileSync(join(HERE, 'events.json'), 'utf8'))
  const server = createDemo(snapshot)
  const port = await freePort(Number(process.env.PORT) || 3000)
  server.on('error', (e) => { console.error(`Не удалось запустить сайт: ${e.message}`); process.exit(1) })
  server.on('listening', () => {
    const url = `http://localhost:${port}`
    console.log(`\n  Nearby, демо-версия: ${url}`)
    console.log(`  Событий: ${snapshot.events.length}, данные сохранены ${snapshot.taken_at.slice(0, 10)}`)
    console.log('  Для карты и афиш нужен интернет. Остановить: Ctrl+C\n')
    openBrowser(url)
  })
  server.listen(port, '127.0.0.1')
}
