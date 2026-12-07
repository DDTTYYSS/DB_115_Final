import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { useMeta } from '../context'
import { ErrorBox } from '../components/common'
import ToiletFields, { formFromDetail } from '../components/ToiletFields'
import { fieldLabel, fieldValue, hoursToText, validateHours } from '../util'

const SCALARS = ['toilet_name', 'address', 'floor_description', 'description', 'category_id', 'operation_status', 'latitude', 'longitude']

// 只挑出有變動的欄位，組成 revision 的 changes
export function diffChanges(before, after) {
  const changes = []
  for (const f of SCALARS) {
    const a = before[f] === null || before[f] === undefined ? '' : String(before[f])
    const b = after[f] === null || after[f] === undefined ? '' : String(after[f]).trim()
    if (a !== b) changes.push({ field_name: f, new_value: b })
  }
  const ids = new Set([...Object.keys(before.amenities), ...Object.keys(after.amenities)])
  for (const id of ids) {
    const a = before.amenities[id] || 'Unknown'
    const b = after.amenities[id] || 'Unknown'
    if (a !== b) changes.push({ field_name: `amenity:${id}`, new_value: b })
  }
  for (let w = 0; w < 7; w++) {
    const a = hoursToText(before.hours[w])
    const b = hoursToText(after.hours[w])
    if (a !== b) changes.push({ field_name: `hours:${w}`, new_value: b })
  }
  return changes
}

export default function EditToilet() {
  const { id } = useParams()
  const meta = useMeta()
  const [toilet, setToilet] = useState(null)
  const [original, setOriginal] = useState(null)
  const [form, setForm] = useState(null)
  const [error, setError] = useState('')
  const [conflict, setConflict] = useState(false)
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setError(''); setConflict(false); setResult(null)
    try {
      const t = await api.toilet(id, { track: false })
      setToilet(t)
      setOriginal(formFromDetail(t))
      setForm(formFromDetail(t))
    } catch (e) { setError(e.detail) }
  }, [id])
  useEffect(() => { load() }, [load])

  if (!form) return <div className="page"><ErrorBox error={error} />{!error && '載入中…'}</div>

  const changes = diffChanges(original, form)
  const suggestion = toilet.is_claimed && !toilet.can_manage

  const submit = async (e) => {
    e.preventDefault()
    setError(''); setConflict(false)
    const bad = validateHours(form.hours)
    if (bad) return setError(bad)
    if (changes.length === 0) return setError('沒有任何變更')
    setBusy(true)
    try {
      // version 是讀取當下的版本；直接套用的修改若版本不符，後端回 409
      const r = await api.submitRevision(id, { version: toilet.version, changes })
      setResult(r)
    } catch (err) {
      if (err.status === 409) setConflict(true)
      setError(err.detail)
    } finally { setBusy(false) }
  }

  if (result) {
    const applied = result.revision_status === 'Applied'
    return (
      <div className="page narrow">
        <div className={`banner ${applied ? 'success' : 'info'}`}>
          {applied ? '已直接更新廁所資料。' : '已送出建議，等待管理單位審核。可以在「我的貢獻」查看處理結果。'}
        </div>
        <div className="row">
          <Link className="button primary" to={`/toilets/${id}`}>回到廁所頁面</Link>
          <Link className="button" to={`/toilets/${id}/revisions`}>查看修改紀錄</Link>
        </div>
      </div>
    )
  }

  return (
    <div className="page narrow">
      <h2>{suggestion ? '提出編輯建議' : '編輯廁所'}：{toilet.toilet_name}</h2>
      <div className="banner info">
        {suggestion
          ? `這間廁所由「${toilet.management?.unit_name}」管理，你的修改會以建議送出，由管理單位核准後才生效。`
          : toilet.can_manage
            ? '你是這間廁所的管理單位，修改會立即生效並留下紀錄。'
            : '這間廁所尚未被認領，修改會立即生效並留下紀錄，其他使用者可以還原。'}
      </div>
      <form onSubmit={submit}>
        <ToiletFields form={form} onChange={setForm} showStatus />

        <fieldset>
          <legend>本次變更（{changes.length} 項）</legend>
          {changes.length === 0 ? <div className="muted">尚未修改任何欄位。</div> : (
            <ul className="small">
              {changes.map((c) => <li key={c.field_name}>{fieldLabel(c.field_name, meta)} → {fieldValue(c.field_name, c.new_value, meta)}</li>)}
            </ul>
          )}
        </fieldset>

        {conflict ? (
          <div className="banner error">
            <strong>這間廁所剛被其他人修改過。</strong>你看到的資料已經不是最新版本，這次修改沒有被套用。
            <div className="row"><button type="button" className="primary" onClick={load}>重新載入最新資料</button></div>
            <div className="small">（伺服器訊息：{error}）</div>
          </div>
        ) : <ErrorBox error={error} />}

        <div className="row">
          <button type="submit" className="primary" disabled={busy || changes.length === 0}>{suggestion ? '送出建議' : '儲存修改'}</button>
          <Link className="button" to={`/toilets/${id}`}>取消</Link>
        </div>
      </form>
    </div>
  )
}
