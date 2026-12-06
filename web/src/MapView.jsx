import { useEffect, useRef } from 'react'
import maplibregl from 'maplibre-gl'
import { CATEGORIES } from './api.js'

const STYLE = 'https://tiles.openfreemap.org/styles/liberty'
const ALMATY = [76.93, 43.24]

const toFC = (features) => ({ type: 'FeatureCollection', features })

// Круг неопределённости геокодирования: многоугольник радиуса r метров.
function circle(lon, lat, r, steps = 40) {
  const coords = []
  const dLat = r / 111320
  const dLon = r / (111320 * Math.cos((lat * Math.PI) / 180))
  for (let i = 0; i <= steps; i++) {
    const a = (i / steps) * 2 * Math.PI
    coords.push([lon + dLon * Math.cos(a), lat + dLat * Math.sin(a)])
  }
  return { type: 'Polygon', coordinates: [coords] }
}

const catColor = ['match', ['get', 'category'],
  ...Object.entries(CATEGORIES).flatMap(([k, v]) => [k, v.color]), '#8a8a8a']

export default function MapView({ events, heat, bursts, highlight, hover, focus, layers, onSelect, onBounds }) {
  const box = useRef(null)
  const map = useRef(null)
  const ready = useRef(false)
  const cb = useRef({ onSelect, onBounds })
  cb.current = { onSelect, onBounds }

  useEffect(() => {
    const m = new maplibregl.Map({ container: box.current, style: STYLE, center: ALMATY, zoom: 11.5, attributionControl: { compact: true } })
    map.current = m
    m.addControl(new maplibregl.NavigationControl(), 'top-right')
    m.addControl(new maplibregl.GeolocateControl({ trackUserLocation: false }), 'top-right')
    m.on('load', () => {
      for (const id of ['heat', 'uncertainty', 'events', 'bursts']) m.addSource(id, { type: 'geojson', data: toFC([]) })
      m.addLayer({
        id: 'heat', type: 'heatmap', source: 'heat',
        paint: {
          'heatmap-weight': ['get', 'weight'],
          'heatmap-radius': ['interpolate', ['linear'], ['zoom'], 10, 18, 15, 45],
          'heatmap-opacity': 0.7,
        },
      })
      m.addLayer({
        id: 'uncertainty', type: 'fill', source: 'uncertainty',
        paint: { 'fill-color': catColor, 'fill-opacity': ['*', 0.25, ['-', 1, ['get', 'conf']]] },
      })
      m.addLayer({
        id: 'events', type: 'circle', source: 'events',
        paint: {
          'circle-color': catColor,
          'circle-radius': ['case', ['get', 'hl'], 11, ['+', 5, ['*', 2, ['min', ['get', 'sources'], 4]]]],
          'circle-stroke-color': ['case', ['get', 'hl'], '#1f4fd8', '#fff'],
          'circle-stroke-width': ['case', ['get', 'hl'], 3, 1.5],
          'circle-opacity': ['+', 0.4, ['*', 0.6, ['get', 'cred']]],
        },
      })
      m.addLayer({
        id: 'bursts', type: 'circle', source: 'bursts',
        paint: {
          'circle-radius': ['interpolate', ['linear'], ['get', 'z'], 3, 18, 10, 40],
          'circle-color': 'rgba(255,107,26,0.14)',
          'circle-stroke-color': '#ff6b1a', 'circle-stroke-width': 2,
        },
      })
      m.on('click', 'events', (e) => cb.current.onSelect(e.features[0].properties.id))
      m.on('mouseenter', 'events', () => (m.getCanvas().style.cursor = 'pointer'))
      m.on('mouseleave', 'events', () => (m.getCanvas().style.cursor = ''))
      m.on('click', 'bursts', (e) => {
        const p = e.features[0].properties
        new maplibregl.Popup().setLngLat(e.lngLat)
          .setHTML(`<b>Всплеск упоминаний</b><br>${p.mentions} упоминаний при норме ${(+p.expected).toFixed(1)} (z = ${(+p.z).toFixed(1)})${p.summary ? '<br>' + p.summary : ''}`)
          .addTo(m)
      })
      const emit = () => {
        const b = m.getBounds()
        cb.current.onBounds([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((x) => +x.toFixed(4)), m.getZoom())
      }
      m.on('moveend', emit)
      ready.current = true
      emit()
    })
    return () => m.remove()
  }, [])

  // Обновление данных слоёв
  useEffect(() => {
    const m = map.current
    const apply = () => {
      const hl = new Set(hover ? [...highlight, hover] : highlight)
      m.getSource('events').setData(toFC(events.map((e) => ({
        type: 'Feature', geometry: { type: 'Point', coordinates: [e.lon, e.lat] },
        properties: { id: e.id, category: e.category, cred: e.credibility, sources: e.source_count, hl: hl.has(e.id) },
      }))))
      m.getSource('uncertainty').setData(toFC(events.filter((e) => e.geo_radius_m > 50).map((e) => ({
        type: 'Feature', geometry: circle(e.lon, e.lat, e.geo_radius_m),
        properties: { category: e.category, conf: e.geo_confidence },
      }))))
      const maxW = Math.max(1, ...heat.map((h) => h.weight))
      m.getSource('heat').setData(toFC(heat.map((h) => ({
        type: 'Feature', geometry: { type: 'Point', coordinates: [h.lon, h.lat] }, properties: { weight: h.weight / maxW },
      }))))
      m.getSource('bursts').setData(toFC(bursts.map((b) => ({
        type: 'Feature', geometry: { type: 'Point', coordinates: [b.lon, b.lat] },
        properties: { z: b.z_score, mentions: b.mentions, expected: b.expected, summary: b.summary || '' },
      }))))
    }
    if (ready.current) apply()
    else m?.once('load', apply)
  }, [events, heat, bursts, highlight, hover])

  // Видимость слоёв
  useEffect(() => {
    const m = map.current
    const apply = () => {
      m.setLayoutProperty('heat', 'visibility', layers.heat ? 'visible' : 'none')
      m.setLayoutProperty('uncertainty', 'visibility', layers.uncertainty ? 'visible' : 'none')
      m.setLayoutProperty('events', 'visibility', layers.events ? 'visible' : 'none')
      m.setLayoutProperty('bursts', 'visibility', layers.bursts ? 'visible' : 'none')
    }
    if (ready.current) apply()
    else m?.once('load', apply)
  }, [layers])

  // Перелёт к выделенным событиям: focus — координаты [lon, lat], известные заранее
  // (например, из ленты), иначе ищем среди загруженных на карту событий
  useEffect(() => {
    const m = map.current
    const pts = focus?.length ? focus : events.filter((e) => highlight.includes(e.id)).map((e) => [e.lon, e.lat])
    if (!m || !pts.length) return
    const fly = () => {
      const b = new maplibregl.LngLatBounds()
      pts.forEach((p) => b.extend(p))
      // если сбоку открыта карточка события — сдвигаем точку в свободную часть карты
      const sheet = box.current?.parentElement?.querySelector('.detail.sheet')
      const right = sheet && innerWidth > 640 ? sheet.offsetWidth + 60 : 120
      m.fitBounds(b, { padding: { top: 100, bottom: 140, left: 100, right }, maxZoom: 15, duration: ready.current ? 800 : 0 })
    }
    if (ready.current) fly()
    else m.once('load', fly)
  }, [highlight, focus]) // eslint-disable-line react-hooks/exhaustive-deps

  return <div ref={box} className="map" />
}
