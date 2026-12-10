import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Circle, CircleMarker, MapContainer, Popup, TileLayer, useMap, useMapEvents } from 'react-leaflet'
import { api } from '../api'
import { useAuth, useMeta } from '../context'
import { ErrorBox, FavoriteButton, Stars, StatusBadge, ToiletCard } from '../components/common'
import { TILE_ATTR, TILE_URL } from '../components/ToiletFields'
import { fmtDistance, fmtRating, num } from '../util'

const TAIPEI_MAIN = [25.0478, 121.517]
const RADII = [300, 500, 1000, 2000, 5000]
const STATUS_COLOR = { Open: '#0b7285', TemporarilyClosed: '#f08c00', PermanentlyClosed: '#868e96' }

// 離開頁面再回來時保留搜尋狀態
const saved = {
  center: TAIPEI_MAIN, zoom: 16, radius: 500, categoryId: '', amenityIds: [],
  openNow: false, minRating: '', keyword: '', activeQ: '',
}

function MapEvents({ onPick }) {
  useMapEvents({
    click: (e) => onPick([e.latlng.lat, e.latlng.lng]),
    dragend: (e) => { const c = e.target.getCenter(); onPick([c.lat, c.lng]) },
    zoomend: (e) => { saved.zoom = e.target.getZoom() },
  })
  return null
}

// 中心點改變（使用我的位置、點地圖）時移動畫面；關鍵字模式則縮放到涵蓋全部結果
function MapController({ center, fitTo, activeQ }) {
  const map = useMap()
  const prevQ = useRef(activeQ)
  useEffect(() => {
    if (activeQ) { prevQ.current = activeQ; return }
    // 離開關鍵字模式時，畫面要回到搜尋中心（即使中心點沒有變）
    if (prevQ.current) { prevQ.current = ''; map.setView(center, 16) } else map.panTo(center)
  }, [center, activeQ, map])
  useEffect(() => {
    if (fitTo && fitTo.length > 0) map.fitBounds(fitTo, { padding: [40, 40], maxZoom: 17 })
  }, [fitTo, map])
  return null
}

