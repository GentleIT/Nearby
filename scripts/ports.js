// Свободен ли порт. Одной попытки занять его мало: Windows разрешает слушать 127.0.0.1:8081,
// даже если 0.0.0.0:8081 уже держит другая программа, поэтому сначала пробуем подключиться.
import { connect, createServer } from 'node:net'

const answers = (port, host) => new Promise((resolve) => {
  const s = connect({ port, host })
  const done = (v) => { s.destroy(); resolve(v) }
  s.setTimeout(1000, () => done(false))
  s.once('connect', () => done(true))
  s.once('error', () => done(false))
})

const canListen = (port) => new Promise((resolve) => {
  const s = createServer()
  s.once('error', () => resolve(false)) // занят или зарезервирован Hyper-V
  s.listen(port, '127.0.0.1', () => s.close(() => resolve(true)))
})

export async function isFree(port) {
  if (await answers(port, '127.0.0.1') || await answers(port, '::1')) return false
  return canListen(port)
}

export async function freePort(from, taken = new Set()) {
  for (let port = from; port < from + 100; port++) {
    if (!taken.has(port) && await isFree(port)) return port
  }
  throw new Error(`нет свободного порта рядом с ${from}`)
}
