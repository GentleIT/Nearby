import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import MapView from './MapView.jsx'
import Feed from './Feed.jsx'
import { Chat, EventDetail, EventList, FilterBar, Timeline } from './Panels.jsx'
import { api, subscribe } from './api.js'

// Точность квадродерева для теплокарты в зависимости от масштаба карты
const heatPrecision = (zoom) => Math.max(5, Math.min(11, Math.round(zoom - 4)))

function dayBounds(range) {
  const now = new Date()
  if (!range) return { from: now.toISOString(), to: new Date(+now + 30 * 864e5).toISOString() }
  return { from: `${range[0]}T00:00:00+05:00`, to: `${range[1]}T23:59:59+05:00` }
}

export default function App() {
  const [mode, setMode] = useState(() => localStorage.getItem('nearby:mode') || 'feed')
  const [filter, setFilter] = useState({ q: '', category: [], free: false, min_cred: 0 })
  const [range, setRange] = useState(null)
  const [view, setView] = useState(null) // { bbox, zoom } — только для карты
  const [layers, setLayers] = useState({ events: true, uncertainty: true, heat: false, bursts: true })
  const [mapEvents, setMapEvents] = useState([])
  const [feedEvents, setFeedEvents] = useState(null)
  const [heat, setHeat] = useState([])
  const [days, setDays] = useState([])
  const [bursts, setBursts] = useState([])
  const [stats, setStats] = useState(null)
  const [selected, setSelected] = useState(null)
  const [highlight, setHighlight] = useState([])
  const [focus, setFocus] = useState(null)
  const [chatOpen, setChatOpen] = useState(false)
  const [tick, setTick] = useState(0)
  const [error, setError] = useState(null)

  useEffect(() => localStorage.setItem('nearby:mode', mode), [mode])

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
  const showOnMap = useCallback((ids) => {
    const known = [...(feedEvents || []), ...mapEvents].filter((e) => ids.includes(e.id) && e.lon != null)
    setFocus(known.length ? known.map((e) => [e.lon, e.lat]) : null)
    setMode('map'); setSelected(null); setHighlight(ids)
  }, [feedEvents, mapEvents])

  return (
    <div className={`app mode-${mode}`}>
      <header className="topbar">
        <div className="brand">
          <span className="logo">◉</span>
          <div><b>Nearby</b><small>события Алматы</small></div>
        </div>
        <div className="switch" role="tablist">
          <button role="tab" className={mode === 'feed' ? 'on' : ''} onClick={() => setMode('feed')}>Лента</button>
          <button role="tab" className={mode === 'map' ? 'on' : ''} onClick={() => setMode('map')}>Карта</button>
        </div>
        <input className="search" type="search" placeholder="Поиск: концерт, стендап, выставка…" value={filter.q}
          onChange={(e) => setFilter({ ...filter, q: e.target.value })} />
        {stats && (
          <div className="stats">
            <span><b>{stats.upcoming}</b> впереди</span>
            <span><b>{stats.posts}</b> публикаций</span>
          </div>
        )}
        <button className="chat-btn" onClick={() => setChatOpen(!chatOpen)}>✦ Ассистент</button>
      </header>

      <FilterBar filter={filter} setFilter={setFilter} range={range} setRange={setRange}
        layers={mode === 'map' ? layers : null} setLayers={setLayers} />

      {error && <div className="error">API недоступен: {error}</div>}

      {mode === 'feed' ? (
        <Feed events={feedEvents} onSelect={onSelect} onShowOnMap={(id) => showOnMap([id])} />
      ) : (
        <div className="mapwrap">
          <aside className="maplist">
            <div className="maplist-head">В этой области: {mapEvents.length}</div>
            <EventList events={mapEvents} onSelect={onSelect} selected={selected} />
          </aside>
          <main>
            <MapView events={mapEvents} heat={heat} bursts={bursts} highlight={highlight} focus={focus} layers={layers}
              onSelect={onSelect} onBounds={onBounds} />
            <Timeline days={days} range={range} setRange={setRange} />
          </main>
        </div>
      )}

      {selected && <EventDetail id={selected} onClose={() => setSelected(null)}
        onShowOnMap={mode === 'feed' ? () => showOnMap([selected]) : null} />}

      <div className={`drawer ${chatOpen ? 'open' : ''}`}>
        <div className="drawer-head"><b>✦ Ассистент</b><button onClick={() => setChatOpen(false)}>×</button></div>
        <Chat onHighlight={showOnMap} />
      </div>
    </div>
  )
}
