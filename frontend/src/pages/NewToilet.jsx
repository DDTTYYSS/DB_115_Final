import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { ErrorBox } from '../components/common'
import ToiletFields, { emptyForm } from '../components/ToiletFields'
import { hoursToApi, validateHours } from '../util'

export default function NewToilet() {
  const navigate = useNavigate()
  const [form, setForm] = useState(emptyForm())
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    if (form.latitude === null || form.longitude === null) return setError('請先在地圖上點選廁所位置')
    const bad = validateHours(form.hours)
    if (bad) return setError(bad)
    setBusy(true)
    try {
      const r = await api.createToilet({
        toilet_name: form.toilet_name.trim(),
        address: form.address.trim(),
        latitude: form.latitude,
        longitude: form.longitude,
        category_id: Number(form.category_id),
        floor_description: form.floor_description.trim() || null,
        description: form.description.trim() || null,
        amenities: Object.entries(form.amenities)
          .filter(([, s]) => s !== 'Unknown')
          .map(([id, s]) => ({ amenity_id: Number(id), availability_status: s })),
        opening_hours: hoursToApi(form.hours),
      })
      navigate(`/toilets/${r.toilet_id}`)
    } catch (err) {
      setError(err.detail)
    } finally { setBusy(false) }
  }

  return (
    <div className="page narrow">
      <h2>新增廁所</h2>
      <div className="banner info">新增後會立即公開在地圖上。新增者不會因此取得管理權，也不能刪除這個地點。</div>
      <form onSubmit={submit}>
        <ToiletFields form={form} onChange={setForm} />
        <ErrorBox error={error} />
        <div className="row">
          <button type="submit" className="primary" disabled={busy}>新增</button>
          <Link className="button" to="/">取消</Link>
        </div>
      </form>
    </div>
  )
}
