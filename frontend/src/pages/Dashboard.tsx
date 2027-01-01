import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  Activity, ArrowRight, Brain, CheckCircle2, Clock3, Cpu, ListChecks, MessageSquareText,
  RefreshCw, ShieldCheck, Sparkles,
} from 'lucide-react'
import { api, errorMessage, fmtRelative, pct } from '../api'
import { useAuth } from '../auth'
import { Badge, Card, EmptyState, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui'

export default function Dashboard() {
  const { user } = useAuth()
  const navigate = useNavigate()
  const [data, setData] = useState<any>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  async function load() {
    setLoading(true); setError('')
    try { setData(await api('/api/users/dashboard')) }
    catch (err) { setError(errorMessage(err)) }
    finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  if (loading && !data) return <Spinner label="Loading your dashboard…" />
  if (error && !data) return <Notice tone="bad">{error}</Notice>
  if (!data) return null
  const s = data.stats || {}
  const active = data.active_model

  return (
    <div>
      <PageHeader
        title={`Welcome back, ${user?.name || 'there'}`}
        subtitle="Your private workspace at a glance. Conversations, memory, tasks and learning are yours alone."
        actions={<>
          <button className="btn btn-ghost" onClick={load}><RefreshCw size={15} /> Refresh</button>
          <button className="btn btn-primary" onClick={() => navigate('/app/workspace')}><MessageSquareText size={16} /> New goal</button>
        </>}
      />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      <div className="stat-grid">
        <button className="stat-card card clickable" onClick={() => navigate('/app/workspace')}>
          <span className="stat-icon blue"><MessageSquareText size={19} /></span>
          <span className="stat-label">Conversations</span><b>{s.conversations ?? 0}</b><small>Open AI Workspace <ArrowRight size={12} /></small>
        </button>
        <button className="stat-card card clickable" onClick={() => navigate('/app/memory')}>
          <span className="stat-icon violet"><Brain size={19} /></span>
          <span className="stat-label">Private memories</span><b>{s.memories ?? 0}</b><small>BM25 retrieval <ArrowRight size={12} /></small>
        </button>
        <button className="stat-card card clickable" onClick={() => navigate('/app/tasks')}>
          <span className="stat-icon amber"><ListChecks size={19} /></span>
          <span className="stat-label">Tasks</span><b>{s.tasks ?? 0}</b><small>{s.tasks_by_status?.completed || 0} completed <ArrowRight size={12} /></small>
        </button>
        <button className="stat-card card clickable" onClick={() => navigate('/app/approvals')}>
          <span className="stat-icon green"><ShieldCheck size={19} /></span>
          <span className="stat-label">Pending approvals</span><b>{s.pending_approvals ?? 0}</b><small>Review actions <ArrowRight size={12} /></small>
        </button>
      </div>

      <div className="dash-grid">
        <div className="dash-main">
          <Card title="Recent conversations" actions={<Link to="/app/workspace" className="link">View all</Link>}>
            {data.recent_conversations?.length ? (
              <div className="list-rows">
                {data.recent_conversations.map((c: any) => (
                  <button key={c.id} className="list-row" onClick={() => navigate(`/app/workspace?c=${c.id}`)}>
                    <span className="row-icon"><MessageSquareText size={17} /></span>
                    <span className="row-main"><b>{c.title}</b><small>{fmtRelative(c.updated_at)}{c.outcome ? ` · ${c.outcome.replace(/_/g, ' ')}` : ''}</small></span>
                    {c.feedback === 1 && <Badge tone="good">helpful</Badge>}
                    {c.feedback === -1 && <Badge tone="warn">needs work</Badge>}
                    <ArrowRight size={15} className="muted" />
                  </button>
                ))}
              </div>
            ) : (
              <EmptyState title="No conversations yet">Ask a question or submit a goal. Try “calculate 12 + 7 * 3” or “remember that my project is Atlas”.</EmptyState>
            )}
          </Card>

          <Card title="Recent results" actions={<Link to="/app/tasks" className="link">Task manager</Link>}>
            {data.recent_results?.length ? (
              <div className="result-list">
                {data.recent_results.map((r: any) => (
                  <div key={r.id} className="result-item">
                    <div className="result-head"><CheckCircle2 size={16} className="good-text" /><b>{r.goal}</b><span className="muted small">{fmtRelative(r.updated_at)}</span></div>
                    {r.result && <p className="result-text">{r.result.replace(/[_*`#>]/g, '').slice(0, 260)}</p>}
                  </div>
                ))}
              </div>
            ) : <EmptyState title="No completed tasks yet">Completed tool runs and goals appear here.</EmptyState>}
          </Card>

          <Card title="Memory preview" actions={<Link to="/app/memory" className="link">Memory center</Link>}>
            {data.memory_preview?.length ? (
              <div className="chip-list">
                {data.memory_preview.map((m: any) => <div key={m.id} className="memory-chip"><Badge tone="violet">{m.memory_type}</Badge><span>{m.content}</span></div>)}
              </div>
            ) : <EmptyState title="Memory is empty">Say “remember that …” in the workspace or add a record in the Memory Center.</EmptyState>}
          </Card>
        </div>

        <div className="dash-side">
          <Card title="Active neural model">
            {active ? (
              <>
                <div className="model-badge"><span className="model-orb"><Sparkles size={18} /></span><div><b>{active.version}</b><small>{active.param_count?.toLocaleString()} parameters</small></div></div>
                <dl className="kv">
                  <div><dt>Architecture</dt><dd>tiny_transformer</dd></div>
                  <div><dt>Dataset</dt><dd>{active.dataset_version || '—'}</dd></div>
                  <div><dt>Status</dt><dd><Badge tone="good">active · approved</Badge></dd></div>
                </dl>
                <p className="fine">The local neural model is a small from-scratch transformer. It gives pattern completions, not general chatbot answers. An administrator can also enable a Cloud AI provider for general chat and web search; see AI Workspace for the active engine.</p>
              </>
            ) : <Notice tone="warn">No approved model is active. An administrator can train and approve the baseline model.</Notice>}
          </Card>

          <Card title="Your learning preferences">
            <div className="learning-pref">
              <div><span className="stat-label">Shared learning consent</span><Badge tone={data.learning?.granted ? 'good' : 'neutral'}>{data.learning?.granted ? 'granted' : 'not granted'}</Badge></div>
              <div><span className="stat-label">Contributions</span><b>{data.learning?.contribution_count ?? 0}</b></div>
              <div><span className="stat-label">Pending review</span><b>{data.learning?.pending_count ?? 0}</b></div>
              <div><span className="stat-label">Approved</span><b>{data.learning?.approved_count ?? 0}</b></div>
            </div>
            {data.experience?.chat_style?.length ? (
              <div className="style-bars">
                {data.experience.chat_style.map((st: any) => (
                  <div key={st.strategy}><div className="style-label"><span>{st.strategy}</span><span>{pct(st.mean_success)}</span></div><div className="bar"><i style={{ width: `${Math.round((st.mean_success || 0) * 100)}%` }} /></div></div>
                ))}
              </div>
            ) : <p className="fine">Answer style adapts after you give feedback.</p>}
            <Link to="/app/privacy" className="btn btn-outline btn-sm btn-block"><ShieldCheck size={15} /> Manage in Privacy Center</Link>
          </Card>

          <Card title="Recent account activity">
            {data.recent_activity?.length ? (
              <div className="activity-list">
                {data.recent_activity.map((e: any) => (
                  <div key={e.id} className="activity-row">
                    <span className={`activity-dot ${e.success ? 'ok' : 'bad'}`} />
                    <div><b>{e.event_type.replace(/_/g, ' ')}</b><small>{e.method || 'session'}{e.duration_seconds != null ? ` · ${Math.round(e.duration_seconds / 60)} min` : ''}</small></div>
                    <span className="muted small">{fmtRelative(e.timestamp)}</span>
                  </div>
                ))}
              </div>
            ) : <EmptyState title="No activity yet" />}
            <Link to="/app/privacy" className="link small">Review full activity and sessions</Link>
          </Card>
        </div>
      </div>
      <div className="fine footer-note"><Cpu size={13} /> Usage counters are informational only. There are no token, message, hourly or subscription quotas.</div>
    </div>
  )
}
