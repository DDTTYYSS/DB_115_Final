import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { ErrorBox, ToiletCard } from '../components/common'

export default function Favorites() {
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  const load = useCallback(() => api.favorites().then(setList).catch((e) => setError(e.detail)), [])
  useEffect(() => { load() }, [load])

  const remove = async (t) => {
    try {
      await api.removeFavorite(t.toilet_id)
      load()
    } catch (e) { setError(e.detail) }
  }

  return (
    <div className="page narrow">
      <h2>我的收藏</h2>
      <ErrorBox error={error} />
      {!list && !error && '載入中…'}
      {list && list.length === 0 && <div className="empty">還沒有收藏任何廁所。到<Link to="/">地圖</Link>找一間吧。</div>}
      {(list || []).map((t) => (
        <ToiletCard key={t.toilet_id} t={t} extra={<div><button className="link danger" onClick={() => remove(t)}>移出收藏</button></div>} />
      ))}
    </div>
  )
}
