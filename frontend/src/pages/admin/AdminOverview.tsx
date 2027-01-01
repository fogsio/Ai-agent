import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity, BrainCircuit, CheckCircle2, Cpu, Database, HardDrive, MessageSquareText,
  RefreshCw, Server, ShieldCheck, Timer, Users,
} from 'lucide-react'
import { api, errorMessage, fmtNumber, fmtRelative, pct } from '../../api'
import { Badge, Card, Notice, PageHeader, Spinner, StatusBadge } from '../../components/ui'

function MiniBars({ title, data, color = 'blue' }: { title: string; data: Record<string, number>; color?: string }) {
  const entries = Object.entries(data || {})
  const max = Math.max(1, ...entries.map(([, v]) => v))
  return (
    <div className="mini-chart">
      <div className="mini-chart-head"><span>{title}</span><small>{entries.reduce((sum, [, v]) => sum + v, 0)} total</small></div>
      {entries.length === 0 ? <div className="fine">No events recorded yet.</div> : (
        <div className="bars">
          {entries.slice(-14).map(([day, value]) => (
            <div className="bar-col" key={day} title={`${day}: ${value}`}><i className={`bar-fill ${color}`} style={{ height: `${Math.max(6, Math.round((value / max) * 100))}%` }} /><span>{day.slice(5)}</span></div>
          ))}
        </div>
      )}
    </div>
  )
}

function ResourceBar({ label, value, detail, icon: Icon }: { label: string; value: number | null | undefined; detail?: string; icon: any }) {
  return (
    <div className="resource-row">
      <div className="resource-label"><span><Icon size={15} /> {label}</span><b>{value == null ? 'n/a' : `${value.toFixed(1)}%`}</b></div>
      <div className="bar"><i style={{ width: `${Math.min(100, Math.max(0, value || 0))}%` }} /></div>
      {detail && <small>{detail}</small>}
    </div>
  )
}

