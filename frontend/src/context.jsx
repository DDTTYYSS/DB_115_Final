import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, getToken, setToken } from './api'

const AuthContext = createContext(null)
const MetaContext = createContext({ categories: [], amenities: [], report_threshold: 3 })

export const useAuth = () => useContext(AuthContext)
export const useMeta = () => useContext(MetaContext)

export function Providers({ children }) {
  const [account, setAccount] = useState(null)
  const [ready, setReady] = useState(!getToken())
  const [meta, setMeta] = useState({ categories: [], amenities: [], report_threshold: 3 })
  const [metaError, setMetaError] = useState('')

  const refresh = useCallback(async () => {
    if (!getToken()) {
      setAccount(null)
      return null
    }
    try {
      const a = await api.me()
      setAccount(a)
      return a
    } catch (e) {
      if (e.status === 401) {
        setToken(null)
        setAccount(null)
      }
      return null
    }
  }, [])

  useEffect(() => {
    refresh().finally(() => setReady(true))
    api
      .meta()
      .then(setMeta)
      .catch((e) => setMetaError(e.detail || '無法載入參考資料'))
  }, [refresh])

  const signIn = ({ token, account: a }) => {
    setToken(token)
    setAccount(a)
  }
  const logout = () => {
    setToken(null)
    setAccount(null)
  }

  return (
    <AuthContext.Provider value={{ account, ready, refresh, signIn, logout, setAccount }}>
      <MetaContext.Provider value={meta}>
        {metaError && <div className="banner error">{metaError}</div>}
        {children}
      </MetaContext.Provider>
    </AuthContext.Provider>
  )
}