export default function MapPage() {
  const { account, ready } = useAuth()
  const accountId = account?.account_id ?? null
  const { categories, amenities } = useMeta()
  const [center, setCenter] = useState(saved.center)
  const [radius, setRadius] = useState(saved.radius)
  const [categoryId, setCategoryId] = useState(saved.categoryId)
  const [amenityIds, setAmenityIds] = useState(saved.amenityIds)
  const [openNow, setOpenNow] = useState(saved.openNow)
  const [minRating, setMinRating] = useState(saved.minRating)
  const [keyword, setKeyword] = useState(saved.keyword)
  const [activeQ, setActiveQ] = useState(saved.activeQ) // 已送出的關鍵字；非空時為關鍵字模式
  const [results, setResults] = useState([])
  const [fitTo, setFitTo] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [hoverId, setHoverId] = useState(null)
  const [resultsAccountId, setResultsAccountId] = useState(null)
  const [favoriteOverrides, setFavoriteOverrides] = useState({ accountId: null, values: {} })
  const [favoriteBusy, setFavoriteBusy] = useState(new Set())
  const [favoriteError, setFavoriteError] = useState('')
  const favoritePending = useRef(new Set())
  const favoriteGeneration = useRef(0)
  const currentAccount = useRef(accountId)
  currentAccount.current = accountId
  const seq = useRef(0)

  Object.assign(saved, { center, radius, categoryId, amenityIds, openNow, minRating, keyword, activeQ })

  useEffect(() => {
    favoriteGeneration.current += 1
    favoritePending.current = new Set()
    setFavoriteBusy(new Set())
    setFavoriteOverrides({ accountId, values: {} })
    setFavoriteError('')
  }, [accountId])

  useEffect(() => {
    if (!ready) return
    const mine = ++seq.current
    const timer = setTimeout(async () => {
      setLoading(true)
      setError('')
      const query = {
        category_id: categoryId,
        amenity_ids: amenityIds.length ? amenityIds.join(',') : '',
        open_now: openNow ? 'true' : '',
        min_rating: minRating,
      }
      if (activeQ) query.q = activeQ
      else Object.assign(query, { lat: center[0].toFixed(6), lng: center[1].toFixed(6), radius })
      try {
        const list = await api.searchToilets(query)
        if (mine !== seq.current) return
        setResults(list)
        setResultsAccountId(accountId)
        setFitTo(activeQ ? list.map((t) => [Number(t.latitude), Number(t.longitude)]) : null)
      } catch (e) {
        if (mine !== seq.current) return
        setResults([])
        setError(e.detail)
      } finally {
        if (mine === seq.current) setLoading(false)
      }
    }, 250)
    return () => {
      clearTimeout(timer)
      if (seq.current === mine) seq.current += 1
    }
  }, [center, radius, categoryId, amenityIds, openNow, minRating, activeQ, accountId, ready])

  const isFavorite = (toilet) => {
    if (accountId === null) return false
    if (favoriteOverrides.accountId === accountId && Object.hasOwn(favoriteOverrides.values, toilet.toilet_id)) {
      return favoriteOverrides.values[toilet.toilet_id]
    }
    return resultsAccountId === accountId && !!toilet.is_favorite
  }
  const toggleFavorite = async (toilet) => {
    const id = toilet.toilet_id
    if (!account || favoritePending.current.has(id)) return
    const generation = favoriteGeneration.current
    const selected = isFavorite(toilet)
    favoritePending.current.add(id)
    setFavoriteBusy(new Set(favoritePending.current))
    setFavoriteError('')
    try {
      if (selected) await api.removeFavorite(id)
      else await api.addFavorite(id)
      if (currentAccount.current !== accountId || favoriteGeneration.current !== generation) return
      // 搜尋可能還在途中；保留已確認的修改，避免舊搜尋結果覆蓋新收藏狀態。
      setFavoriteOverrides((current) => ({
        accountId,
        values: { ...(current.accountId === accountId ? current.values : {}), [id]: !selected },
      }))
    } catch (e) {
      if (currentAccount.current === accountId && favoriteGeneration.current === generation) {
        setFavoriteError(e.detail || '收藏操作失敗，請稍後再試')
      }
    } finally {
      if (currentAccount.current === accountId && favoriteGeneration.current === generation) {
        favoritePending.current.delete(id)
        setFavoriteBusy(new Set(favoritePending.current))
      }
    }
  }
  const favoriteButton = (toilet) => (
    <FavoriteButton
      toilet={toilet}
      selected={isFavorite(toilet)}
      busy={favoriteBusy.has(toilet.toilet_id)}
      disabled={!ready || (!!account && resultsAccountId !== accountId)}
      onToggle={() => toggleFavorite(toilet)}
    />
  )

  const locate = () => {
    if (!navigator.geolocation) return setError('此瀏覽器不支援定位')
    navigator.geolocation.getCurrentPosition(
      (pos) => { setActiveQ(''); setKeyword(''); setCenter([pos.coords.latitude, pos.coords.longitude]) },
      () => setError('無法取得你的位置，請確認已允許定位'),
    )
  }
  const pick = (c) => { if (!activeQ) setCenter(c) }
  const toggleAmenity = (id) => setAmenityIds((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]))

  return (
    <div className="map-layout">
      <aside className="sidebar">
        <form className="search-box" onSubmit={(e) => { e.preventDefault(); setActiveQ(keyword.trim()) }}>
          <input placeholder="搜尋名稱或地址，例如 臺北車站" value={keyword} onChange={(e) => setKeyword(e.target.value)} />
          <button type="submit" className="primary">搜尋</button>
        </form>
        {activeQ && (
          <div className="banner info row between">
            <span>關鍵字「{activeQ}」的結果</span>
            <button className="link" onClick={() => { setActiveQ(''); setKeyword('') }}>回到附近搜尋</button>
          </div>
        )}

        <div className="filters">
          <div className="row wrap">
            <button type="button" onClick={locate}>📍 使用我的位置</button>
            <button type="button" onClick={() => { setActiveQ(''); setKeyword(''); setCenter(TAIPEI_MAIN) }}>臺北車站</button>
            <span className="grow" style={{ minWidth: 0 }} />
            <label className="inline check">
              <input type="checkbox" checked={openNow} onChange={(e) => setOpenNow(e.target.checked)} /> 目前開放
            </label>
          </div>
          <div className="filter-grid">
            <label>搜尋半徑
              <select value={radius} disabled={!!activeQ} onChange={(e) => setRadius(Number(e.target.value))}>
                {RADII.map((r) => <option key={r} value={r}>{fmtDistance(r)}</option>)}
              </select>
            </label>
            <label>場所類別
              <select value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
                <option value="">全部</option>
                {categories.map((c) => <option key={c.category_id} value={c.category_id}>{c.category_name}</option>)}
              </select>
            </label>
            <label>最低評分
              <select value={minRating} onChange={(e) => setMinRating(e.target.value)}>
                <option value="">不限</option>
                {[3, 3.5, 4, 4.5].map((r) => <option key={r} value={r}>{r} 星以上</option>)}
              </select>
            </label>
          </div>
          <div className="filter-label">必備設施</div>
          <div className="chips">
            {amenities.map((a) => (
              <button
                type="button" key={a.amenity_id}
                className={`chip ${amenityIds.includes(a.amenity_id) ? 'on' : ''}`}
                aria-pressed={amenityIds.includes(a.amenity_id)}
                onClick={() => toggleAmenity(a.amenity_id)}
              >{a.amenity_name}</button>
            ))}
          </div>
        </div>

        <ErrorBox error={error} />
        <ErrorBox error={favoriteError} />
        <div className="result-meta">
          <strong>{loading ? '搜尋中…' : results.length >= 100 ? (activeQ ? '顯示前 100 間符合的廁所' : '顯示最近的 100 間廁所') : `找到 ${results.length} 間廁所`}</strong>
          {!activeQ && <span className="muted small">點擊或拖曳地圖可更換中心</span>}
        </div>
        <div className="result-list">
          {results.map((t) => (
            <ToiletCard key={t.toilet_id} t={t} onHover={setHoverId} extra={
              <div className="card-actions">
                {favoriteButton(t)}
                <Link className="button" to={`/toilets/${t.toilet_id}`}>查看詳情 <span aria-hidden="true">→</span></Link>
              </div>
            } />
          ))}
          {!loading && results.length === 0 && !error && <div className="empty">{activeQ ? <>沒有名稱或地址符合「{activeQ}」的廁所。<br />試試其他關鍵字。</> : <>這個範圍內沒有符合條件的廁所。<br />試著放寬篩選條件或加大搜尋半徑。</>}</div>}
        </div>
      </aside>

      <div className="map-wrap">
      <div className="map-legend">
        <span><i style={{ background: STATUS_COLOR.Open }} />正常開放</span>
        <span><i style={{ background: STATUS_COLOR.TemporarilyClosed }} />暫停開放</span>
        <span><i style={{ background: STATUS_COLOR.PermanentlyClosed }} />永久關閉</span>
      </div>
      <MapContainer center={saved.center} zoom={saved.zoom} className="main-map">
        <TileLayer url={TILE_URL} attribution={TILE_ATTR} />
        <MapEvents onPick={pick} />
        <MapController center={center} fitTo={fitTo} activeQ={activeQ} />
        {!activeQ && (
          <>
            <Circle center={center} radius={radius} pathOptions={{ color: '#0b7285', weight: 1.5, dashArray: '6 6', fillColor: '#15aabf', fillOpacity: 0.06 }} />
            <CircleMarker center={center} radius={6} pathOptions={{ color: '#fff', weight: 2, fillColor: '#e03131', fillOpacity: 1 }} />
          </>
        )}
        {results.map((t) => (
          <CircleMarker
            key={t.toilet_id}
            center={[Number(t.latitude), Number(t.longitude)]}
            radius={hoverId === t.toilet_id ? 12 : 8}
            pathOptions={{
              color: '#fff', weight: 2,
              fillColor: hoverId === t.toilet_id ? '#e03131' : STATUS_COLOR[t.operation_status] || STATUS_COLOR.Open,
              fillOpacity: 0.95,
            }}
            bubblingMouseEvents={false}
          >
            <Popup>
              <div className="popup">
                <Link to={`/toilets/${t.toilet_id}`}><strong>{t.toilet_name}</strong></Link>
                <div className="small">{t.address}</div>
                <div className="small">
                  <Stars value={t.avg_rating} /> {num(t.avg_rating) !== null && `${fmtRating(t.avg_rating)}（${t.review_count} 則）`}
                </div>
                <div className="small row wrap">
                  <StatusBadge status={t.operation_status} />
                  {t.official_grade && <span className="badge grade">{t.official_grade}</span>}
                  {t.distance_m != null && <span>{fmtDistance(t.distance_m)}</span>}
                </div>
                <div className="popup-actions">
                  {favoriteButton(t)}
                  <Link className="button" to={`/toilets/${t.toilet_id}`}>查看詳情</Link>
                </div>
              </div>
            </Popup>
          </CircleMarker>
        ))}
      </MapContainer>
      </div>
    </div>
  )
}
