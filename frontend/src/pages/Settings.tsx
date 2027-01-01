import { useEffect, useState, type FormEvent } from 'react'
import { BellRing, CheckCircle2, KeyRound, LockKeyhole, Palette, Save, ShieldCheck, UserCog } from 'lucide-react'
import { api, errorMessage } from '../api'
import { useAuth } from '../auth'
import { Badge, Card, Field, Notice, PageHeader, Spinner, Toggle } from '../components/ui'

const AUTONOMY = [
  { level: 1, title: 'Level 1 · Suggestion', text: 'The assistant proposes every action and executes nothing until you explicitly approve it. Even low-risk tools wait in the Approval Center.' },
  { level: 2, title: 'Level 2 · Approval', text: 'Low-risk tools run immediately. Tools with side effects, such as writing a workspace file, are prepared and wait for your approval.' },
  { level: 3, title: 'Level 3 · Bounded autonomous', text: 'Approved medium-risk local tools run within permission and resource limits. High-risk actions still need approval. The agent can never expand its own permissions.' },
]

export default function Settings() {
  const { user, refresh } = useAuth()
  const [name, setName] = useState(user?.name || '')
  const [autonomy, setAutonomy] = useState<number>(Number(user?.preferences?.autonomy_level || 2))
  const [memoryEnabled, setMemoryEnabled] = useState<boolean>(user?.preferences?.memory_enabled !== false)
  const [theme, setTheme] = useState<'dark' | 'light'>(user?.preferences?.theme === 'light' ? 'light' : 'dark')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [pwBusy, setPwBusy] = useState(false)
  const [verifyBusy, setVerifyBusy] = useState(false)
  const [verifyToken, setVerifyToken] = useState<string | null>(null)

  useEffect(() => {
    if (user) {
      setName(user.name)
      setAutonomy(Number(user.preferences?.autonomy_level || 2))
      setMemoryEnabled(user.preferences?.memory_enabled !== false)
      setTheme(user.preferences?.theme === 'light' ? 'light' : 'dark')
    }
  }, [user])

  async function saveProfile(e: FormEvent) {
    e.preventDefault(); setSaving(true); setError(''); setNotice('')
    try {
      await api('/api/users/me', { method: 'PATCH', body: { name: name.trim() } })
      await api('/api/users/me/preferences', { method: 'PATCH', body: { autonomy_level: autonomy, memory_enabled: memoryEnabled, theme } })
      await refresh()
      setNotice('Settings saved. Your autonomy level, memory setting, theme and profile are updated.')
    } catch (err) { setError(errorMessage(err)) } finally { setSaving(false) }
  }

  async function changePassword(e: FormEvent) {
    e.preventDefault(); setError(''); setNotice('')
    if (newPassword !== confirmPassword) { setError('New passwords do not match.'); return }
    setPwBusy(true)
    try {
      const data = await api('/api/auth/change-password', { method: 'POST', body: { current_password: currentPassword, new_password: newPassword } })
      setCurrentPassword(''); setNewPassword(''); setConfirmPassword('')
      setNotice(data.message || 'Password changed. Other sessions were revoked.')
    } catch (err) { setError(errorMessage(err)) } finally { setPwBusy(false) }
  }

  async function resendVerification() {
    setVerifyBusy(true); setError(''); setNotice('')
    try {
      const data = await api('/api/auth/resend-verification', { method: 'POST' })
      if (data.debug_token) { setVerifyToken(data.debug_token); setNotice('Email delivery is not configured, so a verification token is available below for local development.') }
      else setNotice('Verification email sent.')
      if (data.ok && !data.debug_token && data.message) setNotice(data.message)
    } catch (err) { setError(errorMessage(err)) } finally { setVerifyBusy(false) }
  }

  async function verifyNow() {
    if (!verifyToken) return
    try {
      await api('/api/auth/verify-email', { method: 'POST', body: { token: verifyToken } })
      setVerifyToken(null); await refresh(); setNotice('Email verified.')
    } catch (err) { setError(errorMessage(err)) }
  }

  if (!user) return <Spinner />

  return (
    <div>
      <PageHeader title="Settings" subtitle="Control autonomy, memory, theme, account details and password. Changes apply to the real backend session." />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      <div className="settings-grid">
        <div>
          <form onSubmit={saveProfile} className="form-stack">
            <Card title="Profile & appearance">
              <div className="form-stack">
                <div className="form-row">
                  <Field label="Display name"><input className="input" required value={name} maxLength={120} onChange={(e) => setName(e.target.value)} /></Field>
                  <Field label="Email" hint="Contact the operator to change the sign-in email."><input className="input" value={user.email} disabled /></Field>
                </div>
                <div>
                  <span className="field-label"><Palette size={14} /> Theme</span>
                  <div className="theme-options">
                    <button type="button" className={`theme-option dark ${theme === 'dark' ? 'selected' : ''}`} onClick={() => setTheme('dark')}><span className="theme-preview dark" /><b>Dark</b><small>Low-light workspace</small></button>
                    <button type="button" className={`theme-option light ${theme === 'light' ? 'selected' : ''}`} onClick={() => setTheme('light')}><span className="theme-preview light" /><b>Light</b><small>Bright workspace</small></button>
                  </div>
                </div>
              </div>
            </Card>

            <Card title="Autonomy & permissions">
              <div className="autonomy-options">
                {AUTONOMY.map((opt) => (
                  <button key={opt.level} type="button" className={`autonomy-option ${autonomy === opt.level ? 'selected' : ''}`} onClick={() => setAutonomy(opt.level)}>
                    <span className="radio-dot">{autonomy === opt.level && <span />}</span>
                    <div><b>{opt.title}</b><p>{opt.text}</p></div>
                    {autonomy === opt.level && <CheckCircle2 size={18} />}
                  </button>
                ))}
              </div>
              <Notice tone="info">Permissions are enforced on the server in the tool execution layer. Changing this setting cannot bypass role checks, disabled tools, emergency stop or mandatory approval rules.</Notice>
            </Card>

            <Card title="Memory & learning defaults">
              <div className="setting-row">
                <div><b><LockKeyhole size={15} /> Personal memory</b><p className="muted">Allow the assistant to save and retrieve memories for your account. Existing memories stay until you delete them in the Memory Center.</p></div>
                <Toggle checked={memoryEnabled} onChange={setMemoryEnabled} label="Personal memory" />
              </div>
              <div className="setting-row">
                <div><b><ShieldCheck size={15} /> Shared learning consent</b><p className="muted">Controlled separately in the Privacy Center so every consent change is recorded with its own audit entry.</p></div>
                <a className="btn btn-outline btn-sm" href="/app/privacy">Open Privacy Center</a>
              </div>
            </Card>

            <button className="btn btn-primary" disabled={saving}><Save size={16} /> {saving ? 'Saving…' : 'Save settings'}</button>
          </form>
        </div>

        <div>
          <Card title="Account">
            <dl className="kv">
              <div><dt>Account ID</dt><dd><code className="small-code">{user.id}</code></dd></div>
              <div><dt>Role</dt><dd><Badge tone={user.role === 'admin' ? 'violet' : 'info'}>{user.role}</Badge></dd></div>
              <div><dt>Status</dt><dd><Badge tone={user.status === 'active' ? 'good' : 'warn'}>{user.status.replace(/_/g, ' ')}</Badge></dd></div>
              <div><dt>Email verified</dt><dd>{user.email_verified ? <Badge tone="good">verified</Badge> : <Badge tone="warn">not verified</Badge>}</dd></div>
              <div><dt>Member since</dt><dd>{new Date(user.created_at).toLocaleDateString()}</dd></div>
            </dl>
            {!user.email_verified && (
              <div className="verify-box">
                <p className="muted">Verify your email to secure account recovery.</p>
                <button className="btn btn-outline btn-sm" disabled={verifyBusy} onClick={resendVerification}><BellRing size={15} /> {verifyBusy ? 'Preparing…' : 'Resend verification'}</button>
                {verifyToken && <button className="btn btn-primary btn-sm" onClick={verifyNow}><CheckCircle2 size={15} /> Verify now (development)</button>}
              </div>
            )}
            <p className="fine">Need to leave? Request account deletion and encrypted export in the Privacy Center.</p>
          </Card>

          <Card title="Change password">
            <form onSubmit={changePassword} className="form-stack">
              <Field label="Current password"><input className="input" type="password" required autoComplete="current-password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} /></Field>
              <Field label="New password" hint="At least 10 characters with a letter and a number."><input className="input" type="password" required autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} /></Field>
              <Field label="Confirm new password"><input className="input" type="password" required autoComplete="new-password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} /></Field>
              <button className="btn btn-outline" disabled={pwBusy}><KeyRound size={16} /> {pwBusy ? 'Updating…' : 'Change password'}</button>
            </form>
            <p className="fine">Changing your password revokes all other sessions. Your current session stays signed in.</p>
          </Card>

          <Card title="Unlimited usage">
            <div className="unlimited-box"><UserCog size={20} /><div><b>No artificial quotas.</b><p>There are no token allowances, message limits, hourly limits, paid credits or subscription gates. Only physical hardware and model context window limits apply, plus administrator infrastructure controls.</p></div></div>
          </Card>
        </div>
      </div>
    </div>
  )
}
