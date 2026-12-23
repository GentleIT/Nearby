import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import MapView from './MapView.jsx'
import Feed from './Feed.jsx'
import { Chat, EventDetail, EventList, FilterBar, Timeline } from './Panels.jsx'
import { api, subscribe } from './api.js'
import { Icon, Logo } from './icons.jsx'

// Точность квадродерева для теплокарты в зависимости от масштаба карты
const heatPrecision = (zoom) => Math.max(5, Math.min(11, Math.round(zoom - 4)))

function dayBounds(range) {
  const now = new Date()
  if (!range) return { from: now.toISOString(), to: new Date(+now + 30 * 864e5).toISOString() }
  return { from: `${range[0]}T00:00:00+05:00`, to: `${range[1]}T23:59:59+05:00` }
}

const EMPTY = { q: '', category: [], free: false, min_cred: 0 }

export default function App() {
  const [mode, setMode] = useState(() => localStorage.getItem('nearby:mode') || 'feed')
  const [filter, setFilter] = useState(EMPTY)
  const [range, setRange] = useState(null)
  const [view, setView] = useState(null) // { bbox, zoom } — только для карты
  const [layers, setLayers] = useState({ events: true, uncertainty: true, heat: false, bursts: true })
  const [mapEvents, setMapEvents] = useState([])
  const [feedEvents, setFeedEvents] = useState(null)
  const [heat, setHeat] = useState([])
  const [days, setDays] = useState([])
  const [bursts, setBursts] = useState([])
  const [stats, setStats] = useState(null)
  const [selected, setSelected] = useState(() => location.hash.match(/^#e\/(.+)$/)?.[1] || null)
  const [hover, setHover] = useState(null)
  const [highlight, setHighlight] = useState([])
  const [focus, setFocus] = useState(null)
  const [chatOpen, setChatOpen] = useState(false)
  const [tick, setTick] = useState(0)
  const [error, setError] = useState(null)

  useEffect(() => localStorage.setItem('nearby:mode', mode), [mode])

  // Ссылка на событие: #e/<id> — ею можно поделиться
  useEffect(() => {
    const want = selected ? `#e/${selected}` : ''
    if (location.hash !== want) history.replaceState(null, '', want || location.pathname)
  }, [selected])

  // Высота шапки: от неё отсчитываются «липкие» заголовки дней
  const head = useRef()
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => document.documentElement.style.setProperty('--head-h', `${e.target.offsetHeight}px`))
    ro.observe(head.current)
    return () => ro.disconnect()
  }, [])

  const filtered = filter.q !== '' || filter.category.length > 0 || filter.free || filter.min_cred > 0 || range !== null
  const reset = useCallback(() => { setFilter(EMPTY); setRange(null) }, [])

  const base = useMemo(() => ({
    ...dayBounds(range),
    category: filter.category,
    min_cred: filter.min_cred || undefined,
    free: filter.free || undefined,
    q: filter.q || undefined,
    limit: 500,
  }), [filter, range])

  // Лента: весь город
  useEffect(() => {
    if (mode !== 'feed') return
    const t = setTimeout(() => {
      api.events(base).then((ev) => { setFeedEvents(ev); setError(null) }).catch((e) => setError(String(e.message || e)))
    }, 200)
    return () => clearTimeout(t)
  }, [base, mode, tick])

  // Карта: видимая область, с задержкой, чтобы не дёргать API на каждое движение
  const timer = useRef()
  useEffect(() => {
    if (mode !== 'map' || !view) return
    clearTimeout(timer.current)
    timer.current = setTimeout(async () => {
      try {
        const p = { ...base, bbox: view.bbox }
        const [ev, hm] = await Promise.all([api.events(p), api.heatmap(p, heatPrecision(view.zoom))])
        setMapEvents(ev); setHeat(hm); setError(null)
      } catch (e) { setError(String(e.message || e)) }
    }, 250)
  }, [base, view, mode, tick])

  useEffect(() => {
    const { from, to, ...rest } = base // шкала времени: ближайшие 30 дней
    void from; void to
    api.timeline({ ...rest, ...dayBounds(null) }).then(setDays).catch(() => {})
  }, [filter, tick]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    api.bursts(24).then(setBursts).catch(() => {})
    api.stats().then(setStats).catch(() => {})
  }, [tick])

  // Живые обновления: конвейер сообщает о новых событиях через Redis → WebSocket
  useEffect(() => subscribe(() => setTick((t) => t + 1)), [])

  const onBounds = useCallback((bbox, zoom) => setView({ bbox, zoom }), [])
  const onSelect = useCallback((id) => setSelected(id), [])
  // Выбор в списке рядом с картой: приближаем к событию, карточка открывается сбоку
  const onPick = useCallback((id) => {
    const e = mapEvents.find((x) => x.id === id)
    setSelected(id); setHighlight([id])
    if (e) setFocus([[e.lon, e.lat]])
  }, [mapEvents])
  const showOnMap = useCallback((ids) => {
    const known = [...(feedEvents || []), ...mapEvents].filter((e) => ids.includes(e.id) && e.lon != null)
    setFocus(known.length ? known.map((e) => [e.lon, e.lat]) : null)
    setMode('map'); setSelected(null); setHighlight(ids)
  }, [feedEvents, mapEvents])

  const count = mode === 'feed' ? feedEvents?.length : mapEvents.length
  return (
    <div className={`app mode-${mode}`}>
      <div className="head" ref={head}>
        <header className="topbar">
          <a className="brand" href="/" onClick={(e) => { e.preventDefault(); reset(); setSelected(null) }}>
            <Logo />
            <div><b>Nearby</b><small>события Алматы</small></div>
          </a>
          <div className="switch" role="tablist" aria-label="Вид">
            <button role="tab" aria-selected={mode === 'feed'} onClick={() => setMode('feed')}><Icon name="feed" size={16} />Лента</button>
            <button role="tab" aria-selected={mode === 'map'} onClick={() => setMode('map')}><Icon name="map" size={16} />Карта</button>
          </div>
          <label className="search">
            <Icon name="search" size={18} />
            <input type="search" placeholder="Концерт, стендап, выставка, место…" value={filter.q} aria-label="Поиск"
              onChange={(e) => setFilter({ ...filter, q: e.target.value })} />
            {filter.q && <button className="clear" aria-label="Очистить" onClick={() => setFilter({ ...filter, q: '' })}><Icon name="close" size={14} /></button>}
          </label>
          {stats && (
            <div className="stats" title={stats.demo ? 'Сохранённые данные' : 'Данные обновляются автоматически'}>
              {!stats.demo && <span className="live" />} <span><b>{stats.upcoming}</b> впереди</span>
              <span><b>{stats.posts}</b> публикаций</span>
            </div>
          )}
          <button className="chat-btn" aria-expanded={chatOpen} onClick={() => setChatOpen(!chatOpen)}>
            <Icon name="sparkle" size={18} /><span>Ассистент</span>
          </button>
        </header>
        <FilterBar filter={filter} setFilter={setFilter} range={range} setRange={setRange}
          layers={mode === 'map' ? layers : null} setLayers={setLayers}
          count={count} filtered={filtered} onReset={reset} />
      </div>

      {stats?.demo && (
        <div className="demo-note">
          Демо-версия на сохранённых данных от {new Date(stats.taken_at).toLocaleDateString('ru-RU')}.
          {stats.shifted_days > 0 && ` Даты событий сдвинуты на ${stats.shifted_days} дн. вперёд, настоящие даты смотрите в источнике.`}
        </div>
      )}

      {error && <div className="error">Сервер недоступен: {error}. Проверьте, что запущен <code>docker compose up</code>.</div>}

      {mode === 'feed' ? (
        <Feed events={feedEvents} onSelect={onSelect} onShowOnMap={(id) => showOnMap([id])} onReset={reset} filtered={filtered} />
      ) : (
        <div className="mapwrap">
          <aside className="maplist">
            <div className="maplist-head">В видимой области <b>{mapEvents.length}</b></div>
            <EventList events={mapEvents} onSelect={onPick} selected={selected} onHover={setHover} />
          </aside>
          <main>
            <MapView events={mapEvents} heat={heat} bursts={bursts} highlight={highlight} hover={hover} focus={focus} layers={layers}
              onSelect={onSelect} onBounds={onBounds} />
            <Timeline days={days} range={range} setRange={setRange} />
            {selected && <EventDetail key={selected} id={selected} variant="sheet" onClose={() => setSelected(null)} />}
          </main>
        </div>
      )}

      {selected && mode === 'feed' && <EventDetail id={selected} onClose={() => setSelected(null)}
        onShowOnMap={() => showOnMap([selected])} />}

      <div className={`drawer ${chatOpen ? 'open' : ''}`} aria-hidden={!chatOpen}>
        <div className="drawer-head">
          <b><Icon name="sparkle" />Ассистент</b>
          <button onClick={() => setChatOpen(false)} aria-label="Закрыть"><Icon name="close" /></button>
        </div>
        <Chat onHighlight={showOnMap} />
      </div>
    </div>
  )
}
