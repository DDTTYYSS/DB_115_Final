import { useEffect } from 'react'
import { CircleMarker, MapContainer, TileLayer, useMap, useMapEvents } from 'react-leaflet'
import { useMeta } from '../context'
import { AVAILABILITY_LABEL, OPERATION_LABEL, WEEKDAYS, hoursFromApi } from '../util'

export const TILE_URL = 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png'
export const TILE_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'

// 表單狀態的形狀；新增與編輯共用
export function emptyForm(lat = null, lng = null) {
  return {
    toilet_name: '', address: '', floor_description: '', description: '',
    category_id: '', operation_status: 'Open',
    latitude: lat, longitude: lng,
    amenities: {},            // { amenity_id: 'Available' | 'Unavailable' | 'Unknown' }，沒列的視為 Unknown
    hours: hoursFromApi([]),  // { weekday: [{open, close}] }
  }
}
export function formFromDetail(t) {
  const amenities = {}
  for (const a of t.amenities || []) amenities[a.amenity_id] = a.availability_status
  return {
    toilet_name: t.toilet_name || '', address: t.address || '',
    floor_description: t.floor_description || '', description: t.description || '',
    category_id: String(t.category_id ?? ''), operation_status: t.operation_status || 'Open',
    latitude: Number(t.latitude), longitude: Number(t.longitude),
    amenities, hours: hoursFromApi(t.opening_hours),
  }
}

function ClickToPick({ onPick }) {
  useMapEvents({ click: (e) => onPick(e.latlng.lat, e.latlng.lng) })
  return null
}
function Recenter({ lat, lng }) {
  const map = useMap()
  useEffect(() => {
    if (lat !== null && lng !== null) map.setView([lat, lng], Math.max(map.getZoom(), 16))
  }, [lat, lng, map])
  return null
}

export function LocationPicker({ lat, lng, onPick, fallback = [25.0478, 121.517] }) {
  const has = lat !== null && lng !== null && !Number.isNaN(lat) && !Number.isNaN(lng)
  return (
    <div>
      <MapContainer center={has ? [lat, lng] : fallback} zoom={has ? 17 : 14} className="picker-map">
        <TileLayer url={TILE_URL} attribution={TILE_ATTR} />
        <ClickToPick onPick={onPick} />
        {has && <Recenter lat={lat} lng={lng} />}
        {has && <CircleMarker center={[lat, lng]} radius={9} pathOptions={{ color: '#fff', weight: 3, fillColor: '#e03131', fillOpacity: 1 }} />}
      </MapContainer>
      <div className="small muted">
        {has ? `已選位置：${lat.toFixed(6)}, ${lng.toFixed(6)}（點地圖可重新選擇）` : '請在地圖上點選廁所位置'}
      </div>
    </div>
  )
}

// 時段為半開區間 [開放, 關閉)；全天開放為 00:00–24:00。
// <input type="time"> 無法輸入 24:00，所以「到午夜」以勾選框表示，勾選時關閉時間為 24:00。
const MIDNIGHT = '24:00'

function HoursEditor({ hours, onChange }) {
  const setDay = (w, periods) => onChange({ ...hours, [w]: periods })
  const setPeriod = (w, i, patch) => setDay(w, hours[w].map((x, j) => (j === i ? { ...x, ...patch } : x)))
  const allDay = [{ open: '00:00', close: MIDNIGHT }]
  return (
    <div className="hours-editor">
      <div className="row wrap small">
        <button type="button" onClick={() => onChange(Object.fromEntries(WEEKDAYS.map((_, w) => [w, allDay.map((p) => ({ ...p }))])))}>全部設為 24 小時</button>
        <button type="button" onClick={() => onChange(Object.fromEntries(WEEKDAYS.map((_, w) => [w, (hours[1] || []).map((p) => ({ ...p }))])))}>全部比照週一</button>
        <button type="button" onClick={() => onChange(hoursFromApi([]))}>全部清空</button>
      </div>
      {WEEKDAYS.map((name, w) => (
        <div className="hours-row" key={w}>
          <span className="day">{name}</span>
          <div className="periods">
            {(hours[w] || []).length === 0 && <span className="muted small">不開放</span>}
            {(hours[w] || []).map((p, i) => (
              <span className="period" key={i}>
                <input type="time" value={p.open} onChange={(e) => setPeriod(w, i, { open: e.target.value })} />
                –
                {p.close === MIDNIGHT
                  ? <span className="small">24:00</span>
                  : <input type="time" value={p.close} onChange={(e) => setPeriod(w, i, { close: e.target.value })} />}
                <label className="inline small" title="營業到午夜（關閉時間 24:00）">
                  <input type="checkbox" checked={p.close === MIDNIGHT}
                    onChange={(e) => setPeriod(w, i, { close: e.target.checked ? MIDNIGHT : '23:00' })} />
                  到午夜
                </label>
                <button type="button" className="link danger" onClick={() => setDay(w, hours[w].filter((_, j) => j !== i))}>移除</button>
              </span>
            ))}
          </div>
          <button type="button" className="link" onClick={() => setDay(w, [...(hours[w] || []), { open: '08:00', close: '17:00' }])}>＋時段</button>
          <button type="button" className="link" onClick={() => setDay(w, allDay.map((p) => ({ ...p })))}>24 小時</button>
        </div>
      ))}
    </div>
  )
}

export default function ToiletFields({ form, onChange, showStatus }) {
  const { categories, amenities } = useMeta()
  const set = (k, v) => onChange({ ...form, [k]: v })
  return (
    <>
      <fieldset>
        <legend>位置</legend>
        <LocationPicker lat={form.latitude} lng={form.longitude} onPick={(lat, lng) => onChange({ ...form, latitude: Number(lat.toFixed(6)), longitude: Number(lng.toFixed(6)) })} />
      </fieldset>

      <fieldset>
        <legend>基本資料</legend>
        <label>名稱
          <input required maxLength={100} value={form.toilet_name} onChange={(e) => set('toilet_name', e.target.value)} />
        </label>
        <label>地址
          <input required maxLength={255} value={form.address} onChange={(e) => set('address', e.target.value)} />
        </label>
        <div className="grid2">
          <label>樓層 / 建築物內位置
            <input maxLength={50} value={form.floor_description} onChange={(e) => set('floor_description', e.target.value)} placeholder="例如 B1、2 樓電梯旁" />
          </label>
          <label>類別
            <select required value={form.category_id} onChange={(e) => set('category_id', e.target.value)}>
              <option value="">請選擇</option>
              {categories.map((c) => <option key={c.category_id} value={c.category_id}>{c.category_name}</option>)}
            </select>
          </label>
        </div>
        {showStatus && (
          <label>使用狀態
            <select value={form.operation_status} onChange={(e) => set('operation_status', e.target.value)}>
              {Object.entries(OPERATION_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
        )}
        <label>說明
          <textarea rows={3} value={form.description} onChange={(e) => set('description', e.target.value)} placeholder="位置或使用方式的補充說明" />
        </label>
      </fieldset>

      <fieldset>
        <legend>設施</legend>
        <div className="amenity-grid">
          {amenities.map((a) => (
            <label key={a.amenity_id} className="inline">
              <span>{a.amenity_name}</span>
              <select
                value={form.amenities[a.amenity_id] || 'Unknown'}
                onChange={(e) => set('amenities', { ...form.amenities, [a.amenity_id]: e.target.value })}
              >
                {Object.entries(AVAILABILITY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset>
        <legend>開放時間</legend>
        <HoursEditor hours={form.hours} onChange={(h) => set('hours', h)} />
      </fieldset>
    </>
  )
}
