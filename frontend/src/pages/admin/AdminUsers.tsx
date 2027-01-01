import { useEffect, useState, type FormEvent } from 'react'
import { Ban, CheckCircle2, RefreshCw, Search, ShieldAlert, Trash2, UserCog, Users } from 'lucide-react'
import { api, errorMessage, fmtDate, fmtRelative } from '../../api'
import { useAuth } from '../../auth'
import { Badge, Card, EmptyState, Notice, PageHeader, Spinner, StatusBadge } from '../../components/ui'

export default function AdminUsers() {
  const { user: me } = useAuth()
  const [users, setUsers] = useState<any[]>([])
  const [detail, setDetail] = useState<any | null>(null)
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  async function load(query = q, st = status) {
    setLoading(true); setError('')
    try {
      const params = new URLSearchParams()
      if (query.trim()) params.set('q', query.trim())
      if (st) params.set('status', st)
      setUsers((await api(`/api/admin/users${params.toString() ? `?${params}` : ''}`)).users || [])
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load('', '') }, [])

  async function openUser(id: string) {
    setError('')
    try { setDetail(await api(`/api/admin/users/${id}`)) } catch (err) { setError(errorMessage(err)) }
  }

  async function changeRole(id: string, role: string) {
    setError(''); setNotice('')
    try { await api(`/api/admin/users/${id}/role`, { method: 'PATCH', body: { role } }); setNotice('Role updated. The change is in the audit log.'); await load(); if (detail?.user?.id === id) await openUser(id) }
    catch (err) { setError(errorMessage(err)) }
  }

  async function changeStatus(u: any, action: 'suspend' | 'restore') {
    if (action === 'suspend' && !window.confirm(`Suspend ${u.email}? All active sessions will be revoked.`)) return
    const reason = window.prompt(`${action === 'suspend' ? 'Reason for suspension' : 'Reason for restoring'} (stored in audit log)`, action === 'suspend' ? 'Administrative suspension' : 'Suspension lifted')
    if (reason === null) return
    setBusy(true); setError(''); setNotice('')
    try {
      const data = await api(`/api/admin/users/${u.id}/status`, { method: 'POST', body: { action, reason } })
      setNotice(`${u.email} is now ${data.user.status}.`)
      await load(); if (detail?.user?.id === u.id) await openUser(u.id)
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(false) }
  }

  async function purge(u: any) {
    const typed = window.prompt(`Permanently purge ${u.email}? Private rows will be deleted and cannot be recovered. Type PURGE to confirm.`)
    if (typed !== 'PURGE') return
    setBusy(true); setError(''); setNotice('')
    try {
      const data = await api(`/api/admin/users/${u.id}/purge`, { method: 'POST' })
      setNotice(`Account purged. Removed: ${Object.entries(data.counts || {}).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(', ')}.`)
      setDetail(null); await load()
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(false) }
  }

  function onSubmit(e: FormEvent) { e.preventDefault(); load() }

  return (
    <div>
      <PageHeader title="User management" subtitle="Search accounts, inspect status and sessions, manage roles, suspend or restore, and process deletion requests. Private content is not exposed; learning-content access is audited separately." actions={<button className="btn btn-ghost" onClick={() => load()}><RefreshCw size={15} /> Refresh</button>} />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      <Card>
        <form className="filter-row" onSubmit={onSubmit}>
          <div className="search-box grow"><Search size={15} /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by email or name…" /></div>
          <select className="input select-sm" value={status} onChange={(e) => { setStatus(e.target.value); load(q, e.target.value) }}>
            <option value="">All statuses</option><option value="active">Active</option><option value="suspended">Suspended</option><option value="pending_deletion">Pending deletion</option>
          </select>
          <button className="btn btn-primary btn-sm" type="submit">Search</button>
        </form>
      </Card>
      <div className="users-layout">
        <Card className="users-table-card">
          {loading && users.length === 0 ? <Spinner label="Loading users…" /> : users.length === 0 ? <EmptyState title="No users match">Try a different search.</EmptyState> : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>User</th><th>Role</th><th>Status</th><th>Consent</th><th>Conversations</th><th>Last activity</th><th /></tr></thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id} className={detail?.user?.id === u.id ? 'selected-row' : ''}>
                      <td><b>{u.name || '—'}</b><small className="cell-sub">{u.email}</small>{u.email_verified ? <Badge tone="good">verified</Badge> : <Badge tone="warn">unverified</Badge>}</td>
                      <td><Badge tone={u.role === 'admin' ? 'violet' : u.role === 'operator' ? 'info' : 'neutral'}>{u.role}</Badge></td>
                      <td><StatusBadge status={u.status} /></td>
                      <td>{u.consent?.granted ? <Badge tone="good">granted</Badge> : <Badge tone="neutral">off</Badge>}</td>
                      <td>{u.conversation_count}</td>
                      <td className="nowrap">{fmtRelative(u.last_activity_at)}</td>
                      <td><button className="btn btn-outline btn-xs" onClick={() => openUser(u.id)}><UserCog size={13} /> Inspect</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        {detail && (
          <Card className="user-detail-card">
            <div className="user-detail-head"><div><span className="fine">Account {detail.user.id.slice(0, 8)}</span><h3>{detail.user.name}</h3><small>{detail.user.email}</small></div><button className="btn btn-ghost btn-xs" onClick={() => setDetail(null)}>Close</button></div>
            <div className="detail-actions">
              <label className="field-inline"><span>Role</span><select className="input select-sm" value={detail.user.role} disabled={detail.user.id === me?.id || busy} onChange={(e) => changeRole(detail.user.id, e.target.value)}><option value="user">user</option><option value="operator">operator</option><option value="admin">admin</option></select></label>
              {detail.user.status === 'suspended' ? <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => changeStatus(detail.user, 'restore')}><CheckCircle2 size={14} /> Restore</button> : detail.user.status === 'active' && detail.user.id !== me?.id && <button className="btn btn-danger btn-sm" disabled={busy} onClick={() => changeStatus(detail.user, 'suspend')}><Ban size={14} /> Suspend</button>}
              {detail.user.status === 'pending_deletion' && <button className="btn btn-danger btn-sm" disabled={busy} onClick={() => purge(detail.user)}><Trash2 size={14} /> Process deletion (purge)</button>}
            </div>
            {detail.user.status === 'pending_deletion' && <Notice tone="bad"><ShieldAlert size={14} /> This user requested deletion at {fmtDate(detail.user.deletion_requested_at)}. Purge removes private rows and cannot be undone.</Notice>}
            <dl className="kv compact">
              <div><dt>Created</dt><dd>{fmtDate(detail.user.created_at)}</dd></div>
              <div><dt>Last login</dt><dd>{fmtDate(detail.user.last_login_at)}</dd></div>
              <div><dt>Email verified</dt><dd>{detail.user.email_verified ? 'yes' : 'no'}</dd></div>
              <div><dt>Autonomy level</dt><dd>{detail.user.preferences?.autonomy_level ?? '—'}</dd></div>
              <div><dt>Memory enabled</dt><dd>{detail.user.preferences?.memory_enabled === false ? 'no' : 'yes'}</dd></div>
              <div><dt>Learning consent</dt><dd>{detail.user.consent?.granted ? 'granted' : 'not granted'} · {detail.user.consent?.contribution_count || 0} contributions</dd></div>
              <div><dt>Active sessions</dt><dd>{detail.user.active_sessions}</dd></div>
            </dl>
            <div className="detail-block">
              <h4>Recent authentication events</h4>
              <div className="timeline">
                {detail.authentication_events.map((e: any) => <div key={e.id} className="timeline-row"><span className={`timeline-dot ${e.success ? 'ok' : 'bad'}`} /><div><b>{e.event_type.replace(/_/g, ' ')}</b><small>{e.method || 'session'}{e.duration_seconds != null ? ` · ${Math.round(e.duration_seconds / 60)} min` : ''} · {e.success ? 'success' : 'failed'}</small></div><time>{fmtRelative(e.timestamp)}</time></div>)}
                {detail.authentication_events.length === 0 && <span className="fine">No events.</span>}
              </div>
            </div>
            <div className="detail-block">
              <h4>Sessions</h4>
              <div className="session-mini-list">
                {detail.sessions.slice(0, 8).map((s: any) => <div key={s.id} className="session-mini"><code>{s.id.slice(0, 8)}</code><span>{s.auth_method}</span><small>expires {fmtDate(s.expires_at)}</small><Badge tone={s.revoked_at ? 'neutral' : 'good'}>{s.revoked_at ? 'revoked' : 'active'}</Badge></div>)}
                {detail.sessions.length === 0 && <span className="fine">No sessions recorded.</span>}
              </div>
            </div>
            <Notice tone="info">{detail.notice}</Notice>
          </Card>
        )}
      </div>
      {!detail && users.some((u) => u.status === 'pending_deletion') && <Notice tone="warn"><Users size={15} /> There are pending deletion requests. Select a user marked “pending deletion” and choose “Process deletion (purge)”.</Notice>}
    </div>
  )
}
