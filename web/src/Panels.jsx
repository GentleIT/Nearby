import { useEffect, useState } from 'react'
import { api, CATEGORIES, downloadIcs, fmtPrice, fmtTime } from './api.js'
import { Poster, Verified } from './Feed.jsx'
import { Icon } from './icons.jsx'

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

const LAYERS = [['uncertainty', 'Точность места'], ['heat', 'Теплокарта активности'], ['bursts', 'Всплески упоминаний']]

export function FilterBar({ filter, setFilter, range, setRange, layers, setLayers, count, filtered, onReset }) {
  const [layersOpen, setLayersOpen] = useState(false)
  const toggleCat = (c) => {
    const cur = new Set(filter.category)
    cur.has(c) ? cur.delete(c) : cur.add(c)
    setFilter({ ...filter, category: [...cur] })
  }
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)
  const verified = filter.min_cred >= 0.7
  return (
    <div className="filterbar">
      <div className="filterrow">
        <div className="seg scroll" role="group" aria-label="Даты">
          {quickRanges().map(([label, r]) => (
            <button key={label} aria-pressed={same(range, r)} onClick={() => setRange(r)}>{label}</button>
          ))}
        </div>
        <span className="vsep" />
        <button className="pill" aria-pressed={filter.free} onClick={() => setFilter({ ...filter, free: !filter.free })}>
          <Icon name="wallet" size={15} />Бесплатно
        </button>
        <button className="pill" aria-pressed={verified} title="Подтверждённые надёжным сайтом или несколькими источниками"
          onClick={() => setFilter({ ...filter, min_cred: verified ? 0 : 0.7 })}>
          <Icon name="shield" size={15} />Только проверенные
        </button>
        <div className="filterrow-end">
          {count != null && <span className="count"><b>{count}</b> {plural(count, 'событие', 'события', 'событий')}</span>}
          {filtered && <button className="link-btn" onClick={onReset}><Icon name="reset" size={15} />Сбросить</button>}
          {layers && (
            <div className="popwrap">
              <button className="pill" aria-expanded={layersOpen} onClick={() => setLayersOpen(!layersOpen)}>
                <Icon name="layers" size={15} />Слои
              </button>
              {layersOpen && (
                <div className="popover" onMouseLeave={() => setLayersOpen(false)}>
                  {LAYERS.map(([k, l]) => (
                    <label key={k} className="check">
                      <input type="checkbox" checked={layers[k]} onChange={(e) => setLayers({ ...layers, [k]: e.target.checked })} />
                      <span>{l}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
      <div className="chips scroll" role="group" aria-label="Категории">
        {Object.entries(CATEGORIES).map(([k, v]) => (
          <button key={k} className="chip" aria-pressed={filter.category.includes(k)} style={{ '--c': v.color }}
            onClick={() => toggleCat(k)}><i />{v.label}</button>
        ))}
      </div>
    </div>
  )
}

export const plural = (n, one, few, many) => {
  const m10 = n % 10, m100 = n % 100
  return m10 === 1 && m100 !== 11 ? one : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? few : many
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

export function EventList({ events, onSelect, selected, onHover = () => {} }) {
  return (
    <ul className="list">
      {events.slice(0, 200).map((e) => {
        const cat = CATEGORIES[e.category] || CATEGORIES.other
        return (
          <li key={e.id} className={selected === e.id ? 'on' : ''} onClick={() => onSelect(e.id)}
            onMouseEnter={() => onHover(e.id)} onMouseLeave={() => onHover(null)}>
            <Poster event={e} className="thumb" />
            <div>
              <span className="tag" style={{ '--c': cat.color }}>{cat.label}</span>
              <b>{e.title}</b>
              <small>{fmtTime(e.starts_at)} · {e.place_name || 'место уточняется'}</small>
              {e.is_free ? <small className="free">Бесплатно</small> : null}
            </div>
          </li>
        )
      })}
      {!events.length && <li className="empty">В этой части карты событий нет. Отдалите карту или смените фильтры.</li>}
    </ul>
  )
}

const PLATFORM = { telegram: 'Telegram', instagram: 'Instagram', threads: 'Threads', site: 'Сайт' }

function Score({ label, value, text, hint }) {
  return (
    <div className="score" title={hint}>
      <span>{label}</span>
      <div className="meter"><i style={{ width: `${Math.max(4, Math.round(value * 100))}%` }} /></div>
      <b>{text}</b>
    </div>
  )
}

export function EventDetail({ id, onClose, onShowOnMap, variant = 'modal' }) {
  const [ev, setEv] = useState(null)
  const [toast, setToast] = useState(null)
  useEffect(() => { setEv(null); api.event(id).then(setEv).catch(() => setEv(false)) }, [id])
  useEffect(() => {
    const esc = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(null), 2200); return () => clearTimeout(t) } }, [toast])
  const share = async () => {
    const url = `${location.origin}/#e/${id}`
    try {
      if (navigator.share) await navigator.share({ title: ev.title, url })
      else { await navigator.clipboard.writeText(url); setToast('Ссылка скопирована') }
    } catch { /* пользователь закрыл окно «Поделиться» */ }
  }
  const cat = ev ? (CATEGORIES[ev.category] || CATEGORIES.other) : null
  const panel = (
    <div className={`detail ${variant}`} role="dialog" aria-modal={variant === 'modal'} aria-label={ev?.title || 'Событие'}
      onClick={(e) => e.stopPropagation()}>
      <button className="close" onClick={onClose} aria-label="Закрыть"><Icon name="close" /></button>
      {ev === null && <div className="detail-body"><div className="skeleton hero-sk" /><div className="skeleton line" /><div className="skeleton line short" /></div>}
      {ev === false && <div className="detail-body">Не удалось загрузить событие</div>}
      {ev && (
        <>
          <Poster event={ev} className="hero" />
          <div className="detail-body">
            <div className="detail-tags">
              <span className="tag" style={{ '--c': cat.color }}>{cat.label}</span>
              <Verified e={ev} />
            </div>
            <h2>{ev.title}</h2>
            <div className="facts">
              <div><span><Icon name="calendar" /></span><div><b>{fmtTime(ev.starts_at)}{ev.ends_at && ` — ${fmtTime(ev.ends_at)}`}</b><small>Дата и время</small></div></div>
              <div><span><Icon name="pin" /></span><div><b>{ev.place_name || 'Место уточняется'}</b><small>Место</small></div></div>
              <div><span><Icon name="ticket" /></span><div><b className={ev.is_free ? 'free' : ''}>{fmtPrice(ev)}</b><small>Стоимость</small></div></div>
            </div>
            <div className="actions">
              {ev.ticket_url && <a className="btn primary" href={ev.ticket_url} target="_blank" rel="noreferrer"><Icon name="ticket" />Купить билет</a>}
              <button className="btn" onClick={() => downloadIcs(ev)}><Icon name="calendarPlus" />В календарь</button>
              <button className="btn" onClick={share}><Icon name="share" />Поделиться</button>
              {onShowOnMap && <button className="btn" onClick={onShowOnMap}><Icon name="map" />На карте</button>}
            </div>
            {ev.description && <p className="desc">{ev.description}</p>}
            <h3>Насколько можно доверять</h3>
            <div className="scores">
              <Score label="Достоверность" value={ev.credibility} text={`${Math.round(ev.credibility * 100)}%`}
                hint="Вероятность, что событие реально: 1 − Π(1 − r·q) по независимым источникам" />
              <Score label="Точность места" value={ev.geo_confidence} text={`±${Math.round(ev.geo_radius_m)} м`}
                hint="Уверенность геокодирования и радиус неопределённости" />
            </div>
            <h3>Источники <em>{ev.sources?.length || 0}</em></h3>
            <ul className="sources">
              {ev.sources?.map((s) => (
                <li key={s.post_id}>
                  <div className="src-head"><b>{PLATFORM[s.platform] || s.platform}</b><span>{s.handle}</span><span>{fmtTime(s.published_at)}</span>
                    {s.similarity != null && <span className="sim">сходство {Math.round(s.similarity * 100)}%</span>}</div>
                  <p>{s.excerpt}</p>
                  {s.url && <a href={s.url} target="_blank" rel="noreferrer">Открыть источник ↗</a>}
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
      {toast && <div className="toast">{toast}</div>}
    </div>
  )
  return variant === 'modal' ? <div className="overlay" onClick={onClose}>{panel}</div> : panel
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
            {m.ids?.length ? <button className="link" onClick={() => onHighlight(m.ids)}><Icon name="map" size={14} />Показать на карте · {m.ids.length}</button> : null}
          </div>
        ))}
        {busy && <div className="msg bot typing"><i /><i /><i /></div>}
      </div>
      {msgs.length === 1 && (
        <div className="suggest">
          {['Что сегодня бесплатно?', 'Концерты на выходных', 'Куда сходить с детьми?'].map((t) => (
            <button key={t} onClick={() => setQ(t)}>{t}</button>
          ))}
        </div>
      )}
      <form onSubmit={send}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Вопрос ассистенту…" />
        <button disabled={busy || !q.trim()} aria-label="Отправить"><Icon name="send" /></button>
      </form>
    </div>
  )
}
