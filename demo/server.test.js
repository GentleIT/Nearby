import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createServer } from 'node:http'
import { freePort } from '../scripts/ports.js'
import { createDemo, heatmap, select, shiftSnapshot, timeline } from './server.js'

const ev = (o) => ({ id: 'a', title: 'Концерт', category: 'concert', lat: 43.24, lon: 76.93, credibility: 0.9,
  starts_at: '2026-12-26T14:00:00Z', sources: [], ...o })
const now = Date.parse('2026-12-23T07:00:00Z')
const p = (o) => new URLSearchParams(o)

test('даты сдвигаются на целые недели', () => {
  const snap = { taken_at: '2026-12-23T07:00:00Z', events: [ev({ ends_at: '2026-12-26T16:00:00Z' })] }
  assert.equal(shiftSnapshot(snap, now + 6 * 864e5).shifted_days, 0)
  const s = shiftSnapshot(snap, now + 15 * 864e5)
  assert.equal(s.shifted_days, 14)
  assert.equal(s.events[0].starts_at, '2027-01-09T14:00:00.000Z')
  assert.equal(s.events[0].ends_at, '2027-01-09T16:00:00.000Z')
})

test('фильтры', () => {
  const list = [ev(), ev({ id: 'b', title: 'Лекция', category: 'lecture', is_free: true, credibility: 0.5, lon: 77.1 }),
    ev({ id: 'old', starts_at: '2026-12-01T10:00:00Z' }),
    ev({ id: 'long', starts_at: '2026-12-01T10:00:00Z', ends_at: '2026-12-30T10:00:00Z' })]
  const ids = (o) => select(list, p(o), now).map((e) => e.id)
  assert.deepEqual(ids({}), ['long', 'a', 'b'])
  assert.deepEqual(ids({ category: 'lecture' }), ['b'])
  assert.deepEqual(ids({ free: 'true' }), ['b'])
  assert.deepEqual(ids({ min_cred: '0.7' }), ['long', 'a'])
  assert.deepEqual(ids({ q: 'лекц' }), ['b'])
  assert.deepEqual(ids({ bbox: '77,43,77.2,43.4' }), ['b'])
})

test('теплокарта и шкала времени', () => {
  const cells = heatmap([ev(), ev({ id: 'b' })], 8)
  assert.equal(cells.length, 1)
  assert.equal(cells[0].count, 2)
  // 20:00 UTC — уже следующий день в Алматы
  assert.deepEqual(timeline([ev({ starts_at: '2026-12-26T20:00:00Z' })]), [{ day: '2026-12-27T00:00:00Z', count: 1 }])
})

test('HTTP: сайт, API, выход за пределы папки', async () => {
  const taken = new Date().toISOString()
  const server = createDemo({ taken_at: taken, stats: { posts: 5, sources: 1 }, events: [ev({ starts_at: new Date(Date.now() + 864e5).toISOString() })] })
  await new Promise((r) => server.listen(0, '127.0.0.1', r))
  const base = `http://127.0.0.1:${server.address().port}`
  try {
    assert.match(await (await fetch(base)).text(), /id="root"/)
    assert.equal((await (await fetch(`${base}/api/events`)).json()).count, 1)
    assert.deepEqual((await (await fetch(`${base}/api/events/a`)).json()).sources, [])
    assert.equal((await fetch(`${base}/api/events/nope`)).status, 404)
    assert.equal((await (await fetch(`${base}/api/stats`)).json()).demo, true)
    assert.notEqual((await fetch(`${base}/..%2f..%2fpackage.json`)).status, 200)
  } finally { server.closeAllConnections?.(); server.close() }
})

test('занятый порт пропускается, даже если его держит 0.0.0.0', async () => {
  const busy = createServer()
  await new Promise((r) => busy.listen(0, '0.0.0.0', r))
  const { port } = busy.address()
  try { assert.notEqual(await freePort(port), port) } finally { busy.close() }
})
