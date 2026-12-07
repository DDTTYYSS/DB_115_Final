import { Link, NavLink, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from './context'
import MapPage from './pages/MapPage'
import ToiletDetail from './pages/ToiletDetail'
import EditToilet from './pages/EditToilet'
import NewToilet from './pages/NewToilet'
import Revisions from './pages/Revisions'
import Favorites from './pages/Favorites'
import Contributions from './pages/Contributions'
import { Login, Register } from './pages/Auth'
import Profile from './pages/Profile'
import ManagerToilets from './pages/manager/ManagerToilets'
import ManagerRevisions from './pages/manager/ManagerRevisions'
import ManagerAnnouncements from './pages/manager/ManagerAnnouncements'
import ManagerStats from './pages/manager/ManagerStats'

function RequireAuth({ manager, children }) {
  const { account, ready } = useAuth()
  const location = useLocation()
  if (!ready) return <div className="page">載入中…</div>
  if (!account) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  if (manager && !account.is_manager) return <div className="page"><div className="banner error">此頁面僅限管理單位使用。</div></div>
  return children
}

function Header() {
  const { account, logout } = useAuth()
  const navigate = useNavigate()
  return (
    <header className="topbar">
      <NavLink to="/" className="brand"><span className="brand-mark">WC</span>找廁所</NavLink>
      <nav>
        <NavLink to="/" end>地圖</NavLink>
        <NavLink to="/toilets/new">新增廁所</NavLink>
        {account && <NavLink to="/favorites">我的收藏</NavLink>}
        {account && <NavLink to="/contributions">我的貢獻</NavLink>}
        {account?.is_manager && (
          <>
            <span className="nav-sep">管理單位</span>
            <NavLink to="/manager" end>轄下廁所</NavLink>
            <NavLink to="/manager/revisions">待審建議</NavLink>
            <NavLink to="/manager/stats">統計</NavLink>
          </>
        )}
      </nav>
      <div className="account">
        {account ? (
          <>
            <span className="avatar" aria-hidden="true">{Array.from(account.display_name || '?')[0]}</span>
            <NavLink to="/profile">{account.display_name}</NavLink>
            <button className="link" onClick={() => { logout(); navigate('/') }}>登出</button>
          </>
        ) : (
          <>
            <NavLink to="/login">登入</NavLink>
            <NavLink to="/register" className="cta">註冊</NavLink>
          </>
        )}
      </div>
    </header>
  )
}

export default function App() {
  return (
    <div className="app">
      <Header />
      <main>
        <Routes>
          <Route path="/" element={<MapPage />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/toilets/new" element={<RequireAuth><NewToilet /></RequireAuth>} />
          <Route path="/toilets/:id" element={<ToiletDetail />} />
          <Route path="/toilets/:id/edit" element={<RequireAuth><EditToilet /></RequireAuth>} />
          <Route path="/toilets/:id/revisions" element={<Revisions />} />
          <Route path="/favorites" element={<RequireAuth><Favorites /></RequireAuth>} />
          <Route path="/contributions" element={<RequireAuth><Contributions /></RequireAuth>} />
          <Route path="/profile" element={<RequireAuth><Profile /></RequireAuth>} />
          <Route path="/manager" element={<RequireAuth manager><ManagerToilets /></RequireAuth>} />
          <Route path="/manager/revisions" element={<RequireAuth manager><ManagerRevisions /></RequireAuth>} />
          <Route path="/manager/stats" element={<RequireAuth manager><ManagerStats /></RequireAuth>} />
          <Route path="/manager/toilets/:id/announcements" element={<RequireAuth manager><ManagerAnnouncements /></RequireAuth>} />
          <Route path="*" element={<div className="page"><div className="empty">找不到這個頁面。<Link to="/">回到地圖</Link></div></div>} />
        </Routes>
      </main>
    </div>
  )
}
