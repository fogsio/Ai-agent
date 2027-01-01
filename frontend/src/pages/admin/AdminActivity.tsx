import { useEffect, useState, type FormEvent } from 'react'
import { Filter, RefreshCw } from 'lucide-react'
import { api, errorMessage, fmtDate, pct } from '../../api'
import { Badge, Card, EmptyState, Field, Notice, PageHeader, Spinner } from '../../components/ui'

const EVENT_TYPES = ['', 'account_created', 'login_success', 'login_failed', 'logout', 'session_created', 'session_expired', 'session_revoked', 'password_changed', 'password_reset', 'account_verified', 'account_deleted', 'google_login', 'password_login']

export default function AdminActivity() {
  const [events, setEvents] = useState<any[]>([])
  const [analytics, setAnalytics] = useState<any | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [filters, setFilters] = useState({ date_from: '', date_to: '', event_type: '', method: '', success: '', limit: '200' })

  async function load(f = filters) {
    setLoading(true); setError('')
    try {
      const params = new URLSearchParams()
      Object.entries(f).forEach(([k, v]) => { if (v) params.set(k, v) })
      const data = await api(`/api/admin/activity?${params}`)
      setEvents(data.events || []); setAnalytics(data.analytics)
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  function submit(e: FormEvent) { e.preventDefault(); load() }
  function reset() { const blank = { date_from: '', date_to: '', event_type: '', method: '', success: '', limit: '200' }; setFilters(blank); load(blank) }

  return (
    <div>
      <PageHeader title="Activity monitoring" subtitle="Every login, logout, session creation, expiry, revocation and failed authentication is persisted. Filters run on the backend." actions={<button className="btn btn-ghost" onClick={() => load()}><RefreshCw size={15} /> Refresh</button>} />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {analytics && (
        <div className="stat-grid admin-stats">
          <div className="stat-card card"><span className="stat-label">Total registered</span><b>{analytics.total_registered_users}</b><small>{analytics.new_registrations_7d} new in 7 days</small></div>
          <div className="stat-card card"><span className="stat-label">Active users</span><b>{analytics.dau} <small>DAU</small></b><small>{analytics.wau} WAU · {analytics.mau} MAU</small></div>
          <div className="stat-card card"><span className="stat-label">Avg session duration</span><b>{analytics.average_session_duration_seconds ? `${Math.round(analytics.average_session_duration_seconds / 60)} min` : '—'}</b><small>{analytics.returning_users} returning users</small></div>
          <div className="stat-card card"><span className="stat-label">Failed logins</span><b>{analytics.failed_logins}</b><small>{analytics.failed_logins_24h} in last 24h</small></div>
        </div>
      )}
      <Card title="Filters">
        <form className="activity-filters" onSubmit={submit}>
          <Field label="From date"><input className="input" type="date" value={filters.date_from} onChange={(e) => setFilters({ ...filters, date_from: e.target.value })} /></Field>
          <Field label="To date"><input className="input" type="date" value={filters.date_to} onChange={(e) => setFilters({ ...filters, date_to: e.target.value })} /></Field>
          <Field label="Event type"><select className="input" value={filters.event_type} onChange={(e) => setFilters({ ...filters, event_type: e.target.value })}>{EVENT_TYPES.map((t) => <option key={t} value={t}>{t ? t.replace(/_/g, ' ') : 'All events'}</option>)}</select></Field>
          <Field label="Method"><select className="input" value={filters.method} onChange={(e) => setFilters({ ...filters, method: e.target.value })}><option value="">All methods</option><option value="password">password</option><option value="google">google</option><option value="email_token">email_token</option><option value="account_management">account_management</option></select></Field>
          <Field label="Outcome"><select className="input" value={filters.success} onChange={(e) => setFilters({ ...filters, success: e.target.value })}><option value="">All outcomes</option><option value="true">Success</option><option value="false">Failure</option></select></Field>
          <Field label="Limit"><input className="input" type="number" min={1} max={1000} value={filters.limit} onChange={(e) => setFilters({ ...filters, limit: e.target.value })} /></Field>
          <div className="filter-buttons"><button className="btn btn-primary" type="submit"><Filter size={15} /> Apply filters</button><button className="btn btn-ghost" type="button" onClick={reset}>Reset</button></div>
        </form>
      </Card>
      <Card title={`Authentication events (${events.length})`}>
        {loading ? <Spinner label="Loading events…" /> : events.length === 0 ? <EmptyState title="No events match these filters">Adjust the date range or event type.</EmptyState> : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Timestamp</th><th>Event</th><th>User</th><th>Method</th><th>Outcome</th><th>Duration</th><th>Device</th><th>Session ref</th><th>Details</th></tr></thead>
              <tbody>
                {events.map((e) => (
                  <tr key={e.id}>
                    <td className="nowrap">{fmtDate(e.timestamp)}</td>
                    <td><Badge tone="neutral">{e.event_type.replace(/_/g, ' ')}</Badge></td>
                    <td>{e.user_email || (e.user_id ? <code>{e.user_id.slice(0, 8)}</code> : <span className="muted">anonymous</span>)}</td>
                    <td>{e.method || '—'}</td>
                    <td>{e.success ? <Badge tone="good">success</Badge> : <Badge tone="bad">failed</Badge>}</td>
                    <td>{e.duration_seconds != null ? `${Math.round(e.duration_seconds / 60)} min` : '—'}</td>
                    <td>{e.device_category || '—'}</td>
                    <td><code>{e.session_ref ? e.session_ref.slice(0, 8) : '—'}</code></td>
                    <td><code className="small-code">{Object.keys(e.details || {}).length ? JSON.stringify(e.details) : '—'}</code></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {analytics && (
        <Card title="Additional analytics">
          <div className="analytics-strip wide">
            <div><span>Conversations</span><b>{analytics.total_conversations}</b></div>
            <div><span>Messages</span><b>{analytics.total_messages}</b></div>
            <div><span>Avg conversations / user</span><b>{analytics.average_conversations_per_user}</b></div>
            <div><span>Conversation frequency (7d)</span><b>{analytics.conversation_frequency_7d}</b></div>
            <div><span>Feedback submission rate</span><b>{pct(analytics.feedback_submission_rate)}</b></div>
            <div><span>Login frequency / user</span><b>{analytics.login_frequency_per_user}</b></div>
            <div><span>Common errors</span><b>{Object.keys(analytics.common_errors || {}).length || 'none'}</b></div>
            <div><span>Job counts</span><b>{Object.entries(analytics.job_counts || {}).map(([k, v]) => `${k} ${v}`).join(' · ') || 'none'}</b></div>
          </div>
          <p className="fine">Feature usage: {Object.entries(analytics.feature_usage || {}).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ') || 'No feature usage events recorded yet.'}</p>
        </Card>
      )}
    </div>
  )
}
