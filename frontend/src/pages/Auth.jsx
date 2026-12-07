import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../context'
import { ErrorBox } from '../components/common'

function AuthForm({ mode }) {
  const isRegister = mode === 'register'
  const { signIn } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const from = location.state?.from || '/'
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const r = isRegister
        ? await api.register({ email: email.trim(), password, display_name: displayName.trim() })
        : await api.login({ email: email.trim(), password })
      signIn(r)
      navigate(from, { replace: true })
    } catch (err) {
      setError(err.detail)
    } finally { setBusy(false) }
  }

  return (
    <div className="page tiny">
      <form onSubmit={submit} className="card auth-card">
        <div className="auth-head">
          <div className="brand-mark">WC</div>
          <h2>{isRegister ? '建立帳號' : '登入找廁所'}</h2>
          <div className="muted small">公共廁所資訊共享平台</div>
        </div>
        {isRegister && (
          <label>顯示名稱
            <input required maxLength={50} value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
          </label>
        )}
        <label>Email
          <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" />
        </label>
        <label>密碼
          <input type="password" required minLength={isRegister ? 8 : undefined} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={isRegister ? 'new-password' : 'current-password'} />
        </label>
        <ErrorBox error={error} />
        <button type="submit" className="primary" disabled={busy}>{isRegister ? '建立帳號' : '登入'}</button>
      </form>
      <p className="small" style={{ textAlign: 'center' }}>
        {isRegister
          ? <>已經有帳號？<Link to="/login" state={location.state}>登入</Link></>
          : <>還沒有帳號？<Link to="/register" state={location.state}>註冊</Link></>}
      </p>
    </div>
  )
}

export const Login = () => <AuthForm mode="login" />
export const Register = () => <AuthForm mode="register" />
