import { useMemo } from 'react'
import { CATEGORIES, fmtPrice, hasTime } from './api.js'
import { Icon } from './icons.jsx'

const TZ = 'Asia/Almaty'
const dayKey = (iso) => new Date(iso).toLocaleDateString('sv-SE', { timeZone: TZ }) // 2026-12-06
const clock = (iso) => new Date(iso).toLocaleTimeString('ru-RU', { timeZone: TZ, hour: '2-digit', minute: '2-digit' })
const time = (iso) => (hasTime(iso) ? clock(iso) : 'весь день')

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
  return (
    <div className={`poster ${className}`} style={{ '--c': cat.color }}>
      <div className="poster-fallback"><span>{cat.icon}</span></div>
      {event.image_url && (
        <img src={event.image_url} alt="" loading="lazy" referrerPolicy="no-referrer"
          onError={(e) => { e.currentTarget.style.display = 'none' }} />
      )}
    </div>
  )
}

// Бейдж «проверено»: событие подтверждено надёжным сайтом или несколькими источниками
export function Verified({ e, compact = false }) {
  if (e.credibility < 0.7) return null
  const n = e.source_count || 1
  const title = `Достоверность ${Math.round(e.credibility * 100)}%: ${n} ${n === 1 ? 'источник' : n < 5 ? 'источника' : 'источников'}`
  return (
    <span className="verified" title={title}>
      <Icon name="shield" size={14} />{compact ? null : (n > 1 ? `${n} ${n < 5 ? 'источника' : 'источников'}` : 'Проверено')}
    </span>
  )
}

// Дата на афише. Для уже идущих событий (выставка с ноября) — «до 13 дек», а не дата начала
function DateBadge({ e }) {
  const today = dayKey(new Date().toISOString())
  const ongoing = dayKey(e.starts_at) < today
  const d = new Date(ongoing && e.ends_at ? e.ends_at : e.starts_at)
  const day = d.toLocaleDateString('ru-RU', { timeZone: TZ, day: 'numeric' })
  const mon = d.toLocaleDateString('ru-RU', { timeZone: TZ, month: 'short' }).replace('.', '')
  if (ongoing && !e.ends_at) return <div className="datebadge now"><b>●</b><span>идёт</span></div>
  return (
    <div className={ongoing ? 'datebadge now' : 'datebadge'} title={ongoing ? 'Уже идёт' : undefined}>
      {ongoing && <small>до</small>}
      <b>{day}</b>
      <span>{mon}</span>
    </div>
  )
}

function Card({ e, onSelect, onShowOnMap }) {
  const cat = CATEGORIES[e.category] || CATEGORIES.other
  const open = () => onSelect(e.id)
  return (
    <article className="card-ev" tabIndex={0} onClick={open}
      onKeyDown={(ev) => (ev.key === 'Enter' || ev.key === ' ') && (ev.preventDefault(), open())}>
      <div className="card-ev-media">
        <Poster event={e} />
        <DateBadge e={e} />
        {e.is_free && <span className="pill-free">Бесплатно</span>}
      </div>
      <div className="card-ev-body">
        <div className="card-ev-meta">
          <span className="tag" style={{ '--c': cat.color }}>{cat.label}</span>
          <span className="when"><Icon name="clock" size={14} />{time(e.starts_at)}</span>
        </div>
        <h3>{e.title}</h3>
        <div className="place"><Icon name="pin" size={14} /><span>{e.place_name || 'место уточняется'}</span></div>
        <div className="card-ev-foot">
          <span className={e.is_free ? 'price free' : 'price'}>{fmtPrice(e)}</span>
          <Verified e={e} compact />
          <button className="icon-btn" title="Показать на карте" aria-label="Показать на карте"
            onClick={(ev) => { ev.stopPropagation(); onShowOnMap(e.id) }}><Icon name="map" size={16} /></button>
        </div>
      </div>
    </article>
  )
}

export default function Feed({ events, onSelect, onShowOnMap, onReset, filtered }) {
  const groups = useMemo(() => groupByDay(events || []), [events])
  if (events === null) {
    return <div className="feed"><div className="grid">{Array.from({ length: 8 }, (_, i) => <div key={i} className="card-ev skeleton" />)}</div></div>
  }
  if (!events.length) {
    return (
      <div className="feed empty">
        <div className="empty-ill"><Icon name="search" size={36} /></div>
        <h2>Ничего не нашлось</h2>
        <p>По этим фильтрам событий нет. Попробуйте другие даты или категории.</p>
        {filtered && <button className="btn primary" onClick={onReset}><Icon name="reset" />Сбросить фильтры</button>}
      </div>
    )
  }
  return (
    <div className="feed">
      {groups.map(([key, list]) => {
        const t = dayTitle(key)
        return (
          <section key={key}>
            <h2 className="day"><span>{t.main}</span><small>{t.sub}</small><em>{list.length}</em></h2>
            <div className="grid">
              {list.map((e) => <Card key={e.id} e={e} onSelect={onSelect} onShowOnMap={onShowOnMap} />)}
            </div>
          </section>
        )
      })}
    </div>
  )
}
