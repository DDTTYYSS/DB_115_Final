import { useState } from 'react'
import { api } from '../api'
import { useAuth } from '../context'
import { ErrorBox } from '../components/common'

export default function Profile() {
  const { account, setAccount } = useAuth()
  const [name, setName] = useState(account.display_name)
  const [nameMsg, setNameMsg] = useState('')
  const [nameErr, setNameErr] = useState('')
  const [oldPw, setOldPw] = useState('')
  const [newPw, setNewPw] = useState('')
  const [newPw2, setNewPw2] = useState('')
  const [pwMsg, setPwMsg] = useState('')
  const [pwErr, setPwErr] = useState('')

  const saveName = async (e) => {
    e.preventDefault()
    setNameMsg(''); setNameErr('')
    try {
      const a = await api.updateMe({ display_name: name.trim() })
      setAccount(a)
      setNameMsg('已更新顯示名稱。')
    } catch (err) { setNameErr(err.detail) }
  }
  const savePw = async (e) => {
    e.preventDefault()
    setPwMsg(''); setPwErr('')
    if (newPw !== newPw2) return setPwErr('兩次輸入的新密碼不一致')
    try {
      await api.changePassword({ old_password: oldPw, new_password: newPw })
      setOldPw(''); setNewPw(''); setNewPw2('')
      setPwMsg('密碼已更新。')
    } catch (err) { setPwErr(err.detail) }
  }

  return (
    <div className="page tiny">
      <h2>帳號設定</h2>
      <div className="card">
        <div className="small muted">Email</div>
        <div>{account.email}</div>
        {account.is_manager && (
          <>
            <div className="small muted">所屬管理單位</div>
            <ul>{account.units.map((u) => <li key={u.unit_id}>{u.unit_name}</li>)}</ul>
          </>
        )}
      </div>

      <form className="card" onSubmit={saveName}>
        <label>顯示名稱
          <input required maxLength={50} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <ErrorBox error={nameErr} />
        {nameMsg && <div className="banner success">{nameMsg}</div>}
        <button type="submit" className="primary">更新名稱</button>
      </form>

      <form className="card" onSubmit={savePw}>
        <label>目前密碼
          <input type="password" required value={oldPw} onChange={(e) => setOldPw(e.target.value)} autoComplete="current-password" />
        </label>
        <label>新密碼
          <input type="password" required minLength={8} value={newPw} onChange={(e) => setNewPw(e.target.value)} autoComplete="new-password" />
        </label>
        <label>再次輸入新密碼
          <input type="password" required minLength={8} value={newPw2} onChange={(e) => setNewPw2(e.target.value)} autoComplete="new-password" />
        </label>
        <ErrorBox error={pwErr} />
        {pwMsg && <div className="banner success">{pwMsg}</div>}
        <button type="submit" className="primary">變更密碼</button>
      </form>
    </div>
  )
}
