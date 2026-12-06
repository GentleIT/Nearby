import { useMemo } from 'react'
import { CATEGORIES, fmtPrice } from './api.js'

const TZ = 'Asia/Almaty'
const dayKey = (iso) => new Date(iso).toLocaleDateString('sv-SE', { timeZone: TZ }) // 2026-12-06
const clock = (iso) => new Date(iso).toLocaleTimeString('ru-RU', { timeZone: TZ, hour: '2-digit', minute: '2-digit' })
// 00:00 у афиш обычно значит «время не указано» (в schema.org только дата)
const time = (iso) => (clock(iso) === '00:00' ? 'весь день' : clock(iso))

function dayTitle(key) {
  const today = dayKey(new Date().toISOString())
  const tomorrow = dayKey(new Date(Date.now() + 864e5).toISOString())
  const d = new Date(`${key}T12:00:00+05:00`)
  const label = d.toLocaleDateString('ru-RU', { timeZone: TZ, day: 'numeric', month: 'long', weekday: 'long' })
  if (key === today) return { main: 'Сегодня', sub: label }
  if (key === tomorrow) return { main: 'Завтра', sub: label }
  const [wd, ...rest] = label.split(', ')
  return { main: rest.join(', ') || label, sub: wd }
}

// Событие, начавшееся раньше (выставка идёт месяц), показываем в дне «сегодня»
function groupByDay(events) {
  const today = dayKey(new Date().toISOString())
  const groups = new Map()
  for (const e of events) {
    let k = dayKey(e.starts_at)
    if (k < today) k = today
    if (!groups.has(k)) groups.set(k, [])
    groups.get(k).push(e)
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b))
}

export function Poster({ event, className = '' }) {
  const cat = CATEGORIES[event.category] || CATEGORIES.other
  if (event.image_url) {
    return (
      <div className={`poster ${className}`}>
        <img src={event.image_url} alt="" loading="lazy" referrerPolicy="no-referrer"
          onError={(e) => { e.currentTarget.style.display = 'none' }} />
        <div className="poster-fallback" style={{ '--c': cat.color }}><span>{cat.icon}</span></div>
      </div>
    )
  }
  return (
    <div className={`poster ${className}`}>
      <div className="poster-fallback" style={{ '--c': cat.color }}><span>{cat.icon}</span></div>
    </div>
  )
}

function Card({ e, onSelect, onShowOnMap }) {
  const cat = CATEGORIES[e.category] || CATEGORIES.other
  return (
    <article className="card-ev" onClick={() => onSelect(e.id)}>
      <Poster event={e} />
      <div className="card-ev-body">
        <div className="card-ev-meta">
          <span className="tag" style={{ '--c': cat.color }}>{cat.label}</span>
          <span className="when">{time(e.starts_at)}</span>
        </div>
        <h3>{e.title}</h3>
        <div className="place">📍 {e.place_name || 'место уточняется'}</div>
        <div className="card-ev-foot">
          <span className={e.is_free ? 'price free' : 'price'}>{fmtPrice(e)}</span>
          <span className="cred" title="Достоверность: насколько независимые источники подтверждают событие">
            <i style={{ width: `${Math.round(e.credibility * 100)}%` }} />
          </span>
          <button className="ghost" title="Показать на карте"
            onClick={(ev) => { ev.stopPropagation(); onShowOnMap(e.id) }}>🗺</button>
        </div>
      </div>
    </article>
  )
}

export default function Feed({ events, onSelect, onShowOnMap }) {
  const groups = useMemo(() => groupByDay(events || []), [events])
  if (events === null) {
    return <div className="feed"><div className="grid">{Array.from({ length: 8 }, (_, i) => <div key={i} className="card-ev skeleton" />)}</div></div>
  }
  if (!events.length) {
    return <div className="feed empty"><div>🔍</div><p>По этим фильтрам событий не нашлось.<br />Попробуйте убрать категорию или расширить даты.</p></div>
  }
  return (
    <div className="feed">
      {groups.map(([key, list]) => {
        const t = dayTitle(key)
        return (
          <section key={key}>
            <h2 className="day"><span>{t.main}</span><small>{t.sub} · {list.length}</small></h2>
            <div className="grid">
              {list.map((e) => <Card key={e.id} e={e} onSelect={onSelect} onShowOnMap={onShowOnMap} />)}
            </div>
          </section>
        )
      })}
    </div>
  )
}
