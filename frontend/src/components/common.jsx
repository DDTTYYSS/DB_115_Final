import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth, useMeta } from '../context'
import {
  OPERATION_LABEL, REVISION_STATUS_LABEL, REVISION_TYPE_LABEL,
  fieldLabel, fieldValue, fmtDistance, fmtRating, fmtTime, num, sameValue,
} from '../util'

export function ErrorBox({ error }) {
  if (!error) return null
  return <div className="banner error">{typeof error === 'string' ? error : error.detail || error.message}</div>
}

// 畫面下方短暫出現的提示；直接掛在 body 上，觸發它的元件被移除後仍會顯示
export function toast(message, ms = 5000) {
  const el = document.createElement('div')
  el.className = 'toast'
  el.setAttribute('role', 'status')
  el.textContent = message
  document.body.appendChild(el)
  setTimeout(() => el.remove(), ms)
}

export function Stars({ value }) {
  const n = num(value)
  if (n === null) return <span className="muted">尚無評分</span>
  const full = Math.round(n)
  return (
    <span className="stars" title={n.toFixed(2)}>
      {'★'.repeat(full)}
      <span className="stars-off">{'★'.repeat(5 - full)}</span>
    </span>
  )
}

export function StarInput({ value, onChange }) {
  return (
    <span className="star-input">
      {[1, 2, 3, 4, 5].map((n) => (
        <button type="button" key={n} className={n <= value ? 'on' : ''} onClick={() => onChange(n)} aria-label={`${n} 星`}>
          ★
        </button>
      ))}
    </span>
  )
}

export function StatusBadge({ status }) {
  return <span className={`badge op-${status}`}>{OPERATION_LABEL[status] || status}</span>
}

// 同一地點在首頁列表與地圖 popup 共用由父元件管理的狀態與送出鎖。
export function FavoriteButton({ toilet, selected, busy = false, disabled = false, onToggle }) {
  const { account } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const label = selected ? '取消收藏' : '收藏'
  const toggle = (event) => {
    event.stopPropagation()
    if (!account) {
      navigate('/login', { state: { from: location.pathname + location.search } })
      return
    }
    onToggle()
  }
  return (
    <button
      type="button"
      className={`favorite-button ${selected ? 'fav-on' : ''}`}
      aria-label={`${label}：${toilet.toilet_name}`}
      aria-pressed={!!selected}
      aria-busy={busy}
      title={!account ? '登入後即可收藏' : `${label}此地點`}
      disabled={disabled || busy}
      onClick={toggle}
    >
      <span aria-hidden="true">{selected ? '★' : '☆'}</span>
      {busy ? '處理中…' : selected ? '已收藏' : '收藏'}
    </button>
  )
}

export function Modal({ title, onClose, children }) {
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">
          <strong>{title}</strong>
          <button className="link" onClick={onClose} aria-label="關閉">✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}

// 檢舉：toilet / review / photo / reply / announcement
export function ReportButton({ targetType, targetId, label = '檢舉', onHidden }) {
  const { account } = useAuth()
  const { report_threshold } = useMeta()
  const [open, setOpen] = useState(false)
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [done, setDone] = useState(null)
  const [busy, setBusy] = useState(false)
  if (!account) return null

  const close = () => { setOpen(false); setDone(null); setReason(''); setError('') }
  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const r = await api.report({ target_type: targetType, target_id: targetId, reason })
      if (r.target_hidden) {
        // 被隱藏的內容會立刻從畫面移除（連同這個按鈕），所以改用不依附元件的提示
        toast(`已收到檢舉（累積 ${r.report_count} 筆）。此內容已達檢舉門檻，系統已自動隱藏。`)
        close()
        onHidden?.()
      } else setDone(r)
    } catch (err) {
      setError(err.status === 409 ? err.detail || '你已經檢舉過這個項目' : err.detail)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button type="button" className="link danger" onClick={() => setOpen(true)}>{label}</button>
      {open && (
        <Modal title="檢舉內容" onClose={close}>
          {done ? (
            <div>
              <p>
                已收到檢舉（目前累積 {done.report_count} 筆）。
                {done.target_hidden ? '此內容已達檢舉門檻，系統已自動隱藏。' : `累積達 ${report_threshold} 筆時系統會自動隱藏。`}
              </p>
              <button onClick={close}>關閉</button>
            </div>
          ) : (
            <form onSubmit={submit}>
              <label>檢舉理由
                <textarea required rows={4} value={reason} onChange={(e) => setReason(e.target.value)} />
              </label>
              <ErrorBox error={error} />
              <div className="row">
                <button type="submit" className="primary" disabled={busy}>送出檢舉</button>
                <button type="button" onClick={close}>取消</button>
              </div>
            </form>
          )}
        </Modal>
      )}
    </>
  )
}

