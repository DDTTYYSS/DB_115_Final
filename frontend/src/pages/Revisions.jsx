import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { useAutoRefresh } from '../hooks'
import { useAuth, useMeta } from '../context'
import { ErrorBox, RevisionCard } from '../components/common'
import { conflictLines } from '../util'

export default function Revisions() {
  const { id } = useParams()
  const { account } = useAuth()
  const meta = useMeta()
  const [toilet, setToilet] = useState(null)
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  const load = useCallback(async () => {
    try {
      const [t, revs] = await Promise.all([api.toilet(id, { track: false }), api.revisions(id)])
      setToilet(t)
      setList(revs)
    } catch (e) { setError(e.detail) }
  }, [id])
  useEffect(() => { load() }, [load, account?.account_id])
  useAutoRefresh(load)

  if (!list) return <div className="page"><ErrorBox error={error} />{!error && '載入中…'}</div>

  // 未認領：任何登入者可還原；已認領：只有該廁所的 Manager
  const canRevert = !!account && (!toilet.is_claimed || toilet.can_manage)

  const revert = async (r) => {
    if (!window.confirm(`確定要還原修改 #${r.revision_id} 嗎？各欄位會改回修改前的值。`)) return
    setError(''); setNotice('')
    try {
      await api.revertRevision(id, r.revision_id, toilet.version)
      setNotice(`已還原修改 #${r.revision_id}。`)
      load()
    } catch (e) {
      if (e.status === 409 && e.conflicts) {
        // 該次修改的欄位之後已有其他修改：不能還原，列出是哪些欄位
        setError(`${e.detail}：\n${conflictLines(e.conflicts, meta, false)}`)
      } else {
        setError(e.status === 409 ? `這間廁所剛被其他人修改過，已重新載入最新資料，請再試一次。（${e.detail}）` : e.detail)
      }
      if (e.status === 409) load()
    }
  }

  return (
    <div className="page">
      <div className="row between wrap">
        <h2>修改紀錄：{toilet.toilet_name}</h2>
        <div className="row">
          <Link className="button" to={`/toilets/${id}`}>回到廁所頁面</Link>
          <Link className="button" to={`/toilets/${id}/edit`}>編輯</Link>
        </div>
      </div>
      <div className="muted small">目前版本：{toilet.version}</div>
      <ErrorBox error={error} />
      {notice && <div className="banner success">{notice}</div>}
      {list.length === 0 && <div className="empty">這間廁所還沒有任何修改紀錄。</div>}
      {list.map((r) => (
        <RevisionCard key={r.revision_id} r={r}>
          {canRevert && r.revision_status === 'Applied' && (
            <div><button onClick={() => revert(r)}>還原這次修改</button></div>
          )}
        </RevisionCard>
      ))}
    </div>
  )
}
