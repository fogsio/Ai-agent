import { useEffect, useState, type FormEvent } from 'react'
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { ArrowLeft, ArrowRight, CheckCircle2, KeyRound, Mail, ShieldCheck, Sparkles } from 'lucide-react'
import { api, errorMessage } from '../api'
import { useAuth } from '../auth'
import { Field, Notice, Spinner } from '../components/ui'

function AuthShell({ title, subtitle, children }: { title: string; subtitle: string; children: React.ReactNode }) {
  return (
    <div className="auth-page">
      <div className="auth-card card">
        <Link to="/" className="brand auth-brand"><span className="brand-mark"><Sparkles size={17} /></span><span>Self-Evolving <b>AI</b></span></Link>
        <h1>{title}</h1>
        <p className="muted auth-sub">{subtitle}</p>
        {children}
      </div>
      <div className="auth-aside">
        <ShieldCheck size={28} />
        <h3>Private by default. Controlled by you.</h3>
        <p>Passwords use Argon2id. Private content is encrypted with AES-256-GCM. Shared learning needs your opt-in and an administrator review.</p>
        <ul>
          <li>No artificial message, token or hourly quotas</li>
          <li>Review, export or delete your data</li>
          <li>Approve tool side effects before they run</li>
        </ul>
      </div>
    </div>
  )
}

export function GoogleButton({ label = 'Continue with Google' }: { label?: string }) {
  const { googleEnabled } = useAuth()
  if (!googleEnabled) {
    return <div className="google-note">Google Sign-In is not configured on this server. Email and password works fully. Set <code>GOOGLE_CLIENT_ID</code> and <code>GOOGLE_CLIENT_SECRET</code> to enable it.</div>
  }
  return (
    <button type="button" className="btn btn-outline btn-block" onClick={() => { window.location.href = '/api/auth/google/start' }}>
      <svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.5h6.5a5.6 5.6 0 0 1-2.4 3.7v3h3.9c2.3-2.1 3.5-5.2 3.5-8.9Z"/><path fill="#34A853" d="M12 24c3.2 0 6-.1 8-3.8l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2a7.2 7.2 0 0 1-6.8-5H1.2v3.1A12 12 0 0 0 12 24Z"/><path fill="#FBBC05" d="M5.2 13.4a7.2 7.2 0 0 1 0-4.7V5.6H1.2a12 12 0 0 0 0 10.8l4-3Z"/><path fill="#EA4335" d="M12 4.8c1.8 0 3.4.6 4.7 1.8l3.5-3.5A11.8 11.8 0 0 0 12 0 12 12 0 0 0 1.2 5.6l4 3.1A7.2 7.2 0 0 1 12 4.8Z"/></svg>
      {label}
    </button>
  )
}

export function LoginPage() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(params.get('error') ? 'Google sign-in failed or was cancelled.' : '')
  const [busy, setBusy] = useState(false)

  if (user && !busy) return <Navigate to={user.role === 'admin' ? '/admin/overview' : '/app/dashboard'} replace />
  const from = (location.state as any)?.from

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      await login(email, password)
      navigate(from || '/app/dashboard', { replace: true })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthShell title="Welcome back" subtitle="Sign in to your private workspace.">
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      <form onSubmit={submit} className="form-stack">
        <Field label="Email"><input className="input" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></Field>
        <Field label="Password"><input className="input" type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Your password" /></Field>
        <div className="form-between"><span /><Link className="link" to="/forgot-password">Forgot password?</Link></div>
        <button className="btn btn-primary btn-block" disabled={busy}>{busy ? 'Signing in…' : <>Sign in <ArrowRight size={16} /></>}</button>
      </form>
      <div className="divider"><span>or</span></div>
      <GoogleButton />
      <p className="auth-foot">New here? <Link className="link" to="/register">Create an account</Link></p>
    </AuthShell>
  )
}

