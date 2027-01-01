import { useEffect, useState, type FormEvent } from 'react'
import {
  AlertTriangle, Brain, Download, FileKey2, KeyRound, Laptop, LockKeyhole, LogOut,
  RefreshCw, ShieldCheck, Trash2, UserX,
} from 'lucide-react'
import { api, downloadFile, errorMessage, fmtDate, fmtRelative } from '../api'
import { Badge, Card, EmptyState, Field, Notice, PageHeader, Spinner, StatusBadge, Toggle } from '../components/ui'

export default function PrivacyCenter() {
  const [overview, setOverview] = useState<any | null>(null)
  const [contributions, setContributions] = useState<any[]>([])
  const [activity, setActivity] = useState<any>({ authentication_events: [], activity_events: [] })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [passphrase, setPassphrase] = useState('')
  const [exporting, setExporting] = useState(false)
  const [consentBusy, setConsentBusy] = useState(false)
  const [eventTab, setEventTab] = useState<'auth' | 'app'>('auth')
  const [showAllEvents, setShowAllEvents] = useState(false)

  async function loadAll() {
    setLoading(true); setError('')
    try {
      const [ov, con, act] = await Promise.all([api('/api/privacy/overview'), api('/api/privacy/contributions'), api('/api/privacy/activity')])
      setOverview(ov); setContributions(con.records || []); setActivity(act)
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { loadAll() }, [])

  async function toggleConsent(next: boolean) {
    setConsentBusy(true); setError(''); setNotice('')
    try {
      const data = await api('/api/privacy/consent', { method: 'POST', body: { granted: next } })
      setOverview((prev: any) => ({ ...prev, consent: data.consent }))
      setNotice(next ? 'Shared learning consent granted. Future feedback can create sanitized learning records for review.' : 'Consent withdrawn. Pending and approved records are excluded from future datasets. Existing model weights are unchanged until retraining.')
      const con = await api('/api/privacy/contributions')
      setContributions(con.records || [])
    } catch (err) { setError(errorMessage(err)) } finally { setConsentBusy(false) }
  }

  async function deleteContribution(id: string) {
    if (!window.confirm('Delete this learning contribution and exclude it from future training?')) return
    setError(''); setNotice('')
    try {
      await api(`/api/privacy/contributions/${id}`, { method: 'DELETE' })
      setNotice('Contribution deleted. Dataset examples derived from it were deactivated.')
      await loadAll()
    } catch (err) { setError(errorMessage(err)) }
  }

  async function createExport(e: FormEvent) {
    e.preventDefault(); setError(''); setNotice('')
    if (passphrase && passphrase.length < 8) { setError('Export passphrase must have at least 8 characters.'); return }
    setExporting(true)
    try {
      const data = await api('/api/privacy/export', { method: 'POST', body: { passphrase: passphrase || null } })
      setNotice(`${data.note} Download it before ${fmtDate(data.export.expires_at)}.`)
      setPassphrase('')
      await loadAll()
    } catch (err) { setError(errorMessage(err)) } finally { setExporting(false) }
  }

  async function downloadExport(row: any) {
    setError('')
    try { await downloadFile(row.download_url, row.filename); setNotice('Encrypted export downloaded. Keep your passphrase separate from the file.') }
    catch (err) { setError(errorMessage(err)) }
  }

  async function deleteExport(row: any) {
    if (!window.confirm('Delete this encrypted export file?')) return
    try { await api(`/api/privacy/exports/${row.id}`, { method: 'DELETE' }); setNotice('Export deleted.'); await loadAll() }
    catch (err) { setError(errorMessage(err)) }
  }

  async function revokeSession(row: any) {
    if (!window.confirm(row.current ? 'Revoke your current session? You will be signed out.' : 'Revoke this session?')) return
    setError(''); setNotice('')
    try {
      await api(`/api/privacy/sessions/${row.id}/revoke`, { method: 'POST' })
      if (row.current) { window.location.href = '/login'; return }
      setNotice('Session revoked.')
      await loadAll()
    } catch (err) { setError(errorMessage(err)) }
  }

  async function requestDeletion() {
    const typed = window.prompt('This requests irreversible deletion of your private data. An administrator will process it. Type DELETE to continue.')
    if (typed !== 'DELETE') return
    setError('')
    try {
      await api('/api/privacy/delete-account', { method: 'POST' })
      window.location.href = '/'
    } catch (err) { setError(errorMessage(err)) }
  }

  if (loading && !overview) return <Spinner label="Loading privacy center…" />
  if (!overview) return <Notice tone="bad">{error || 'Could not load privacy data.'}</Notice>
  const consent = overview.consent
  const authEvents = activity.authentication_events || []
  const appEvents = activity.activity_events || []
  const shownAuth = showAllEvents ? authEvents : authEvents.slice(0, 12)

  return (
    <div>
      <PageHeader
        title="Privacy Center"
        subtitle="Review consent, stored conversations and contributions, encrypted exports, active sessions and authentication history."
        actions={<button className="btn btn-ghost" onClick={loadAll}><RefreshCw size={15} /> Refresh</button>}
      />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}

      <div className="privacy-grid">
        <Card className="consent-card" title="Shared learning consent">
          <div className="consent-status">
            <div className={`consent-icon ${consent.granted ? 'on' : ''}`}><Brain size={24} /></div>
            <div><b>{consent.granted ? 'Learning consent is ON' : 'Learning consent is OFF'}</b><p className="muted">{consent.granted ? 'Sanitized feedback records can enter the review queue. An administrator must approve each record before a dataset includes it.' : 'Your conversations do not contribute new learning records. Existing records are marked withdrawn and excluded from future datasets.'}</p></div>
            <Toggle checked={Boolean(consent.granted)} onChange={toggleConsent} disabled={consentBusy} label="Shared learning consent" />
          </div>
          <div className="consent-stats">
            <div><span className="stat-label">Policy version</span><b>{consent.policy_version}</b></div>
            <div><span className="stat-label">Contributions</span><b>{consent.contribution_count}</b></div>
            <div><span className="stat-label">Pending review</span><b>{consent.pending_count}</b></div>
            <div><span className="stat-label">Approved</span><b>{consent.approved_count}</b></div>
          </div>
          <div className="how-grid">
            <div><b>1 · Sanitize</b><span>Emails, passwords, tokens, API keys and long numbers are redacted before a learning record is stored.</span></div>
            <div><b>2 · Review</b><span>An administrator approves or rejects each record. Private conversations never become shared knowledge automatically.</span></div>
            <div><b>3 · Version</b><span>Approved records join a versioned dataset with grouped splits. Deleting a record deactivates its dataset examples.</span></div>
          </div>
          <p className="fine">Withdrawing consent and deleting data cannot remove information already learned by neural weights. Verified removal from weights requires retraining or validated unlearning.</p>
        </Card>

        <Card title="Encrypted data export" className="export-card">
          <p className="muted">Export your profile, conversations, memories, feedback, consent history, contributions, sessions, activity, tasks and approvals as one encrypted file.</p>
          <form onSubmit={createExport} className="form-stack">
            <Field label="Passphrase for this export" hint="At least 8 characters. Required to decrypt the file; it is never stored. Leave blank to encrypt with the server key instead."><input className="input" type="password" value={passphrase} onChange={(e) => setPassphrase(e.target.value)} placeholder="Choose a strong passphrase" autoComplete="new-password" /></Field>
            <button className="btn btn-primary" disabled={exporting}><FileKey2 size={16} /> {exporting ? 'Encrypting…' : 'Create encrypted export'}</button>
          </form>
          <p className="fine">Format: AES-256-GCM with scrypt key derivation. Decrypt with <code>scripts/decrypt_export.py</code>. Exports expire after 24 hours and expire automatically in the retention job.</p>
          <div className="export-list">
            {(overview.exports || []).length === 0 && <span className="fine">No active exports.</span>}
            {(overview.exports || []).map((row: any) => (
              <div key={row.id} className="export-row">
                <div><b>{row.filename}</b><small>{row.encryption_mode === 'passphrase' ? 'passphrase' : 'server key'} · expires {fmtDate(row.expires_at)}</small></div>
                <div className="row-actions"><button className="btn btn-outline btn-xs" onClick={() => downloadExport(row)}><Download size={13} /> Download</button><button className="btn btn-ghost btn-xs danger" onClick={() => deleteExport(row)}><Trash2 size={13} /></button></div>
              </div>
            ))}
          </div>
        </Card>
      </div>

      <Card title="Your learning contributions" actions={<Badge tone="violet">{contributions.length} records</Badge>}>
        {contributions.length === 0 ? <EmptyState title="No learning contributions">Grant consent, then use Helpful / Needs work feedback in the workspace. Records appear here for review and deletion.</EmptyState> : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Created</th><th>Category</th><th>Input</th><th>Expected output</th><th>Feedback</th><th>Review</th><th>Consent</th><th /></tr></thead>
              <tbody>
                {contributions.map((r) => (
                  <tr key={r.id}>
                    <td className="nowrap">{fmtDate(r.created_at)}</td>
                    <td><Badge tone="info">{r.category.replace(/_/g, ' ')}</Badge></td>
                    <td className="cell-wrap">{r.input}</td>
                    <td className="cell-wrap">{r.expected_output || r.correction || <span className="muted">—</span>}</td>
                    <td>{r.feedback_score === 1 ? <Badge tone="good">+1</Badge> : r.feedback_score === -1 ? <Badge tone="bad">−1</Badge> : '—'}</td>
                    <td><StatusBadge status={r.review_status} /></td>
                    <td><StatusBadge status={r.consent_status} /></td>
                    <td><button className="btn btn-ghost btn-xs danger" onClick={() => deleteContribution(r.id)}><Trash2 size={13} /> Delete</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Active sessions" actions={<Badge tone="info">{overview.sessions.filter((s: any) => s.status === 'active').length} active</Badge>}>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Session</th><th>Method</th><th>Created</th><th>Last seen</th><th>Expires</th><th>Status</th><th /></tr></thead>
            <tbody>
              {overview.sessions.map((s: any) => (
                <tr key={s.id}>
                  <td><code>{s.id.slice(0, 8)}</code> {s.current && <Badge tone="good">this device</Badge>}</td>
                  <td>{s.auth_method}</td><td className="nowrap">{fmtDate(s.created_at)}</td><td className="nowrap">{fmtRelative(s.last_seen_at)}</td><td className="nowrap">{fmtDate(s.expires_at)}</td>
                  <td><StatusBadge status={s.status} /></td>
                  <td>{s.status === 'active' ? <button className="btn btn-ghost btn-xs danger" onClick={() => revokeSession(s)}><LogOut size={13} /> Revoke</button> : <span className="muted">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="Account activity" actions={<div className="filter-tabs inline"><button className={eventTab === 'auth' ? 'active' : ''} onClick={() => setEventTab('auth')}>Authentication events</button><button className={eventTab === 'app' ? 'active' : ''} onClick={() => setEventTab('app')}>Application activity</button></div>}>
        {eventTab === 'auth' ? (
          <>
            {authEvents.length === 0 ? <EmptyState title="No authentication events" /> : (
              <div className="table-wrap"><table className="table">
                <thead><tr><th>Time</th><th>Event</th><th>Method</th><th>Device</th><th>Result</th><th>Session duration</th></tr></thead>
                <tbody>
                  {shownAuth.map((e: any) => <tr key={e.id}><td className="nowrap">{fmtDate(e.timestamp)}</td><td><Badge tone="neutral">{e.event_type.replace(/_/g, ' ')}</Badge></td><td>{e.method || '—'}</td><td>{e.device_category || '—'}</td><td>{e.success ? <Badge tone="good">success</Badge> : <Badge tone="bad">failed</Badge>}</td><td>{e.duration_seconds != null ? `${Math.round(e.duration_seconds / 60)} min` : '—'}</td></tr>)}
                </tbody>
              </table></div>
            )}
            {authEvents.length > 12 && <button className="btn btn-ghost btn-sm" onClick={() => setShowAllEvents((v) => !v)}>{showAllEvents ? 'Show recent only' : `Show all ${authEvents.length} events`}</button>}
          </>
        ) : appEvents.length === 0 ? <EmptyState title="No application activity" /> : (
          <div className="table-wrap"><table className="table">
            <thead><tr><th>Time</th><th>Activity</th><th>Details</th></tr></thead>
            <tbody>{appEvents.slice(0, 60).map((e: any) => <tr key={e.id}><td className="nowrap">{fmtDate(e.timestamp)}</td><td><Badge tone="neutral">{e.event_type.replace(/_/g, ' ')}</Badge></td><td><code className="small-code">{JSON.stringify(e.details || {})}</code></td></tr>)}</tbody>
          </table></div>
        )}
      </Card>

      <Card title="Storage and encryption" className="storage-card">
        <div className="storage-grid">
          <div><LockKeyhole size={19} /><b>Encrypted at rest</b><span>{overview.encryption.at_rest}</span></div>
          <div><ShieldCheck size={19} /><b>Passwords</b><span>{overview.encryption.password_hashing}; plaintext passwords are never stored.</span></div>
          <div><KeyRound size={19} /><b>In transit</b><span>{overview.encryption.in_transit}</span></div>
          <div><Laptop size={19} /><b>Isolation</b><span>Backend queries filter every conversation, memory, export, session and task by your user ID.</span></div>
        </div>
      </Card>

      <Card title="Danger zone" className="danger-zone">
        <div className="danger-row">
          <div><b><UserX size={16} /> Request account deletion</b><p className="muted">This revokes all sessions immediately. An administrator then processes the irreversible purge of your private rows. Your request is logged. You can ask the operator to cancel a pending request before it is purged.</p></div>
          <button className="btn btn-danger" onClick={requestDeletion}><AlertTriangle size={16} /> Request deletion</button>
        </div>
        {overview.deletion_requested_at && <Notice tone="bad">Deletion was requested at {fmtDate(overview.deletion_requested_at)}.</Notice>}
      </Card>
    </div>
  )
}
