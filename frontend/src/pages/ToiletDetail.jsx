import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { CircleMarker, MapContainer, TileLayer } from 'react-leaflet'
import { api, fileUrl } from '../api'
import { useAuth } from '../context'
import { useAutoRefresh } from '../hooks'
import { ErrorBox, ReportButton, StarInput, Stars, StatusBadge } from '../components/common'
import { TILE_ATTR, TILE_URL } from '../components/ToiletFields'
import { AVAILABILITY_LABEL, WEEKDAYS, fmtPeriods, fmtRating, fmtTime, hoursFromApi, num } from '../util'

const PAGE = 20

function ClaimBox({ toilet, onDone }) {
  const { account } = useAuth()
  const units = account?.units || []
  const [unitId, setUnitId] = useState(units[0]?.unit_id ?? '')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  if (!account?.is_manager || units.length === 0) return null
  // 認領失敗（被別人搶先）後廁所已變成「已認領」，仍要把原因留在畫面上
  if (toilet.is_claimed) return error ? <ErrorBox error={error} /> : null
  const claim = async () => {
    setBusy(true)
    setError('')
    try {
      await api.claim({ toilet_id: toilet.toilet_id, unit_id: Number(unitId) })
      onDone()
    } catch (e) {
      if (e.status === 409) { setError(`已被其他單位認領（${e.detail}）`); onDone() }
      else setError(e.detail)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="card highlight">
      <div className="row wrap">
        <strong>這間廁所尚未被認領。</strong>
        {units.length > 1 && (
          <select value={unitId} onChange={(e) => setUnitId(e.target.value)}>
            {units.map((u) => <option key={u.unit_id} value={u.unit_id}>{u.unit_name}</option>)}
          </select>
        )}
        <button className="primary" disabled={busy} onClick={claim}>
          以「{units.find((u) => String(u.unit_id) === String(unitId))?.unit_name}」認領
        </button>
      </div>
      <ErrorBox error={error} />
    </div>
  )
}

function MyReview({ toilet, onChanged }) {
  const mine = toilet.my_review
  const [rating, setRating] = useState(mine?.rating || 0)
  const [content, setContent] = useState(mine?.content || '')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => { setRating(mine?.rating || 0); setContent(mine?.content || '') }, [mine?.review_id, mine?.updated_at]) // eslint-disable-line

  const save = async (e) => {
    e.preventDefault()
    if (!rating) return setError('請先選擇 1–5 星評分')
    setBusy(true)
    setError('')
    try {
      await api.putReview(toilet.toilet_id, { rating, content })
      onChanged()
    } catch (err) { setError(err.detail) } finally { setBusy(false) }
  }
  const remove = async () => {
    if (!window.confirm('確定要刪除你的評論嗎？')) return
    setBusy(true)
    try {
      await api.deleteReview(toilet.toilet_id)
      onChanged()
    } catch (err) { setError(err.detail) } finally { setBusy(false) }
  }
  if (mine?.review_status === 'Hidden') {
    // 被檢舉隱藏的評論不能編輯或刪除（後端也會回 409），只顯示原內容與說明
    return (
      <div className="card">
        <strong>我的評論</strong>
        <div className="banner info">此評論已因檢舉被隱藏</div>
        <div><Stars value={mine.rating} /></div>
        {mine.content && <p>{mine.content}</p>}
      </div>
    )
  }
  return (
    <form className="card" onSubmit={save}>
      <strong>{mine ? '我的評論' : '撰寫評論'}</strong>
      <div><StarInput value={rating} onChange={setRating} /></div>
      <textarea rows={3} placeholder="分享你的使用經驗（可留空）" value={content} onChange={(e) => setContent(e.target.value)} />
      <ErrorBox error={error} />
      <div className="row">
        <button type="submit" className="primary" disabled={busy}>{mine ? '更新評論' : '送出評論'}</button>
        {mine && <button type="button" className="danger" disabled={busy} onClick={remove}>刪除評論</button>}
      </div>
    </form>
  )
}

