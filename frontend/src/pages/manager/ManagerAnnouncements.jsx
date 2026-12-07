import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../../api'
import { ErrorBox } from '../../components/common'
import { ANNOUNCEMENT_STATUS_LABEL, fmtTime, toLocalInput } from '../../util'

const blank = { title: '', content: '', expires_at: '' }

export default function ManagerAnnouncements() {
  const { id } = useParams()
  const [toilet, setToilet] = useState(null)
  const [list, setList] = useState(null)
  const [form, setForm] = useState(blank)
  const [editing, setEditing] = useState(null) // 正在編輯的 Announcement；null 表示新增
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      const [t, items] = await Promise.all([api.toilet(id, { track: false }), api.managerAnnouncements(id)])
      setToilet(t)
      setList(items)
    } catch (e) { setError(e.detail) }
  }, [id])
  useEffect(() => { load() }, [load])

  const reset = () => { setEditing(null); setForm(blank) }
  const startEdit = (a) => {
    setEditing(a)
    setForm({ title: a.title, content: a.content, expires_at: toLocalInput(a.expires_at) })
    document.querySelector('main')?.scrollTo({ top: 0, behavior: 'smooth' })   // 捲動容器是 <main>
  }
  const payload = () => ({
    title: form.title.trim(),
    content: form.content.trim(),
    expires_at: form.expires_at ? new Date(form.expires_at).toISOString() : null,
  })

  // status：新增時為 Draft / Published；編輯時為 null（不改狀態）
  const save = async (status) => {
    if (!form.title.trim() || !form.content.trim()) return setError('請填寫標題與內容')
    setBusy(true)
    setError('')
    try {
      if (editing) await api.updateAnnouncement(editing.announcement_id, status ? { ...payload(), announcement_status: status } : payload())
      else await api.createAnnouncement(id, { ...payload(), announcement_status: status })
      reset()
      load()
    } catch (e) { setError(e.detail) } finally { setBusy(false) }
  }
  const setStatus = async (a, status) => {
    setError('')
    try {
      await api.updateAnnouncement(a.announcement_id, { announcement_status: status })
      load()
    } catch (e) { setError(e.detail) }
  }

  if (!list) return <div className="page"><ErrorBox error={error} />{!error && '載入中…'}</div>

  return (
    <div className="page narrow">
      <div className="row between wrap">
        <h2>公告管理：{toilet.toilet_name}</h2>
        <Link className="button" to={`/toilets/${id}`}>回到廁所頁面</Link>
      </div>

      <form className="card" onSubmit={(e) => e.preventDefault()}>
        <strong>{editing ? `編輯公告 #${editing.announcement_id}（${ANNOUNCEMENT_STATUS_LABEL[editing.announcement_status]}）` : '新增公告'}</strong>
        <label>標題
          <input maxLength={100} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="例如：12/20–12/25 整修暫停開放" />
        </label>
        <label>內容
          <textarea rows={4} value={form.content} onChange={(e) => setForm({ ...form, content: e.target.value })} />
        </label>
        <label>失效時間（選填，留空表示無期限）
          <input type="datetime-local" value={form.expires_at} onChange={(e) => setForm({ ...form, expires_at: e.target.value })} />
        </label>
        <ErrorBox error={error} />
        <div className="row wrap">
          {editing ? (
            <>
              <button type="button" className="primary" disabled={busy} onClick={() => save(null)}>儲存修改</button>
              {editing.announcement_status === 'Draft' && <button type="button" disabled={busy} onClick={() => save('Published')}>儲存並發布</button>}
              <button type="button" onClick={reset}>取消</button>
            </>
          ) : (
            <>
              <button type="button" className="primary" disabled={busy} onClick={() => save('Published')}>發布</button>
              <button type="button" disabled={busy} onClick={() => save('Draft')}>存為草稿</button>
            </>
          )}
        </div>
      </form>

      {list.length === 0 && <div className="empty">這間廁所還沒有公告。</div>}
      {list.map((a) => (
        <div className="card" key={a.announcement_id}>
          <div className="row between wrap">
            <strong>{a.title}</strong>
            <span className={`badge ann-${a.announcement_status}`}>{ANNOUNCEMENT_STATUS_LABEL[a.announcement_status] || a.announcement_status}</span>
          </div>
          <p>{a.content}</p>
          <div className="muted small">
            {a.published_at ? `發布：${fmtTime(a.published_at)}` : '尚未發布'}
            {a.expires_at && `　失效：${fmtTime(a.expires_at)}`}
          </div>
          <div className="row small">
            {a.announcement_status !== 'Archived' && <button className="link" onClick={() => startEdit(a)}>編輯</button>}
            {a.announcement_status === 'Draft' && <button className="link" onClick={() => setStatus(a, 'Published')}>發布</button>}
            {a.announcement_status === 'Published' && <button className="link danger" onClick={() => setStatus(a, 'Archived')}>下架</button>}
          </div>
        </div>
      ))}
    </div>
  )
}
