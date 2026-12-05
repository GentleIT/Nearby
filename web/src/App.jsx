import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import MapView from './MapView.jsx'
import { Chat, EventCard, EventList, Filters, Timeline } from './Panels.jsx'
import { api, subscribe } from './api.js'

// Точность квадродерева для теплокарты в зависимости от масштаба карты
const heatPrecision = (zoom) => Math.max(5, Math.min(11, Math.round(zoom - 4)))

function dayBounds(range) {
  const now = new Date()
  if (!range) return { from: now.toISOString(), to: new Date(+now + 30 * 864e5).toISOString() }
  return { from: `${range[0]}T00:00:00+05:00`, to: `${range[1]}T23:59:59+05:00` }
}

export default function App() {
  const [filter, setFilter] = useState({ q: '', category: [], free: false, min_cred: 0 })
  const [range, setRange] = useState(null)
  const [view, setView] = useState(null) // { bbox, zoom }
  const [layers, setLayers] = useState({ events: true, uncertainty: true, heat: false, bursts: true })
  const [events, setEvents] = useState([])
  const [heat, setHeat] = useState([])
  const [days, setDays] = useState([])
  const [bursts, setBursts] = useState([])
  const [stats, setStats] = useState(null)
  const [selected, setSelected] = useState(null)
  const [highlight, setHighlight] = useState([])
  const [tab, setTab] = useState('list')
  const [tick, setTick] = useState(0)
  const [error, setError] = useState(null)

  const params = useMemo(() => ({
    ...dayBounds(range),
    bbox: view?.bbox,
    category: filter.category,
    min_cred: filter.min_cred || undefined,
    free: filter.free || undefined,
    q: filter.q || undefined,
    limit: 500,
  }), [filter, range, view])

  // Запросы с задержкой, чтобы не дёргать API на каждое движение карты
  const timer = useRef()
  useEffect(() => {
    if (!view) return
    clearTimeout(timer.current)
    timer.current = setTimeout(async () => {
      try {
        const [ev, hm] = await Promise.all([api.events(params), api.heatmap(params, heatPrecision(view.zoom))])
        setEvents(ev || []); setHeat(hm || []); setError(null)
      } catch (e) { setError(String(e.message || e)) }
    }, 250)
  }, [params, tick]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const { bbox, from, to, ...rest } = params // шкала времени: весь город, ближайшие 30 дней
    void bbox; void from; void to
    api.timeline({ ...rest, ...dayBounds(null) }).then((d) => setDays(d || [])).catch(() => {})
  }, [filter, tick]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    api.bursts(24).then((b) => setBursts(b || [])).catch(() => {})
    api.stats().then(setStats).catch(() => {})
  }, [tick])

  // Живые обновления: конвейер сообщает о новых событиях через Redis → WebSocket
  useEffect(() => subscribe(() => setTick((t) => t + 1)), [])

  const onBounds = useCallback((bbox, zoom) => setView({ bbox, zoom }), [])
  const onSelect = useCallback((id) => setSelected(id), [])

  return (
    <div className="app">
      <aside>
        <Filters filter={filter} setFilter={setFilter} layers={layers} setLayers={setLayers} stats={stats} />
        <div className="tabs">
          <button className={tab === 'list' ? 'on' : ''} onClick={() => setTab('list')}>События ({events.length})</button>
          <button className={tab === 'chat' ? 'on' : ''} onClick={() => setTab('chat')}>Ассистент</button>
        </div>
        {tab === 'list' ? <EventList events={events} onSelect={onSelect} /> : <Chat onHighlight={setHighlight} />}
      </aside>
      <main>
        <MapView events={events} heat={heat} bursts={bursts} highlight={highlight} layers={layers}
          onSelect={onSelect} onBounds={onBounds} />
        {error && <div className="error">API недоступен: {error}</div>}
        {selected && <EventCard id={selected} onClose={() => setSelected(null)} />}
        <Timeline days={days} range={range} setRange={setRange} />
      </main>
    </div>
  )
}
