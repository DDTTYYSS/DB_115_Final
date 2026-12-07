import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api'
import { useAutoRefresh } from '../../hooks'
import { ErrorBox, RevisionCard } from '../../components/common'
import { REVISION_STATUS_LABEL } from '../../util'

function Decision({ r, onDone }) {
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const act = async (approve) => {
    setBusy(true)
    setError('')
    try {
      if (approve) await api.approveRevision(r.revision_id, note.trim())
      else await api.rejectRevision(r.revision_id, note.trim())
      onDone(`已${approve ? '核准並套用' : '拒絕'}建議 #${r.revision_id}。`)
    } catch (e) {
      if (e.status === 409) onDone(null, `建議 #${r.revision_id} 已被其他人處理，或廁所資料剛被修改。（${e.detail}）`)
      else setError(e.detail)
    } finally { setBusy(false) }
  }
  return (
    <div>
      <div className="row wrap">
        <input className="grow" placeholder="處理說明（選填）" maxLength={255} value={note} onChange={(e) => setNote(e.target.value)} />
        <button className="primary" disabled={busy} onClick={() => act(true)}>核准</button>
        <button className="danger" disabled={busy} onClick={() => act(false)}>拒絕</button>
      </div>
      <ErrorBox error={error} />
    </div>
  )
}

export default function ManagerRevisions() {
  const [status, setStatus] = useState('Pending')
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(async () => {
    try {
      setList(await api.managerRevisions(status))
    } catch (e) { setError(e.detail) }
  }, [status])
  useEffect(() => { setList(null); load() }, [load])
  useAutoRefresh(load)

  const done = (ok, conflict) => {
    setNotice(ok || '')
    setError(conflict || '')
    load()
  }

  return (
    <div className="page">
      <div className="row between wrap page-head">
        <h2>編輯建議審核</h2>
        <div className="tabs">
          {Object.entries(REVISION_STATUS_LABEL).map(([k, v]) => (
            <button key={k} className={status === k ? 'on' : ''} onClick={() => { setNotice(''); setError(''); setStatus(k) }}>{v}</button>
          ))}
        </div>
      </div>
      <ErrorBox error={error} />
      {notice && <div className="banner success">{notice}</div>}
      {!list && !error && '載入中…'}
      {list && list.length === 0 && <div className="empty">沒有{REVISION_STATUS_LABEL[status]}的紀錄。</div>}
      {(list || []).map((r) => (
        <RevisionCard key={r.revision_id} r={r} showToilet>
          {r.revision_status === 'Pending' && <Decision r={r} onDone={done} />}
        </RevisionCard>
      ))}
    </div>
  )
}
