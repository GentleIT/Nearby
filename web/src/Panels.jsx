import { useEffect, useState } from 'react'
import { api, CATEGORIES, fmtPrice, fmtTime } from './api.js'
import { Poster } from './Feed.jsx'

const TZ = 'Asia/Almaty'
const iso = (d) => d.toLocaleDateString('sv-SE', { timeZone: TZ })

// Быстрые периоды: [от, до] в датах Алматы
function quickRanges() {
  const now = new Date()
  const day = (n) => iso(new Date(+now + n * 864e5))
  const wd = new Date(now.toLocaleString('en-US', { timeZone: TZ })).getDay() // 0 = воскресенье
  const toSat = (6 - wd + 7) % 7
  return [
    ['Все', null],
    ['Сегодня', [day(0), day(0)]],
    ['Завтра', [day(1), day(1)]],
    ['Выходные', wd === 0 ? [day(0), day(0)] : [day(toSat), day(toSat + 1)]],
    ['Неделя', [day(0), day(6)]],
  ]
}

export function FilterBar({ filter, setFilter, range, setRange, layers, setLayers }) {
  const toggleCat = (c) => {
    const cur = new Set(filter.category)
    cur.has(c) ? cur.delete(c) : cur.add(c)
    setFilter({ ...filter, category: [...cur] })
  }
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)
  return (
    <div className="filterbar">
      <div className="seg">
        {quickRanges().map(([label, r]) => (
          <button key={label} className={same(range, r) ? 'on' : ''} onClick={() => setRange(r)}>{label}</button>
        ))}
      </div>
      <div className="chips">
        {Object.entries(CATEGORIES).map(([k, v]) => (
          <button key={k} className={filter.category.includes(k) ? 'chip on' : 'chip'} style={{ '--c': v.color }}
            onClick={() => toggleCat(k)}><span>{v.icon}</span>{v.label}</button>
        ))}
      </div>
      <div className="extras">
        <label className="toggle">
          <input type="checkbox" checked={filter.free} onChange={(e) => setFilter({ ...filter, free: e.target.checked })} />
          <span>Бесплатно</span>
        </label>
        <label className="cred-filter" title="Минимальная достоверность события">
          Надёжность ≥ {Math.round(filter.min_cred * 100)}%
          <input type="range" min="0" max="0.95" step="0.05" value={filter.min_cred}
            onChange={(e) => setFilter({ ...filter, min_cred: +e.target.value })} />
        </label>
        {layers && (
          <div className="layers">
            {[['uncertainty', 'Точность места'], ['heat', 'Теплокарта'], ['bursts', 'Всплески']].map(([k, l]) => (
              <label key={k} className="toggle small">
                <input type="checkbox" checked={layers[k]} onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} />
                <span>{l}</span>
              </label>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

export function Timeline({ days, range, setRange }) {
  if (!days.length) return null
  const max = Math.max(...days.map((d) => d.count))
  const key = (d) => d.day.slice(0, 10)
  const inRange = (d) => (!range || (key(d) >= range[0] && key(d) <= range[1]))
  const click = (d) => {
    const k = key(d)
    if (!range || range[0] !== range[1]) setRange([k, k])
    else if (range[0] === k) setRange(null)
    else setRange(k < range[0] ? [k, range[0]] : [range[0], k])
  }
  return (
    <div className="timeline">
      <div className="bars">
        {days.map((d) => (
          <button key={d.day} className={inRange(d) ? 'bar on' : 'bar'} onClick={() => click(d)}
            title={`${new Date(d.day).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' })}: ${d.count}`}>
            <i style={{ height: `${(d.count / max) * 100}%` }} />
            <span>{new Date(d.day).toLocaleDateString('ru-RU', { day: 'numeric' })}</span>
          </button>
        ))}
      </div>
    </div>
  )
}

export function EventList({ events, onSelect, selected }) {
  return (
    <ul className="list">
      {events.slice(0, 200).map((e) => {
        const cat = CATEGORIES[e.category] || CATEGORIES.other
        return (
          <li key={e.id} className={selected === e.id ? 'on' : ''} onClick={() => onSelect(e.id)}>
            <Poster event={e} className="thumb" />
            <div>
              <span className="tag" style={{ '--c': cat.color }}>{cat.label}</span>
              <b>{e.title}</b>
              <small>{fmtTime(e.starts_at)} · {e.place_name || 'место уточняется'}</small>
            </div>
          </li>
        )
      })}
      {!events.length && <li className="empty">Здесь пока ничего нет. Сдвиньте карту или смените фильтры.</li>}
    </ul>
  )
}

const PLATFORM = { telegram: 'Telegram', instagram: 'Instagram', threads: 'Threads', site: 'Сайт' }

export function EventDetail({ id, onClose, onShowOnMap }) {
  const [ev, setEv] = useState(null)
  useEffect(() => { setEv(null); api.event(id).then(setEv).catch(() => setEv(false)) }, [id])
  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])
  const cat = ev ? (CATEGORIES[ev.category] || CATEGORIES.other) : null
  return (
    <div className="overlay" onClick={onClose}>
      <div className="detail" onClick={(e) => e.stopPropagation()}>
        <button className="close" onClick={onClose} aria-label="Закрыть">×</button>
        {ev === null && <div className="detail-body"><div className="skeleton line" /><div className="skeleton line" /></div>}
        {ev === false && <div className="detail-body">Не удалось загрузить событие</div>}
        {ev && (
          <>
            <Poster event={ev} className="hero" />
            <div className="detail-body">
              <span className="tag" style={{ '--c': cat.color }}>{cat.icon} {cat.label}</span>
              <h2>{ev.title}</h2>
              <div className="facts">
                <div><span>🗓</span>{fmtTime(ev.starts_at)}{ev.ends_at && ` — ${fmtTime(ev.ends_at)}`}</div>
                <div><span>📍</span>{ev.place_name || 'место уточняется'}</div>
                <div><span>🎟</span>{fmtPrice(ev)}</div>
              </div>
              {ev.description && <p className="desc">{ev.description}</p>}
              <div className="actions">
                {ev.ticket_url && <a className="btn primary" href={ev.ticket_url} target="_blank" rel="noreferrer">Билеты</a>}
                {onShowOnMap && <button className="btn" onClick={onShowOnMap}>Показать на карте</button>}
              </div>
              <div className="scores">
                <div title="Вероятность, что событие реально: 1 − Π(1 − r·q) по независимым источникам">
                  <span>Достоверность</span><meter value={ev.credibility} min="0" max="1" /><b>{Math.round(ev.credibility * 100)}%</b>
                </div>
                <div title="Уверенность геокодирования и радиус неопределённости">
                  <span>Точность места</span><meter value={ev.geo_confidence} min="0" max="1" /><b>±{Math.round(ev.geo_radius_m)} м</b>
                </div>
              </div>
              <h3>Источники · {ev.sources?.length || 0}</h3>
              <ul className="sources">
                {ev.sources?.map((s) => (
                  <li key={s.post_id}>
                    <div><b>{PLATFORM[s.platform] || s.platform}</b> · {s.handle} · {fmtTime(s.published_at)}
                      {s.similarity != null && <span className="sim"> · сходство {Math.round(s.similarity * 100)}%</span>}</div>
                    <p>{s.excerpt}</p>
                    {s.url && <a href={s.url} target="_blank" rel="noreferrer">Открыть источник ↗</a>}
                  </li>
                ))}
              </ul>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

export function Chat({ onHighlight }) {
  const [msgs, setMsgs] = useState([{ who: 'bot', text: 'Спросите, например: «Куда сходить бесплатно в субботу вечером рядом с Арбатом?»' }])
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const send = async (e) => {
    e.preventDefault()
    if (!q.trim() || busy) return
    const question = q.trim()
    setMsgs((m) => [...m, { who: 'me', text: question }])
    setQ('')
    setBusy(true)
    try {
      const a = await api.chat(question)
      setMsgs((m) => [...m, { who: 'bot', text: a.text, ids: a.event_ids }])
    } catch {
      setMsgs((m) => [...m, { who: 'bot', text: 'Ассистент недоступен: проверьте, что запущен сервис pipeline-api и настроена языковая модель.' }])
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="chat">
      <div className="msgs">
        {msgs.map((m, i) => (
          <div key={i} className={`msg ${m.who}`}>
            {m.text}
            {m.ids?.length ? <button className="link" onClick={() => onHighlight(m.ids)}>Показать на карте ({m.ids.length})</button> : null}
          </div>
        ))}
        {busy && <div className="msg bot typing"><i /><i /><i /></div>}
      </div>
      <form onSubmit={send}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Вопрос ассистенту…" />
        <button disabled={busy} aria-label="Отправить">↑</button>
      </form>
    </div>
  )
}
