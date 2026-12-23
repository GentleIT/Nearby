// Полная версия через Docker: проверяет Docker, подбирает свободные порты, запускает и ждёт сайт.
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { openBrowser } from '../demo/server.js'
import { freePort } from './ports.js'

const cwd = fileURLToPath(new URL('..', import.meta.url))
const docker = (args, opts = {}) => spawnSync('docker', args, { cwd, encoding: 'utf8', ...opts })
const fail = (msg) => { console.error(`\n${msg}\n`); process.exit(1) }

const ping = docker(['info', '--format', '{{.ServerVersion}}'], { timeout: 20000 })
if (ping.error?.code === 'ENOENT') fail('Docker не установлен. Скачайте Docker Desktop: https://www.docker.com/products/docker-desktop/\nБез Docker работает демо-версия: npm start')
if (ping.status !== 0 || !ping.stdout.trim()) fail('Docker не запущен. Откройте Docker Desktop, дождитесь «Engine running» и повторите команду.\nБез Docker работает демо-версия: npm start')

if (process.argv[2] === 'stop') process.exit(docker(['compose', 'down'], { stdio: 'inherit' }).status ?? 1)

// Порт, на котором уже работает наш контейнер, не меняем
const published = (service, inner) => {
  const r = docker(['compose', 'port', service, String(inner)])
  return r.status === 0 ? Number(r.stdout.trim().split(':').pop()) || null : null
}
const PORTS = [['WEB_HOST_PORT', 'web', 80, 8081], ['API_HOST_PORT', 'api', 8080, 8080],
  ['DB_HOST_PORT', 'db', 5432, 5432], ['REDIS_HOST_PORT', 'redis', 6379, 16379]]
async function pickPorts() {
  const env = { ...process.env }
  const taken = new Set()
  for (const [name, service, inner, def] of PORTS) {
    const port = published(service, inner) || await freePort(Number(process.env[name]) || def, taken)
    taken.add(port)
    env[name] = String(port)
  }
  return env
}

// Без --build Docker собирает только недостающие образы: повторный запуск быстрый и не требует сети
const args = ['compose', 'up', '-d', ...(process.argv[2] === 'build' ? ['--build'] : [])]
console.log('Запускаю сервисы. Первый раз это займёт 10–20 минут: скачиваются и собираются образы.')
let env = await pickPorts()
if (docker(args, { env, stdio: 'inherit' }).status !== 0) {
  // Чаще всего порт перехватила другая программа: снимаем контейнеры (данные в томах остаются) и выбираем порты заново
  console.log('\nНе получилось с первого раза, выбираю порты заново.')
  docker(['compose', 'down'], { stdio: 'inherit' })
  env = await pickPorts()
  if (docker(args, { env, stdio: 'inherit' }).status !== 0) fail('Docker не смог запустить сервисы, причина в сообщении выше.')
}

const url = `http://localhost:${env.WEB_HOST_PORT}`
for (let i = 0; i < 60; i++) {
  if (await fetch(`${url}/api/health`).then((r) => r.ok, () => false)) {
    console.log(`\n  Nearby, полная версия: ${url}\n  Остановить: npm run full:stop\n  В новой базе события появятся через несколько минут после первого сбора.\n`)
    openBrowser(url)
    process.exit(0)
  }
  await new Promise((r) => setTimeout(r, 2000))
}
fail(`Сервисы запущены, но сайт не отвечает: ${url}. Посмотрите ошибки: docker compose logs --tail 50`)
