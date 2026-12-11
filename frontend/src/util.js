export const WEEKDAYS = ['週日', '週一', '週二', '週三', '週四', '週五', '週六']

export const OPERATION_LABEL = {
  Open: '正常開放',
  TemporarilyClosed: '暫停開放',
  PermanentlyClosed: '永久關閉',
}
export const AVAILABILITY_LABEL = { Available: '有', Unavailable: '無', Unknown: '不確定' }
export const REVISION_TYPE_LABEL = {
  DirectUserEdit: '使用者直接修改',
  UserSuggestion: '使用者建議',
  ManagerEdit: '管理單位修改',
}
export const REVISION_STATUS_LABEL = { Pending: '待審核', Applied: '已套用', Rejected: '已拒絕' }
export const ANNOUNCEMENT_STATUS_LABEL = { Draft: '草稿', Published: '已發布', Archived: '已下架' }
export const CONTENT_STATUS_LABEL = { Active: '正常', Deleted: '已刪除', Hidden: '已隱藏' }

const FIELD_LABEL = {
  toilet_name: '名稱',
  address: '地址',
  floor_description: '樓層',
  description: '說明',
  latitude: '緯度',
  longitude: '經度',
  category_id: '類別',
  operation_status: '使用狀態',
}

export const hhmm = (t) => (t ? String(t).slice(0, 5) : '')
export const num = (v) => (v === null || v === undefined || v === '' ? null : Number(v))

export function fmtTime(s) {
  if (!s) return ''
  const d = new Date(s)
  return isNaN(d) ? String(s) : d.toLocaleString('zh-TW', { hour12: false })
}
export function fmtDate(s) {
  if (!s) return ''
  const d = new Date(s)
  return isNaN(d) ? String(s) : d.toLocaleDateString('zh-TW')
}
export function fmtRating(v) {
  const n = num(v)
  return n === null ? '尚無評分' : n.toFixed(1)
}
export function fmtDistance(m) {
  const n = num(m)
  if (n === null) return ''
  return n >= 1000 ? `${(n / 1000).toFixed(1)} 公里` : `${Math.round(n)} 公尺`
}
export const fmtPercent = (v) => (num(v) === null ? '—' : `${(num(v) * 100).toFixed(1)}%`)

// ---- 開放時間：{ weekday: [{open, close}] } <-> API 各種形狀 ----

export function hoursFromApi(list) {
  const out = {}
  for (let w = 0; w < 7; w++) out[w] = []
  const sorted = [...(list || [])].sort((a, b) => a.weekday - b.weekday || a.period_no - b.period_no)
  for (const h of sorted) out[h.weekday].push({ open: hhmm(h.open_time), close: hhmm(h.close_time) })
  return out
}
// 'hours:<weekday>' 的值，例如 "08:00-12:00,13:00-17:00"
export const hoursToText = (periods) => (periods || []).map((p) => `${p.open}-${p.close}`).join(',')
export function hoursToApi(hours) {
  const out = []
  for (let w = 0; w < 7; w++) {
    ;(hours[w] || []).forEach((p, i) => out.push({ weekday: w, period_no: i + 1, open_time: p.open, close_time: p.close }))
  }
  return out
}
export function validateHours(hours) {
  for (let w = 0; w < 7; w++) {
    const ps = hours[w] || []
    for (let i = 0; i < ps.length; i++) {
      const p = ps[i]
      if (!p.open || !p.close) return `${WEEKDAYS[w]}有時段未填完整`
      if (p.close <= p.open) return `${WEEKDAYS[w]}的關閉時間必須晚於開放時間（營業到午夜請勾選「到午夜」；跨午夜請拆成兩天）`
      if (i > 0 && p.open < ps[i - 1].close) return `${WEEKDAYS[w]}的時段重疊或未依時間排序`
    }
  }
  return null
}
export function fmtPeriods(periods) {
  if (!periods || periods.length === 0) return '不開放'
  // 00:00–24:00 是目前的約定；00:00–23:59 是舊約定，修改紀錄中的歷史值仍會出現
  if (periods.length === 1 && periods[0].open === '00:00' && ['24:00', '23:59'].includes(periods[0].close)) return '24 小時'
  return periods.map((p) => `${p.open}–${p.close}`).join('、')
}
function fmtHoursText(v) {
  if (v === null || v === undefined || v === '') return '不開放'
  return fmtPeriods(
    String(v)
      .split(',')
      .map((s) => {
        const [open, close] = s.split('-')
        return { open: hhmm(open), close: hhmm(close) }
      }),
  )
}

// ---- 修改紀錄的欄位與值轉成看得懂的文字 ----

export function fieldLabel(fieldName, meta) {
  if (fieldName.startsWith('amenity:')) {
    const id = Number(fieldName.slice(8))
    const a = (meta?.amenities || []).find((x) => x.amenity_id === id)
    return `設施：${a ? a.amenity_name : id}`
  }
  if (fieldName.startsWith('hours:')) return `開放時間：${WEEKDAYS[Number(fieldName.slice(6))] || fieldName}`
  return FIELD_LABEL[fieldName] || fieldName
}
export function fieldValue(fieldName, value, meta) {
  if (fieldName.startsWith('hours:')) return fmtHoursText(value)
  if (value === null || value === undefined || value === '') return '（空）'
  if (fieldName.startsWith('amenity:')) return AVAILABILITY_LABEL[value] || value
  if (fieldName === 'operation_status') return OPERATION_LABEL[value] || value
  if (fieldName === 'category_id') {
    const c = (meta?.categories || []).find((x) => String(x.category_id) === String(value))
    return c ? c.category_name : value
  }
  return String(value)
}

// 與後端 revisions.same_value 相同：空字串與 null 相同；開放時間的 23:59（舊約定）視為 24:00
export function sameValue(fieldName, a, b) {
  const norm = (v) => {
    if (v === null || v === undefined || v === '') return null
    if (!fieldName.startsWith('hours:')) return String(v)
    return String(v).split(',').map((p) => {
      const [o, c] = p.trim().split('-')
      return `${o}-${c === '23:59' ? '24:00' : c}`
    }).join(',')
  }
  return norm(a) === norm(b)
}

// 409 回應中的衝突欄位，轉成一行一個的文字（給確認框與錯誤訊息用）
export function conflictLines(conflicts, meta, withValues = true) {
  return (conflicts || []).map((c) => withValues
    ? `・${fieldLabel(c.field_name, meta)}：原本 ${fieldValue(c.field_name, c.expected, meta)}，目前 ${fieldValue(c.field_name, c.current_value, meta)}，將改為 ${fieldValue(c.field_name, c.new_value, meta)}`
    : `・${fieldLabel(c.field_name, meta)}`).join('\n')
}

export const toLocalInput = (iso) => {
  if (!iso) return ''
  const d = new Date(iso)
  if (isNaN(d)) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}