export function RegisterPage() {
  const { user, register } = useAuth()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [verification, setVerification] = useState<{ debug_token?: string; email_sent?: boolean } | null>(null)
  const [verified, setVerified] = useState(false)

  if (user && !busy && verification === null) return <Navigate to="/app/dashboard" replace />

  async function submit(e: FormEvent) {
    e.preventDefault()
    setError('')
    if (password !== confirm) { setError('Passwords do not match.'); return }
    if (password.length < 10) { setError('Password must contain at least 10 characters.'); return }
    setBusy(true)
    try {
      const result = await register(email, password, name)
      setVerification(result.verification || {})
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function verifyNow() {
    if (!verification?.debug_token) return
    try {
      await api('/api/auth/verify-email', { method: 'POST', body: { token: verification.debug_token } })
      setVerified(true)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  if (verification !== null) {
    return (
      <AuthShell title="Account created" subtitle="Your private workspace is ready.">
        {verified && <Notice tone="good">Email verified. You can continue to your dashboard.</Notice>}
        {!verified && (
          <Notice tone={verification.email_sent ? 'good' : 'info'}>
            {verification.email_sent ? 'A verification link was sent to your email.' : 'Email delivery is not configured on this server, so a verification link is shown here for local development.'}
            {verification.debug_token && <div style={{ marginTop: 10 }}><button className="btn btn-outline btn-sm" onClick={verifyNow}><CheckCircle2 size={15} /> Verify email now</button></div>}
          </Notice>
        )}
        <div className="form-stack" style={{ marginTop: 14 }}>
          <button className="btn btn-primary btn-block" onClick={() => navigate('/app/dashboard')}>Continue to workspace <ArrowRight size={16} /></button>
        </div>
      </AuthShell>
    )
  }

  return (
    <AuthShell title="Create your account" subtitle="One account, your own private memory and conversations.">
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      <form onSubmit={submit} className="form-stack">
        <Field label="Name"><input className="input" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} placeholder="Your name" /></Field>
        <Field label="Email"><input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></Field>
        <Field label="Password" hint="At least 10 characters with a letter and a number."><input className="input" type="password" required autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <Field label="Confirm password"><input className="input" type="password" required autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} /></Field>
        <button className="btn btn-primary btn-block" disabled={busy}>{busy ? 'Creating account…' : <>Create account <ArrowRight size={16} /></>}</button>
      </form>
      <div className="divider"><span>or</span></div>
      <GoogleButton label="Sign up with Google" />
      <p className="auth-foot">Already have an account? <Link className="link" to="/login">Sign in</Link></p>
    </AuthShell>
  )
}

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('')
  const [result, setResult] = useState<any>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault(); setError(''); setBusy(true)
    try { setResult(await api('/api/auth/forgot-password', { method: 'POST', body: { email } })) }
    catch (err) { setError(errorMessage(err)) }
    finally { setBusy(false) }
  }
  return (
    <AuthShell title="Reset your password" subtitle="We will prepare a secure, time-limited reset link if the account exists.">
      {error && <Notice tone="bad">{error}</Notice>}
      {result ? (
        <>
          <Notice tone="good">{result.message}</Notice>
          {result.debug_token && <div className="form-stack" style={{ marginTop: 12 }}><Link className="btn btn-primary btn-block" to={`/reset-password?token=${encodeURIComponent(result.debug_token)}`}><KeyRound size={16} /> Open reset link (development)</Link></div>}
          <p className="auth-foot"><Link className="link" to="/login">Back to sign in</Link></p>
        </>
      ) : (
        <form onSubmit={submit} className="form-stack">
          <Field label="Email"><input className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
          <button className="btn btn-primary btn-block" disabled={busy}><Mail size={16} /> {busy ? 'Preparing…' : 'Send reset instructions'}</button>
        </form>
      )}
    </AuthShell>
  )
}

export function ResetPasswordPage() {
  const [params] = useSearchParams()
  const token = params.get('token') || ''
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault(); setError('')
    if (password !== confirm) { setError('Passwords do not match.'); return }
    setBusy(true)
    try {
      await api('/api/auth/reset-password', { method: 'POST', body: { token, new_password: password } })
      setDone(true)
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(false) }
  }
  return (
    <AuthShell title="Choose a new password" subtitle="Resetting your password revokes existing sessions.">
      {error && <Notice tone="bad">{error}</Notice>}
      {done ? (
        <><Notice tone="good">Password changed successfully. Sign in with your new password.</Notice><Link className="btn btn-primary btn-block" to="/login" style={{ marginTop: 14 }}>Go to sign in</Link></>
      ) : !token ? (
        <Notice tone="bad">This reset link is missing a token. Request a new link from the sign-in page.</Notice>
      ) : (
        <form onSubmit={submit} className="form-stack">
          <Field label="New password" hint="At least 10 characters with a letter and a number."><input className="input" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
          <Field label="Confirm new password"><input className="input" type="password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} /></Field>
          <button className="btn btn-primary btn-block" disabled={busy}>{busy ? 'Saving…' : 'Reset password'}</button>
        </form>
      )}
    </AuthShell>
  )
}

export function VerifyEmailPage() {
  const [params] = useSearchParams()
  const [state, setState] = useState<'working' | 'done' | 'error'>('working')
  const [message, setMessage] = useState('Verifying your email…')
  useEffect(() => {
    const token = params.get('token')
    if (!token) { setState('error'); setMessage('This verification link has no token.'); return }
    api('/api/auth/verify-email', { method: 'POST', body: { token } })
      .then(() => { setState('done'); setMessage('Your email is verified.') })
      .catch((err) => { setState('error'); setMessage(errorMessage(err)) })
  }, [params])
  return (
    <AuthShell title="Email verification" subtitle="Confirming your email address.">
      {state === 'working' ? <Spinner /> : <Notice tone={state === 'done' ? 'good' : 'bad'}>{message}</Notice>}
      <Link className="btn btn-primary btn-block" to="/app/dashboard" style={{ marginTop: 14 }}>Continue to workspace</Link>
    </AuthShell>
  )
}