function ReviewItem({ r, canManage, onChanged }) {
  const { account } = useAuth()
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(r.reply?.content || '')
  const [error, setError] = useState('')
  const saveReply = async (e) => {
    e.preventDefault()
    try {
      await api.putReply(r.review_id, text)
      setEditing(false)
      onChanged()
    } catch (err) { setError(err.detail) }
  }
  const deleteReply = async () => {
    if (!window.confirm('確定要刪除這則回覆嗎？')) return
    try {
      await api.deleteReply(r.review_id)
      setText('')
      onChanged()
    } catch (err) { setError(err.detail) }
  }
  return (
    <div className="card review">
      <div className="row between wrap">
        <span className="who">
          <span className="avatar" aria-hidden="true">{Array.from(r.display_name || '?')[0]}</span>
          <span><span className="name">{r.display_name}</span><br /><Stars value={r.rating} /> <span className="muted small">{r.rating} 星</span></span>
        </span>
        <span className="muted small">
          {fmtTime(r.created_at)}{r.updated_at && r.updated_at !== r.created_at && '（已編輯）'}
          {account && account.account_id !== r.account_id && <>　<ReportButton targetType="review" targetId={r.review_id} onHidden={onChanged} /></>}
        </span>
      </div>
      {r.content && <p>{r.content}</p>}
      {r.reply && !editing && (
        <div className="reply">
          <div className="row between wrap small">
            <strong>管理單位回覆{r.reply.unit_name ? `・${r.reply.unit_name}` : ''}</strong>
            <span className="muted">
              {fmtTime(r.reply.updated_at || r.reply.created_at)}
              {account && !canManage && <>　<ReportButton targetType="reply" targetId={r.reply.reply_id} onHidden={onChanged} /></>}
            </span>
          </div>
          <p>{r.reply.content}</p>
          {canManage && (
            <div className="row small">
              <button className="link" onClick={() => { setText(r.reply.content); setEditing(true) }}>修改回覆</button>
              <button className="link danger" onClick={deleteReply}>刪除回覆</button>
            </div>
          )}
        </div>
      )}
      {canManage && !r.reply && !editing && <button className="link" onClick={() => setEditing(true)}>回覆這則評論</button>}
      {editing && (
        <form className="reply" onSubmit={saveReply}>
          <textarea required rows={2} value={text} onChange={(e) => setText(e.target.value)} placeholder="以管理單位身分回覆" />
          <div className="row">
            <button type="submit" className="primary">{r.reply ? '更新回覆' : '送出回覆'}</button>
            <button type="button" onClick={() => setEditing(false)}>取消</button>
          </div>
        </form>
      )}
      <ErrorBox error={error} />
    </div>
  )
}

function Photos({ toilet, photos, reload }) {
  const { account } = useAuth()
  const [file, setFile] = useState(null)
  const [caption, setCaption] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const upload = async (e) => {
    e.preventDefault()
    if (!file) return
    setBusy(true)
    setError('')
    try {
      await api.uploadPhoto(toilet.toilet_id, file, caption)
      setFile(null)
      setCaption('')
      e.target.reset()
      reload()
    } catch (err) { setError(err.detail) } finally { setBusy(false) }
  }
  const remove = async (p) => {
    if (!window.confirm('確定要移除這張照片嗎？')) return
    try {
      await api.deletePhoto(p.photo_id)
      reload()
    } catch (err) { setError(err.detail) }
  }
  return (
    <section>
      <h3>照片（{photos.length}）</h3>
      <div className="photo-grid">
        {photos.map((p) => (
          <figure key={p.photo_id}>
            <a href={fileUrl(p.file_url)} target="_blank" rel="noreferrer"><img src={fileUrl(p.file_url)} alt={p.caption || '廁所照片'} loading="lazy" /></a>
            <figcaption className="small">
              {p.caption && <div>{p.caption}</div>}
              <span className="muted">{p.display_name}・{fmtTime(p.created_at)}</span>{' '}
              {account && account.account_id === p.uploaded_by
                ? <button className="link danger" onClick={() => remove(p)}>移除</button>
                : <ReportButton targetType="photo" targetId={p.photo_id} onHidden={reload} />}
            </figcaption>
          </figure>
        ))}
      </div>
      {photos.length === 0 && <div className="empty">還沒有照片{account ? '，歡迎上傳第一張。' : '。'}</div>}
      {account && (
        <form className="row wrap upload-row" onSubmit={upload}>
          <input type="file" accept="image/*" required onChange={(e) => setFile(e.target.files[0] || null)} />
          <input placeholder="照片說明（選填）" maxLength={255} value={caption} onChange={(e) => setCaption(e.target.value)} />
          <button type="submit" disabled={busy || !file}>上傳照片</button>
        </form>
      )}
      <ErrorBox error={error} />
    </section>
  )
}

