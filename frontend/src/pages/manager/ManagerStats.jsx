import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../api'
import { useAuth } from '../../context'
import { ErrorBox } from '../../components/common'
import { fmtPercent, fmtRating, num } from '../../util'

// 近 12 個月趨勢：長條為評論數，折線為平均評分（1–5）
function TrendChart({ trend }) {
  if (!trend || trend.length === 0) return <div className="muted">近 12 個月沒有評論。</div>
  const W = 720, H = 240, L = 44, R = 44, T = 16, B = 34
  const iw = W - L - R, ih = H - T - B
  const maxCount = Math.max(1, ...trend.map((d) => Number(d.review_count) || 0))
  const step = iw / trend.length
  const bw = Math.min(36, step * 0.6)
  const x = (i) => L + step * i + step / 2
  const yCount = (c) => T + ih - (c / maxCount) * ih
  const yRating = (r) => T + ih - ((r - 1) / 4) * ih
  const pts = trend.map((d, i) => ({ i, r: num(d.avg_rating) })).filter((p) => p.r !== null)
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label="近 12 個月評價趨勢">
      {[1, 2, 3, 4, 5].map((r) => (
        <g key={r}>
          <line x1={L} x2={W - R} y1={yRating(r)} y2={yRating(r)} stroke="#edf0f3" />
          <text x={W - R + 6} y={yRating(r) + 4} fontSize="11" fill="#c2410c">{r}</text>
        </g>
      ))}
      <text x={L - 6} y={yCount(maxCount) + 4} fontSize="11" textAnchor="end" fill="#0b7285">{maxCount.toLocaleString()}</text>
      <text x={L - 6} y={yCount(0) + 4} fontSize="11" textAnchor="end" fill="#0b7285">0</text>
      {trend.map((d, i) => (
        <g key={d.month}>
          <rect x={x(i) - bw / 2} y={yCount(Number(d.review_count) || 0)} width={bw} height={T + ih - yCount(Number(d.review_count) || 0)} fill="#9fd8e2">
            <title>{d.month}：{d.review_count} 則評論，平均 {fmtRating(d.avg_rating)}</title>
          </rect>
          <text x={x(i)} y={H - 14} fontSize="10" textAnchor="middle" fill="#495057">{String(d.month).slice(2)}</text>
        </g>
      ))}
      {pts.length > 1 && <polyline fill="none" stroke="#e8590c" strokeWidth="2" points={pts.map((p) => `${x(p.i)},${yRating(p.r)}`).join(' ')} />}
      {pts.map((p) => <circle key={p.i} cx={x(p.i)} cy={yRating(p.r)} r="3.5" fill="#e8590c" />)}
      <text x={L} y={H - 1} fontSize="11" fill="#0b7285">■ 評論數（左軸）</text>
      <text x={L + 130} y={H - 1} fontSize="11" fill="#c2410c">● 平均評分（右軸）</text>
    </svg>
  )
}

export default function ManagerStats() {
  const { account } = useAuth()
  const [unitId, setUnitId] = useState('')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    setData(null)
    setError('')
    api.managerStats(unitId).then(setData).catch((e) => setError(e.detail))
  }, [unitId])

  const s = data?.summary
  return (
    <div className="page">
      <div className="row between wrap page-head">
        <h2>轄下廁所統計</h2>
        <label className="inline">管理單位
          <select value={unitId} onChange={(e) => setUnitId(e.target.value)}>
            <option value="">全部</option>
            {account.units.map((u) => <option key={u.unit_id} value={u.unit_id}>{u.unit_name}</option>)}
          </select>
        </label>
      </div>
      <ErrorBox error={error} />
      {!data && !error && <div className="empty">統計計算中…</div>}
      {data && (
        <>
          <div className="stat-tiles">
            <div className="tile"><div className="muted small">廁所數</div><div className="big">{Number(s.toilet_count).toLocaleString()}</div></div>
            <div className="tile"><div className="muted small">評論數</div><div className="big">{Number(s.review_count).toLocaleString()}</div></div>
            <div className="tile"><div className="muted small">平均評分</div><div className="big">{fmtRating(s.avg_rating)}</div></div>
            <div className="tile"><div className="muted small">低評分比例（≤ 2 星）</div><div className="big">{fmtPercent(s.low_rating_ratio)}</div></div>
            <div className="tile">
              <div className="muted small">待審建議</div>
              <div className="big">{s.pending_revisions > 0 ? <Link to="/manager/revisions">{s.pending_revisions}</Link> : 0}</div>
            </div>
          </div>

          <h3>近 12 個月評價趨勢</h3>
          <TrendChart trend={data.trend} />

          <h3>各廁所表現（平均評分由低到高，最多 50 間）</h3>
          <div className="table-scroll">
          <table className="data">
            <thead>
              <tr><th>名稱</th><th>平均評分</th><th>近 90 天平均</th><th>變化</th><th>評論數</th><th>低評分比例</th></tr>
            </thead>
            <tbody>
              {(data.toilets || []).map((t) => {
                const a = num(t.avg_rating), r = num(t.recent_avg_rating)
                const d = a !== null && r !== null ? r - a : null
                return (
                  <tr key={t.toilet_id}>
                    <td><Link to={`/toilets/${t.toilet_id}`}>{t.toilet_name}</Link></td>
                    <td>{fmtRating(t.avg_rating)}</td>
                    <td>{r === null ? '—' : r.toFixed(1)}</td>
                    <td className={d === null ? '' : d < -0.05 ? 'down' : d > 0.05 ? 'up' : ''}>
                      {d === null ? '—' : `${d > 0 ? '▲' : d < 0 ? '▼' : ''} ${Math.abs(d).toFixed(2)}`}
                    </td>
                    <td>{t.review_count}</td>
                    <td>{fmtPercent(t.low_rating_ratio)}</td>
                  </tr>
                )
              })}
              {(data.toilets || []).length === 0 && <tr><td colSpan={6} className="muted">轄下廁所還沒有評論。</td></tr>}
            </tbody>
          </table>
          </div>
        </>
      )}
    </div>
  )
}