export function AuthCallbackPage() {
  const { refresh } = useAuth()
  const navigate = useNavigate()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    refresh().then((user) => { if (user) navigate(user.role === 'admin' ? '/admin/overview' : '/app/dashboard', { replace: true }); else setFailed(true) })
  }, [refresh, navigate])
  return (
    <div className="page-loader">
      {failed ? <div className="card empty-state"><h2>Google sign-in did not complete</h2><p className="muted">The identity could not be verified. Return to sign in and try again.</p><Link className="btn" to="/login"><ArrowLeft size={16} /> Back to sign in</Link></div> : <><div className="spinner" /><span>Completing Google sign-in…</span></>}
    </div>
  )
}

export function PolicyPage({ kind }: { kind: 'privacy' | 'terms' }) {
  return (
    <div className="policy-page">
      <div className="card policy-card">
        <Link to="/" className="brand"><span className="brand-mark"><Sparkles size={17} /></span><span>Self-Evolving AI</span></Link>
        {kind === 'privacy' ? (
          <>
            <h1>Privacy policy</h1>
            <p className="muted">Policy version 1.0 · This page describes what the application actually implements.</p>
            <h3>What we store</h3>
            <p>Account details, a password hash (never the password), encrypted conversations and messages, encrypted private memories, feedback, tasks, learning consent history, sanitized learning contributions, session records and authentication events. Authentication audit logs are separate from shared learning data.</p>
            <h3>How we protect it</h3>
            <p>Passwords use Argon2id. Private text fields use AES-256-GCM authenticated encryption with keys that are loaded from environment variables or a secret manager, never stored beside the database. Production requires HTTPS. Sessions use signed opaque tokens stored only as SHA-256 hashes in the database, with HttpOnly and SameSite cookies and CSRF tokens.</p>
            <h3>Your control</h3>
            <p>You can review, edit and delete memories, delete conversations, manage and revoke sessions, export your data as an encrypted file, withdraw learning consent, delete individual learning contributions and request account deletion. Withdrawal blocks new records from entering datasets. Removing information that is already inside model weights may require retraining.</p>
            <h3>Shared learning</h3>
            <p>Conversations contribute only when you opt in. Before a record is stored for learning, credentials and common identifiers are redacted. Records must be reviewed by an administrator and assigned to a versioned dataset before training. Training datasets are grouped so material from one conversation does not cross training, validation and test splits.</p>
            <h3>Cloud AI and internet search</h3>
            <p>By default, chat is answered by the local engine and no external AI service receives your text. An administrator can optionally connect a Cloud AI provider (for example OpenAI, Anthropic or OpenRouter) and enable its web search. When Cloud AI is active, the text of a chat request that needs a general answer, recent conversation turns, and any retrieved private memory or approved knowledge are sent to that provider. The provider's own privacy terms then apply. Deterministic tool calls, workspace files and local model training stay on this server.</p>
            <h3>What never enters learning data</h3>
            <p>Passwords, session cookies, reset tokens, OAuth tokens and authentication secrets. Private memory and conversations of one user are never visible to another user.</p>
            <h3>Retention and deletion</h3>
            <p>Exports expire after 24 hours by default. Expired sessions and approval requests are cleaned by a background job. Account deletion requests revoke sessions; an administrator processes the irreversible purge, which removes private rows and deactivates dataset examples tied to the account.</p>
          </>
        ) : (
          <>
            <h1>Terms of use</h1>
            <p className="muted">Plain-language terms for this self-hosted AI platform.</p>
            <h3>Service</h3>
            <p>This application runs on infrastructure provided by its operator. It has no artificial token, message, hourly or subscription quotas. Operators may set infrastructure resource limits and pause services to protect reliability.</p>
            <h3>AI limits</h3>
            <p>The local neural model is small and trained from scratch. Its continuations can be inaccurate. For general chat, an administrator may enable a third-party Cloud AI provider; that provider can also make mistakes, and web sources can be wrong or out of date. Deterministic tools provide calculations, number summaries, memory retrieval and safe file operations. Verify important results before relying on them.</p>
            <h3>Acceptable use</h3>
            <p>Do not use the platform to attack systems, store illegal material, or attempt to access another user's data. Tools cannot run shell commands and file tools are restricted to each user's private workspace.</p>
            <h3>Your data</h3>
            <p>You own your content. You choose whether to contribute sanitized learning records. You can export or delete your data from the Privacy Center. See the privacy policy for details.</p>
            <h3>Availability and changes</h3>
            <p>The software is provided as-is without a warranty. The operator controls updates, backups and deployment. Model promotion always needs administrator approval, and previous versions remain available for rollback.</p>
          </>
        )}
        <div style={{ marginTop: 24 }}><Link className="btn" to="/"><ArrowLeft size={16} /> Back to home</Link></div>
      </div>
    </div>
  )
}
