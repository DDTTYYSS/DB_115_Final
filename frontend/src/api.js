// 後端 API 包裝。規格見 docs/api.md。
export const API_URL = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '')

// token 放 sessionStorage：同一瀏覽器的兩個分頁可以登入不同帳號
const TOKEN_KEY = 'toilet_token'
export const getToken = () => sessionStorage.getItem(TOKEN_KEY)
export const setToken = (t) => (t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY))

// detail 一律是可直接顯示的字串（err.detail === err.message）。
// 後端回傳物件 {message, conflicts} 時（核准過期建議、還原衝突），conflicts 另外放在 err.conflicts。
export class ApiError extends Error {
  constructor(status, detail, conflicts = null) {
    super(detail)
    this.status = status
    this.detail = detail
    this.conflicts = conflicts
  }
}

function detailText(data, status) {
  const d = data && data.detail
  if (typeof d === 'string') return d
  if (d && typeof d === 'object' && typeof d.message === 'string') return d.message
  // FastAPI 的 422 驗證錯誤是陣列
  if (Array.isArray(d)) return d.map((e) => `${(e.loc || []).slice(1).join('.')}：${e.msg}`).join('；')
  return `請求失敗（HTTP ${status}）`
}

async function request(method, path, { query, body, form } = {}) {
  let url = API_URL + path
  if (query) {
    const qs = new URLSearchParams()
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null && v !== '') qs.set(k, v)
    }
    const s = qs.toString()
    if (s) url += '?' + s
  }
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let payload
  if (form) payload = form
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch(url, { method, headers, body: payload })
  } catch {
    throw new ApiError(0, '無法連線到伺服器')
  }
  if (res.status === 204) return null
  let data = null
  const text = await res.text()
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      data = null
    }
  }
  if (!res.ok) {
    const conflicts = Array.isArray(data?.detail?.conflicts) ? data.detail.conflicts : null
    throw new ApiError(res.status, detailText(data, res.status), conflicts)
  }
  return data
}

const items = (r) => (r && r.items) || []

export const api = {
  // 認證與帳號
  register: (b) => request('POST', '/auth/register', { body: b }),
  login: (b) => request('POST', '/auth/login', { body: b }),
  me: () => request('GET', '/me'),
  updateMe: (b) => request('PATCH', '/me', { body: b }),
  changePassword: (b) => request('POST', '/me/password', { body: b }),
  meta: () => request('GET', '/meta'),

  // 廁所
  searchToilets: (q) => request('GET', '/toilets', { query: q }).then(items),
  // track: false 用於背景自動更新，不寫入瀏覽紀錄
  toilet: (id, { track = true } = {}) => request('GET', `/toilets/${id}`, track ? {} : { query: { track: false } }),
  createToilet: (b) => request('POST', '/toilets', { body: b }),
  reviews: (id, limit, offset) => request('GET', `/toilets/${id}/reviews`, { query: { limit, offset } }).then(items),
  photos: (id) => request('GET', `/toilets/${id}/photos`).then(items),
  revisions: (id) => request('GET', `/toilets/${id}/revisions`).then(items),
  submitRevision: (id, b) => request('POST', `/toilets/${id}/revisions`, { body: b }),
  revertRevision: (id, rid, version) => request('POST', `/toilets/${id}/revisions/${rid}/revert`, { body: { version } }),

  // 評論、照片、收藏、檢舉
  putReview: (id, b) => request('PUT', `/toilets/${id}/review`, { body: b }),
  deleteReview: (id) => request('DELETE', `/toilets/${id}/review`),
  uploadPhoto: (id, file, caption) => {
    const form = new FormData()
    form.append('file', file)
    form.append('caption', caption || '')
    return request('POST', `/toilets/${id}/photos`, { form })
  },
  deletePhoto: (pid) => request('DELETE', `/photos/${pid}`),
  favorites: () => request('GET', '/me/favorites').then(items),
  addFavorite: (id) => request('PUT', `/favorites/${id}`),
  removeFavorite: (id) => request('DELETE', `/favorites/${id}`),
  report: (b) => request('POST', '/reports', { body: b }),
  contributions: () => request('GET', '/me/contributions'),

  // 管理單位
  managerToilets: (q) => request('GET', '/manager/toilets', { query: q }).then(items),
  claim: (b) => request('POST', '/manager/claims', { body: b }),
  release: (toiletId) => request('DELETE', `/manager/claims/${toiletId}`),
  managerRevisions: (status) => request('GET', '/manager/revisions', { query: { status } }).then(items),
  approveRevision: (rid, note, force = false) => request('POST', `/manager/revisions/${rid}/approve`, {
    body: { ...(note ? { decision_note: note } : {}), ...(force ? { force: true } : {}) },
  }),
  rejectRevision: (rid, note) => request('POST', `/manager/revisions/${rid}/reject`, { body: note ? { decision_note: note } : {} }),
  putReply: (reviewId, content) => request('PUT', `/manager/reviews/${reviewId}/reply`, { body: { content } }),
  deleteReply: (reviewId) => request('DELETE', `/manager/reviews/${reviewId}/reply`),
  managerAnnouncements: (toiletId) => request('GET', `/manager/toilets/${toiletId}/announcements`).then(items),
  createAnnouncement: (toiletId, b) => request('POST', `/manager/toilets/${toiletId}/announcements`, { body: b }),
  updateAnnouncement: (aid, b) => request('PATCH', `/manager/announcements/${aid}`, { body: b }),
  managerStats: (unitId) => request('GET', '/manager/stats', { query: { unit_id: unitId } }),
}

// /uploads/xxx.jpg 這類相對路徑要接上後端位址
export const fileUrl = (u) => (!u ? '' : /^https?:\/\//.test(u) ? u : API_URL + (u.startsWith('/') ? u : '/' + u))
