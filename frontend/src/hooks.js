import { useEffect, useRef } from 'react'

// 資料同步：分頁在前景時每隔幾秒重新向後端取資料，切回分頁時也立刻取一次。
// 另一個前端做的修改（新評論、認領、審核結果…）不用手動重新整理就會出現。
export function useAutoRefresh(refresh, ms = 4000) {
  const saved = useRef(refresh)
  saved.current = refresh
  useEffect(() => {
    const tick = () => { if (!document.hidden) saved.current() }
    const timer = setInterval(tick, ms)
    document.addEventListener('visibilitychange', tick)
    window.addEventListener('focus', tick)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
      window.removeEventListener('focus', tick)
    }
  }, [ms])
}