// ToiletSummary 的列表項目
export function ToiletCard({ t, extra, onHover }) {
  return (
    <div className="card toilet-card" onMouseEnter={() => onHover?.(t.toilet_id)} onMouseLeave={() => onHover?.(null)}>
      <div className="row between">
        <Link to={`/toilets/${t.toilet_id}`} className="title">{t.toilet_name}</Link>
        {t.distance_m !== undefined && t.distance_m !== null && <span className="dist">{fmtDistance(t.distance_m)}</span>}
      </div>
      <div className="muted small">{t.address}</div>
      <div className="row wrap small">
        <span>
          <Stars value={t.avg_rating} />{' '}
          {num(t.avg_rating) !== null && <><span className="rating-num">{fmtRating(t.avg_rating)}</span><span className="muted">（{t.review_count}）</span></>}
        </span>
        {t.category_name && <span className="badge">{t.category_name}</span>}
        {t.official_grade && <span className="badge grade">{t.official_grade}</span>}
        <StatusBadge status={t.operation_status} />
        {t.is_claimed === false && <span className="badge warn">未認領</span>}
      </div>
      {extra}
    </div>
  )
}

// 一筆修改紀錄與各欄位新舊值
// Manager 的待審清單會帶 current_value 與 is_stale：多一欄「目前值」，並標示建議送出後被修改的欄位
export function RevisionCard({ r, showToilet, children }) {
  const meta = useMeta()
  const withCurrent = (r.items || []).some((it) => 'current_value' in it)
  return (
    <div className="card">
      <div className="row between wrap">
        <div>
          {showToilet && <><Link to={`/toilets/${r.toilet_id}`} className="title">{r.toilet_name}</Link>{' '}</>}
          <span className="badge">{REVISION_TYPE_LABEL[r.revision_type] || r.revision_type}</span>{' '}
          <span className={`badge rev-${r.revision_status}`}>{REVISION_STATUS_LABEL[r.revision_status] || r.revision_status}</span>
        </div>
        <span className="muted small">#{r.revision_id}・{r.submitter_name}・{fmtTime(r.submitted_at)}</span>
      </div>
      {r.is_stale && <div className="banner warn">資料已在建議送出後被修改（標示 ⚠ 的欄位），核准會覆蓋目前的值。</div>}
      <table className="diff">
        <thead>
          <tr>{withCurrent
            ? <><th>欄位</th><th>建議時的值</th><th>目前值</th><th>建議值</th></>
            : <><th>欄位</th><th>原本</th><th>改為</th></>}
          </tr>
        </thead>
        <tbody>
          {(r.items || []).map((it) => {
            const changed = withCurrent && !sameValue(it.field_name, it.old_value, it.current_value)
            return (
              <tr key={it.item_no}>
                <td>{changed && '⚠ '}{fieldLabel(it.field_name, meta)}</td>
                <td className="old">{fieldValue(it.field_name, it.old_value, meta)}</td>
                {withCurrent && <td>{fieldValue(it.field_name, it.current_value, meta)}</td>}
                <td className="new">{fieldValue(it.field_name, it.new_value, meta)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {(r.reviewed_at || r.decision_note) && (
        <div className="small muted">
          {r.reviewer_name && `處理人：${r.reviewer_name}　`}
          {r.reviewed_at && `處理時間：${fmtTime(r.reviewed_at)}　`}
          {r.decision_note && `說明：${r.decision_note}`}
        </div>
      )}
      {children}
    </div>
  )
}
