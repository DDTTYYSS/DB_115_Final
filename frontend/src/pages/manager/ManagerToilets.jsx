import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api'
import { useAutoRefresh } from '../../hooks'
import { useAuth } from '../../context'
import { ErrorBox, StatusBadge } from '../../components/common'
import { fmtRating } from '../../util'

const LIMIT = 50

export default function ManagerToilets() {
  const { account } = useAuth()
  const [unitId, setUnitId] = useState('')
  const [keyword, setKeyword] = useState('')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  const [actionError, setActionError] = useState('')

  const load = useCallback(async () => {
    setError('')
    try {
      setList(await api.managerToilets({ unit_id: unitId, q, limit: LIMIT, offset }))
    } catch (e) { setError(e.detail) }
  }, [unitId, q, offset])
  useEffect(() => { load() }, [load])
  useAutoRefresh(load)

  const release = async (t) => {
    if (!window.confirm(`確定要解除對「${t.toilet_name}」的管理嗎？`)) return
    setActionError('')
    try {
      await api.release(t.toilet_id)
      load()
    } catch (e) { setActionError(e.detail) }
  }

  return (
    <div className="page">
      <h2>轄下廁所</h2>
      <div className="banner info small">要認領新的廁所：在地圖上找到尚未認領的廁所，進入頁面後按「認領」。</div>
      <form className="row wrap panel" onSubmit={(e) => { e.preventDefault(); setOffset(0); setQ(keyword.trim()) }}>
        <label className="inline">管理單位
          <select value={unitId} onChange={(e) => { setOffset(0); setUnitId(e.target.value) }}>
            <option value="">全部</option>
            {account.units.map((u) => <option key={u.unit_id} value={u.unit_id}>{u.unit_name}</option>)}
          </select>
        </label>
        <input className="grow" placeholder="名稱或地址關鍵字" value={keyword} onChange={(e) => setKeyword(e.target.value)} />
        <button type="submit" className="primary">篩選</button>
      </form>
      <ErrorBox error={error} />
      <ErrorBox error={actionError} />
      {!list && !error && <div className="empty">載入中…</div>}
      {list && (
        <>
          <div className="table-scroll">
          <table className="data">
            <thead>
              <tr><th>名稱</th><th>管理單位</th><th>使用狀態</th><th>平均評分</th><th>評論數</th><th>待審建議</th><th></th></tr>
            </thead>
            <tbody>
              {list.map((t) => (
                <tr key={t.toilet_id}>
                  <td><Link to={`/toilets/${t.toilet_id}`}>{t.toilet_name}</Link><div className="muted small">{t.address}</div></td>
                  <td>{t.unit_name}</td>
                  <td><StatusBadge status={t.operation_status} /></td>
                  <td>{fmtRating(t.avg_rating)}</td>
                  <td>{t.review_count}</td>
                  <td>{t.pending_revisions > 0 ? <Link to="/manager/revisions" className="badge warn">{t.pending_revisions}</Link> : 0}</td>
                  <td><div className="row wrap manager-actions">
                    <Link className="button" to={`/toilets/${t.toilet_id}/edit`}>維護</Link>
                    <Link className="button" to={`/manager/toilets/${t.toilet_id}/announcements`}>公告</Link>
                    <button className="link danger" onClick={() => release(t)}>解除管理</button>
                  </div></td>
                </tr>
              ))}
              {list.length === 0 && <tr><td colSpan={7} className="muted">沒有符合條件的廁所。</td></tr>}
            </tbody>
          </table>
          </div>
          <div className="row">
            <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LIMIT))}>上一頁</button>
            {list.length > 0 && <span className="muted small">第 {offset + 1}–{offset + list.length} 筆</span>}
            <button disabled={list.length < LIMIT} onClick={() => setOffset(offset + LIMIT)}>下一頁</button>
          </div>
        </>
      )}
    </div>
  )
}
