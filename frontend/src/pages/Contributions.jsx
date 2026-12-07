import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fileUrl } from '../api'
import { ErrorBox, RevisionCard, Stars, ToiletCard } from '../components/common'
import { CONTENT_STATUS_LABEL, fmtTime } from '../util'

const TABS = [
  ['toilets', '新增的廁所'],
  ['reviews', '評論'],
  ['photos', '照片'],
  ['direct', '直接修改紀錄'],
  ['suggestions', '編輯建議與處理結果'],
]

export default function Contributions() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [tab, setTab] = useState('toilets')
  useEffect(() => { api.contributions().then(setData).catch((e) => setError(e.detail)) }, [])

  if (!data) return <div className="page"><ErrorBox error={error} />{!error && '載入中…'}</div>

  const revisions = data.revisions || []
  const groups = {
    toilets: data.toilets || [],
    reviews: data.reviews || [],
    photos: data.photos || [],
    direct: revisions.filter((r) => r.revision_type !== 'UserSuggestion'),
    suggestions: revisions.filter((r) => r.revision_type === 'UserSuggestion'),
  }
  const current = groups[tab]

  return (
    <div className="page narrow">
      <h2>我的貢獻</h2>
      <div className="tabs">
        {TABS.map(([k, label]) => (
          <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{label}（{groups[k].length}）</button>
        ))}
      </div>
      {current.length === 0 && <div className="empty">這裡還沒有東西。</div>}

      {tab === 'toilets' && current.map((t) => <ToiletCard key={t.toilet_id} t={t} />)}

      {tab === 'reviews' && current.map((r) => (
        <div className="card" key={r.review_id}>
          <div className="row between wrap">
            <Link className="title" to={`/toilets/${r.toilet_id}`}>{r.toilet_name || `廁所 #${r.toilet_id}`}</Link>
            <span className="muted small">{fmtTime(r.updated_at || r.created_at)}</span>
          </div>
          <div>
            <Stars value={r.rating} />{' '}
            {r.review_status && r.review_status !== 'Active' && <span className="badge warn">{CONTENT_STATUS_LABEL[r.review_status] || r.review_status}</span>}
          </div>
          {r.content && <p>{r.content}</p>}
          {r.reply && <div className="reply"><strong className="small">管理單位回覆{r.reply.unit_name ? `・${r.reply.unit_name}` : ''}</strong><p>{r.reply.content}</p></div>}
        </div>
      ))}

      {tab === 'photos' && (
        <div className="photo-grid">
          {current.map((p) => (
            <figure key={p.photo_id}>
              <a href={fileUrl(p.file_url)} target="_blank" rel="noreferrer"><img src={fileUrl(p.file_url)} alt={p.caption || '照片'} loading="lazy" /></a>
              <figcaption className="small">
                <Link to={`/toilets/${p.toilet_id}`}>{p.toilet_name || `廁所 #${p.toilet_id}`}</Link>
                {p.caption && <div>{p.caption}</div>}
                <div className="muted">{fmtTime(p.created_at)}</div>
              </figcaption>
            </figure>
          ))}
        </div>
      )}

      {(tab === 'direct' || tab === 'suggestions') && current.map((r) => <RevisionCard key={r.revision_id} r={r} showToilet />)}
    </div>
  )
}
