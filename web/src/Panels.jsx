import { useEffect, useState } from 'react'
import { api, CATEGORIES, fmtPrice, fmtTime } from './api.js'

export function Filters({ filter, setFilter, layers, setLayers, stats }) {
  const toggleCat = (c) => {
    const cur = new Set(filter.category)
    cur.has(c) ? cur.delete(c) : cur.add(c)
    setFilter({ ...filter, category: [...cur] })
  }
  return (
    <div className="panel">
      <h1>Nearby <span>Алматы</span></h1>
      {stats && (
        <div className="stats">
          <div><b>{stats.upcoming}</b>предстоящих</div>
          <div><b>{stats.posts}</b>публикаций</div>
          <div><b>{stats.sources}</b>источников</div>
        </div>
      )}
      <input className="search" placeholder="Поиск по названию…" value={filter.q}
        onChange={(e) => setFilter({ ...filter, q: e.target.value })} />
      <div className="chips">
        {Object.entries(CATEGORIES).map(([k, v]) => (
          <button key={k} className={filter.category.includes(k) ? 'chip on' : 'chip'}
            style={{ '--c': v.color }} onClick={() => toggleCat(k)}>{v.label}</button>
        ))}
      </div>
      <label className="row">
        <input type="checkbox" checked={filter.free} onChange={(e) => setFilter({ ...filter, free: e.target.checked })} />
        только бесплатные
      </label>
      <label className="row">
        Достоверность ≥ {Math.round(filter.min_cred * 100)}%
        <input type="range" min="0" max="0.95" step="0.05" value={filter.min_cred}
          onChange={(e) => setFilter({ ...filter, min_cred: +e.target.value })} />
      </label>
      <div className="layers">
        {[['events', 'События'], ['uncertainty', 'Неточность места'], ['heat', 'Теплокарта'], ['bursts', 'Всплески']].map(([k, l]) => (
          <label key={k} className="row">
            <input type="checkbox" checked={layers[k]} onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} /> {l}
          </label>
        ))}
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
            <span>{new Date(d.day).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' })}</span>
          </button>
        ))}
      </div>
      <div className="hint">{range ? `${range[0]} — ${range[1]} (нажмите ещё раз, чтобы сбросить)` : 'Нажмите на день, затем на второй, чтобы выбрать период'}</div>
    </div>
  )
}

export function EventList({ events, onSelect }) {
  return (
    <ul className="list">
      {events.slice(0, 100).map((e) => (
        <li key={e.id} onClick={() => onSelect(e.id)}>
          <i style={{ background: CATEGORIES[e.category]?.color }} />
          <div>
            <b>{e.title}</b>
            <small>{fmtTime(e.starts_at)} · {e.place_name || 'место уточняется'}</small>
          </div>
        </li>
      ))}
      {!events.length && <li className="empty">В этой области ничего не найдено</li>}
    </ul>
  )
}

const PLATFORM = { telegram: 'Telegram', instagram: 'Instagram', threads: 'Threads', site: 'Сайт' }

export function EventCard({ id, onClose }) {
  const [ev, setEv] = useState(null)
  useEffect(() => { setEv(null); api.event(id).then(setEv).catch(() => setEv(false)) }, [id])
  if (ev === null) return <div className="card">Загрузка…</div>
  if (ev === false) return <div className="card">Не удалось загрузить событие <button onClick={onClose}>×</button></div>
  return (
    <div className="card">
      <button className="close" onClick={onClose}>×</button>
      <div className="cat" style={{ color: CATEGORIES[ev.category]?.color }}>{CATEGORIES[ev.category]?.label}</div>
      <h2>{ev.title}</h2>
      <p className="meta">{fmtTime(ev.starts_at)}{ev.ends_at && ` — ${fmtTime(ev.ends_at)}`}<br />
        {ev.place_name || 'место уточняется'} · {fmtPrice(ev)}</p>
      {ev.description && <p>{ev.description}</p>}
      <div className="scores">
        <div title="Вероятность, что событие реально: 1 − Π(1 − r·q) по независимым источникам">
          Достоверность <meter value={ev.credibility} min="0" max="1" /> {Math.round(ev.credibility * 100)}%
        </div>
        <div title="Уверенность геокодирования и радиус неопределённости">
          Точность места <meter value={ev.geo_confidence} min="0" max="1" /> ±{Math.round(ev.geo_radius_m)} м
        </div>
      </div>
      {ev.ticket_url && <a className="ticket" href={ev.ticket_url} target="_blank" rel="noreferrer">Билеты</a>}
      <h3>Источники ({ev.sources?.length || 0})</h3>
      <ul className="sources">
        {ev.sources?.map((s) => (
          <li key={s.post_id}>
            <b>{PLATFORM[s.platform] || s.platform}</b> · {s.handle} · {fmtTime(s.published_at)}
            {s.similarity != null && <span className="sim"> сходство {Math.round(s.similarity * 100)}%</span>}
            <p>{s.excerpt}</p>
            {s.url && <a href={s.url} target="_blank" rel="noreferrer">открыть</a>}
          </li>
        ))}
      </ul>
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
      onHighlight(a.event_ids || [])
    } catch {
      setMsgs((m) => [...m, { who: 'bot', text: 'Ассистент недоступен: проверьте, что запущен сервис pipeline-api и задан ключ Claude API.' }])
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="chat">
      <div className="msgs">
        {msgs.map((m, i) => (
          <div key={i} className={`msg ${m.who}`} onClick={() => m.ids?.length && onHighlight(m.ids)}>
            {m.text}{m.ids?.length ? <small> · показать на карте ({m.ids.length})</small> : null}
          </div>
        ))}
        {busy && <div className="msg bot">Ищу…</div>}
      </div>
      <form onSubmit={send}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Вопрос ассистенту…" />
        <button disabled={busy}>→</button>
      </form>
    </div>
  )
}
