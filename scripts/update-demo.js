// Обновить демо-версию: собрать сайт и сохранить события из запущенной полной версии.
// Нужны npm run full и интернет. Сами файлы demo/ хранятся в репозитории.
import { execSync } from 'node:child_process'
import { existsSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('..', import.meta.url))
const web = fileURLToPath(new URL('../web', import.meta.url))
const base = process.env.NEARBY_URL || 'http://localhost:8081'
const get = async (path) => {
  const r = await fetch(base + path)
  if (!r.ok) throw new Error(`${path}: ${r.status}`)
  return r.json()
}

const now = Date.now()
const range = `from=${new Date(now).toISOString()}&to=${new Date(now + 60 * 864e5).toISOString()}&limit=2000`
const { events } = await get(`/api/events?${range}`).catch((e) => {
  console.error(`Полная версия не отвечает (${base}): ${e.message}. Сначала запустите npm run full.`)
  process.exit(1)
})
if (!events.length) { console.error('В базе нет предстоящих событий, демо не обновлено.'); process.exit(1) }
const full = []
for (const e of events) full.push(await get(`/api/events/${e.id}`))
const { posts, sources } = await get('/api/stats')

if (!existsSync(`${web}/node_modules`)) execSync('npm ci --no-audit --no-fund', { cwd: web, stdio: 'inherit' })
execSync('npm run build -- --outDir ../demo/site --emptyOutDir', { cwd: web, stdio: 'inherit' })
writeFileSync(`${root}/demo/events.json`, JSON.stringify({ taken_at: new Date(now).toISOString(), stats: { posts, sources }, events: full }, null, 1))
console.log(`Сохранено событий: ${full.length}`)