export default function AdminOverview() {
  const [data, setData] = useState<any | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  async function load() {
    setLoading(true); setError('')
    try { setData(await api('/api/admin/overview')) } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])
  useEffect(() => { const t = window.setInterval(load, 15000); return () => window.clearInterval(t) }, [])
  if (loading && !data) return <Spinner label="Loading live system metrics…" />
  if (!data) return <Notice tone="bad">{error || 'Could not load overview.'}</Notice>
  const c = data.counts, a = data.analytics, r = data.system.resources, tr = data.training
  return (
    <div>
      <PageHeader title="System overview" subtitle="Live metrics from the backend database and this server process. No synthetic numbers." actions={
        <><span className="live-pill"><span className="pulse-dot" /> {data.system.health} · uptime {Math.round(data.system.uptime_seconds / 60)} min</span><button className="btn btn-ghost" onClick={load}><RefreshCw size={15} /> Refresh</button></>
      } />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      <div className="stat-grid admin-stats">
        <div className="stat-card card"><span className="stat-icon blue"><Users size={19} /></span><span className="stat-label">Registered users</span><b>{c.registered_users}</b><small>{c.active_sessions} active sessions · {c.pending_deletions} deletion requests</small></div>
        <div className="stat-card card"><span className="stat-icon green"><Activity size={19} /></span><span className="stat-label">Active users</span><b>{a.dau} <small>DAU</small></b><small>{a.wau} weekly · {a.mau} monthly</small></div>
        <div className="stat-card card"><span className="stat-icon violet"><MessageSquareText size={19} /></span><span className="stat-label">Conversations / messages</span><b>{c.conversations} <small>/ {c.messages}</small></b><small>{a.conversation_frequency_7d} active in 7 days · feedback rate {pct(a.feedback_submission_rate)}</small></div>
        <div className="stat-card card"><span className="stat-icon amber"><BrainCircuit size={19} /></span><span className="stat-label">Learning records</span><b>{c.learning_records}</b><small>{c.learning_pending} pending · {c.learning_approved} approved · {c.datasets} datasets</small></div>
      </div>

      <div className="admin-grid">
        <Card title="Server health & resources">
          <div className="resource-grid">
            <ResourceBar label="CPU usage" value={r.cpu_percent} detail={`${r.cpu_count || '?'} logical cores · load ${(r.load_average || []).map((x: number) => x.toFixed(2)).join(', ') || 'n/a'}`} icon={Cpu} />
            <ResourceBar label="RAM usage" value={r.ram_percent} detail={r.ram_total_mb ? `${fmtNumber(r.ram_used_mb)} MB of ${fmtNumber(r.ram_total_mb)} MB · API process ${fmtNumber(r.process_ram_mb)} MB` : undefined} icon={Database} />
            <ResourceBar label="Storage usage" value={r.disk_percent} detail={r.disk_total_gb ? `${r.disk_used_gb} GB of ${r.disk_total_gb} GB` : undefined} icon={HardDrive} />
          </div>
          <div className="system-facts">
            <div><span>GPU acceleration</span><b>{r.gpu_available ? (r.gpu_name || 'available') : 'not available (CPU mode)'}</b></div>
            <div><span>Database</span><b>{data.system.database}</b></div>
            <div><span>App version</span><b>v{data.system.app_version} · {data.system.environment}</b></div>
            <div><span>Runtime</span><b>Python {data.system.python}</b></div>
          </div>
          <div className="unlimited-strip"><ShieldCheck size={17} /><div><b>No artificial usage quotas.</b> Token quota, message quota and hourly quota are all absent. Administrators control infrastructure limits only. <Link className="link" to="/admin/system">Manage system controls →</Link></div></div>
        </Card>

        <Card title="Active production model" actions={<Link className="link" to="/admin/models">Model Lab</Link>}>
          {data.active_model ? (
            <>
              <div className="model-badge"><span className="model-orb"><BrainCircuit size={20} /></span><div><b>{data.active_model.version}</b><small>{data.active_model.architecture} · {fmtNumber(data.active_model.param_count)} parameters</small></div><Badge tone="good">active</Badge></div>
              <dl className="kv">
                <div><dt>Dataset version</dt><dd>{data.active_model.dataset_version || '—'}</dd></div>
                <div><dt>Parent version</dt><dd>{data.active_model.parent_version || 'random initialization'}</dd></div>
                <div><dt>Test loss</dt><dd>{data.active_model.evaluation_results?.test?.loss ?? '—'}</dd></div>
                <div><dt>Test perplexity</dt><dd>{data.active_model.evaluation_results?.test?.perplexity ?? '—'}</dd></div>
                <div><dt>Test token accuracy</dt><dd>{data.active_model.evaluation_results?.test?.token_accuracy != null ? pct(data.active_model.evaluation_results.test.token_accuracy) : '—'}</dd></div>
                <div><dt>Trained</dt><dd>{fmtRelative(data.active_model.training_date)}</dd></div>
              </dl>
              <p className="fine">A candidate never replaces this model automatically. Promotion needs an explicit approval, and rollback keeps the previous approved weights.</p>
            </>
          ) : <Notice tone="warn">No active model. Train and approve a baseline in the Model Lab or run <code>scripts/bootstrap.py</code>.</Notice>}
        </Card>

        <Card title="Training & workers">
          <div className="training-summary">
            <div><span className="stat-label">Training</span><Badge tone={tr.paused ? 'warn' : 'good'}>{tr.paused ? 'paused' : 'enabled'}</Badge></div>
            <div><span className="stat-label">Queued jobs</span><b>{tr.jobs_queued}</b></div>
            <div><span className="stat-label">Running jobs</span><b>{tr.jobs_running}</b></div>
            <div><span className="stat-label">Candidates</span><b>{c.candidate_models}</b></div>
            <div><span className="stat-label">Pending approvals</span><b>{c.pending_approvals}</b></div>
          </div>
          <div className="job-list">
            {tr.recent_jobs.length === 0 && <span className="fine">No jobs yet. Queue one from the Learning or Model Lab pages.</span>}
            {tr.recent_jobs.slice(0, 6).map((j: any) => (
              <div key={j.id} className="job-row"><StatusBadge status={j.status} /><b>{j.type.replace(/_/g, ' ')}</b><span className="progress-text">{Math.round((j.progress || 0) * 100)}%</span><small>{fmtRelative(j.created_at)}</small></div>
            ))}
          </div>
          <Link to="/admin/models" className="btn btn-outline btn-sm btn-block">Open Model Laboratory</Link>
        </Card>

        <Card title="Activity trends">
          <MiniBars title="New registrations by day" data={a.registrations_by_day} color="violet" />
          <MiniBars title="Logins by day" data={a.logins_by_day} color="blue" />
          <div className="analytics-strip">
            <div><span>Returning users</span><b>{a.returning_users}</b></div>
            <div><span>Avg session</span><b>{a.average_session_duration_seconds ? `${Math.round(a.average_session_duration_seconds / 60)} min` : '—'}</b></div>
            <div><span>Failed logins 24h</span><b>{a.failed_logins_24h}</b></div>
            <div><span>Avg conv / user</span><b>{a.average_conversations_per_user}</b></div>
          </div>
        </Card>

        <Card title="Recent training runs" className="span-2">
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Started</th><th>Status</th><th>Version</th><th>Config</th><th>Final validation loss</th><th>Test loss</th><th>Duration</th></tr></thead>
              <tbody>
                {tr.recent_runs.length === 0 && <tr><td colSpan={7} className="muted">No training runs recorded yet.</td></tr>}
                {tr.recent_runs.map((run: any) => (
                  <tr key={run.id}>
                    <td className="nowrap">{fmtRelative(run.started_at || run.created_at)}</td>
                    <td><StatusBadge status={run.status} /></td>
                    <td><code>{run.config?.version || '—'}</code></td>
                    <td><code className="small-code">{run.config?.steps} steps · {run.config?.n_layer}L/{run.config?.n_embd}d · seed {run.config?.seed}</code></td>
                    <td>{run.metrics?.final?.validation?.loss ?? '—'}</td>
                    <td>{run.metrics?.final?.test?.loss ?? '—'}</td>
                    <td>{run.metrics?.final?.training_duration_seconds != null ? `${run.metrics.final.training_duration_seconds}s` : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card title="Reliability signals">
          <div className="signal-list">
            <div><Timer size={16} /><span>Feedback submission rate</span><b>{pct(a.feedback_submission_rate)}</b></div>
            <div><CheckCircle2 size={16} /><span>Approved learning examples</span><b>{a.feedback_total} feedback total</b></div>
            <div><Server size={16} /><span>Common job errors</span><b>{Object.keys(a.common_errors || {}).length ? Object.entries(a.common_errors).map(([k, v]) => `${k} ×${v}`).join(', ') : 'none'}</b></div>
          </div>
          <p className="fine">Feature usage events: {(Object.entries(a.feature_usage || {}).slice(0, 6).map(([k, v]) => `${k.replace(/_/g, ' ')} ${v}`).join(' · ')) || 'No feature events yet.'}</p>
        </Card>
      </div>
    </div>
  )
}