export default function ToiletDetail() {
  const { id } = useParams()
  const { account, ready } = useAuth()
  const navigate = useNavigate()
  const [toilet, setToilet] = useState(null)
  const [reviews, setReviews] = useState([])
  const [photos, setPhotos] = useState([])
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')

  const loadToilet = useCallback(() => api.toilet(id).then(setToilet).catch((e) => setError(e.detail)), [id])
  // 操作後或背景更新時重新取得資料，不算一次瀏覽
  // 廁所在另一個視窗被隱藏（檢舉達門檻）時後端回 404，這裡要跟著顯示「找不到」，其餘錯誤略過等下一次更新
  const refreshToilet = useCallback(() => api.toilet(id, { track: false }).then(setToilet)
    .catch((e) => { if (e.status === 404) { setToilet(null); setError(e.detail) } }), [id])
  const loadReviews = useCallback(async (count = PAGE) => {
    // 重新載入時維持目前已展開的筆數
    try {
      const list = []
      for (let off = 0; off < count; off += 100) {       // 後端一次最多回傳 100 筆
        const want = Math.min(100, count - off)
        const page = await api.reviews(id, want, off)
        list.push(...page)
        if (page.length < want) break
      }
      setReviews(list)
    } catch (e) { setError(e.detail) }
  }, [id])
  const loadPhotos = useCallback(() => api.photos(id).then(setPhotos).catch((e) => setError(e.detail)), [id])

  useEffect(() => {
    if (!ready) return          // 等登入狀態確定後才載入，避免載入兩次（也避免記錄兩次瀏覽）
    setToilet(null); setError(''); setReviews([]); setPhotos([])
    loadToilet(); loadReviews(); loadPhotos()
  }, [id, ready, account?.account_id, loadToilet, loadReviews, loadPhotos])

  const more = async () => {
    try {
      const list = await api.reviews(id, PAGE, reviews.length)
      setReviews((cur) => [...cur, ...list.filter((r) => !cur.some((c) => c.review_id === r.review_id))])
    } catch (e) { setError(e.detail) }
  }
  const reviewsChanged = () => { refreshToilet(); loadReviews(Math.max(PAGE, reviews.length)) }
  // 資料同步：定期重新取得廁所資料、評論與照片（不計入瀏覽紀錄）
  useAutoRefresh(() => {
    if (!toilet) return
    refreshToilet()
    loadReviews(Math.max(PAGE, reviews.length))
    loadPhotos()
  })

  if (error && !toilet) return <div className="page"><ErrorBox error={error} /><Link to="/">回地圖</Link></div>
  if (!toilet) return <div className="page">載入中…</div>

  const hours = hoursFromApi(toilet.opening_hours)
  const hasHours = (toilet.opening_hours || []).length > 0
  const pos = [Number(toilet.latitude), Number(toilet.longitude)]
  const today = new Date().getDay()   // 0 = 週日，與 opening_hours.weekday 相同

  const toggleFavorite = async () => {
    setActionError('')
    try {
      if (toilet.is_favorite) await api.removeFavorite(toilet.toilet_id)
      else await api.addFavorite(toilet.toilet_id)
      refreshToilet()
    } catch (e) { setActionError(e.detail) }
  }
  const release = async () => {
    if (!window.confirm('確定要解除對這間廁所的管理嗎？解除後其他單位可以認領。')) return
    setActionError('')
    try {
      await api.release(toilet.toilet_id)
      refreshToilet()
    } catch (e) { setActionError(e.detail) }
  }

  return (
    <div className="page">
      <div className="small" style={{ marginBottom: 10 }}><Link to="/">← 回地圖</Link></div>
      <div className="hero">
        <div>
          <h2>{toilet.toilet_name}</h2>
          <div className="sub">{toilet.address}{toilet.floor_description ? `・${toilet.floor_description}` : ''}</div>
        </div>
        <div className="meta">
          <span className="rating">
            {num(toilet.avg_rating) !== null && <span className="rating-num">{fmtRating(toilet.avg_rating)}</span>}
            <Stars value={toilet.avg_rating} />
            {num(toilet.avg_rating) !== null && <span className="muted small">{toilet.review_count} 則評論</span>}
          </span>
          <StatusBadge status={toilet.operation_status} />
          <span className="badge">{toilet.category_name}</span>
          {toilet.official_grade && <span className="badge grade">官方評鑑 {toilet.official_grade}</span>}
          {toilet.management
            ? <span className="badge">管理單位：{toilet.management.unit_name}</span>
            : <span className="badge warn">未認領</span>}
        </div>
        <div className="actions">
          {account && <button className={toilet.is_favorite ? 'fav-on' : ''} onClick={toggleFavorite}>{toilet.is_favorite ? '★ 已收藏' : '☆ 收藏'}</button>}
          <Link className="button primary" to={`/toilets/${toilet.toilet_id}/edit`}>
            {toilet.is_claimed && !toilet.can_manage ? '提出編輯建議' : '編輯資料'}
          </Link>
          <Link className="button" to={`/toilets/${toilet.toilet_id}/revisions`}>修改紀錄</Link>
          {toilet.can_manage && <Link className="button" to={`/manager/toilets/${toilet.toilet_id}/announcements`}>公告管理</Link>}
          <span className="spacer" />
          {toilet.can_manage && <button className="danger" onClick={release}>解除管理</button>}
          {!toilet.can_manage && <ReportButton targetType="toilet" targetId={toilet.toilet_id} label="檢舉此地點" onHidden={() => navigate('/')} />}
        </div>
      </div>
      <ErrorBox error={actionError} />
      {toilet.visibility_status === 'Hidden' && <div className="banner error">這間廁所因累積檢舉已被系統隱藏，一般使用者看不到。</div>}
      {!account && <div className="banner info"><Link to="/login" state={{ from: `/toilets/${toilet.toilet_id}` }}>登入</Link>後可以評論、上傳照片、收藏、檢舉與編輯。</div>}

      <ClaimBox toilet={toilet} onDone={refreshToilet} />

      {(toilet.announcements || []).map((a) => (
        <div className="card announcement" key={a.announcement_id}>
          <div className="row between wrap">
            <strong>📢 {a.title}</strong>
            <span className="muted small">
              {a.unit_name}・{fmtTime(a.published_at)}{a.expires_at && `（至 ${fmtTime(a.expires_at)}）`}
              {!toilet.can_manage && <>　<ReportButton targetType="announcement" targetId={a.announcement_id} onHidden={refreshToilet} /></>}
            </span>
          </div>
          <p>{a.content}</p>
        </div>
      ))}

      <div className="detail-grid">
        <div>
          <div className="panel">
          <h3>基本資訊</h3>
          <table className="info">
            <tbody>
              <tr><th>地址</th><td>{toilet.address}</td></tr>
              <tr><th>行政區</th><td>{toilet.city_name}{toilet.district_name}</td></tr>
              <tr><th>樓層</th><td>{toilet.floor_description || '—'}</td></tr>
              <tr><th>類別</th><td>{toilet.category_name}</td></tr>
              <tr><th>官方評鑑等級</th><td>{toilet.official_grade || '—'}</td></tr>
              <tr><th>管理單位</th><td>{toilet.management ? toilet.management.unit_name : <span className="badge warn">未認領</span>}</td></tr>
              <tr><th>說明</th><td>{toilet.description || '—'}</td></tr>
              <tr><th>最近更新</th><td>{fmtTime(toilet.updated_at)}</td></tr>
            </tbody>
          </table>
          </div>

          <div className="panel">
          <h3>設施</h3>
          {(toilet.amenities || []).length === 0 ? <div className="muted">尚無設施資訊。</div> : (
            <div className="chips">
              {toilet.amenities.map((a) => (
                <span key={a.amenity_id} className={`chip static av-${a.availability_status}`} title={a.note || ''}>
                  {a.amenity_name}：{AVAILABILITY_LABEL[a.availability_status] || a.availability_status}
                </span>
              ))}
            </div>
          )}
          </div>
        </div>

        <div>
          <div className="panel flush">
            <MapContainer key={`${pos[0]},${pos[1]}`} center={pos} zoom={17} className="mini-map" scrollWheelZoom={false}>
              <TileLayer url={TILE_URL} attribution={TILE_ATTR} />
              <CircleMarker center={pos} radius={10} pathOptions={{ color: '#fff', weight: 3, fillColor: '#e03131', fillOpacity: 1 }} />
            </MapContainer>
            <div className="panel-body">
              <h3>開放時間</h3>
              {!hasHours ? <div className="muted">尚無開放時間資訊。</div> : (
                <table className="info">
                  <tbody>
                    {WEEKDAYS.map((name, w) => (
                      <tr key={w} className={w === today ? 'today' : ''}>
                        <th>{name}{w === today && '（今天）'}</th><td>{fmtPeriods(hours[w])}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>
      </div>

      <Photos toilet={toilet} photos={photos} reload={() => { loadPhotos(); refreshToilet() }} />

      <section>
        <h3>評論（{toilet.review_count}）</h3>
        {account && <MyReview toilet={toilet} onChanged={reviewsChanged} />}
        {reviews.map((r) => <ReviewItem key={r.review_id} r={r} canManage={toilet.can_manage} onChanged={reviewsChanged} />)}
        {reviews.length === 0 && <div className="empty">還沒有評論。</div>}
        {reviews.length < toilet.review_count && <button onClick={more}>載入更多評論</button>}
      </section>
    </div>
  )
}
