import { useEffect, useState, type FormEvent } from 'react'
import { Ban, ChevronRight, Clock3, ListChecks, Plus, RefreshCw } from 'lucide-react'
import { api, errorMessage, fmtDate, fmtRelative } from '../api'
import { Badge, Card, EmptyState, Field, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui'

export default function Tasks() {
  const [tasks, setTasks] = useState<any[]>([])
  const [detail, setDetail] = useState<any | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [goal, setGoal] = useState('')
  const [steps, setSteps] = useState('')
  const [creating, setCreating] = useState(false)

  async function load(status = statusFilter) {
    setLoading(true); setError('')
    try {
      const data = await api(`/api/tasks${status ? `?status=${status}` : ''}`)
      setTasks(data.tasks || [])
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load('') }, [])

  async function openTask(id: string) {
    try { setDetail((await api(`/api/tasks/${id}`)).task) } catch (err) { setError(errorMessage(err)) }
  }

  async function createTask(e: FormEvent) {
    e.preventDefault(); if (!goal.trim()) return
    setCreating(true); setError(''); setNotice('')
    try {
      const lines = steps.split('\n').map((s) => s.trim()).filter(Boolean)
      const data = await api('/api/tasks', { method: 'POST', body: { goal: goal.trim(), steps: lines } })
      setGoal(''); setSteps('')
      setNotice('Task created.')
      await load()
      setDetail(data.task)
    } catch (err) { setError(errorMessage(err)) } finally { setCreating(false) }
  }

  async function cancelTask(id: string) {
    if (!window.confirm('Cancel this task? Any pending approval for it will expire.')) return
    setError(''); setNotice('')
    try {
      const data = await api(`/api/tasks/${id}/cancel`, { method: 'POST' })
      setDetail(data.task)
      setNotice('Task cancelled. Pending approvals were expired.')
      await load()
    } catch (err) { setError(errorMessage(err)) }
  }

  const canCancel = (s?: string) => s && ['pending', 'running', 'awaiting_approval'].includes(s)

  return (
    <div>
      <PageHeader
        title="Task Manager"
        subtitle="Every goal creates a structured plan. Track progress, inspect events, review results and cancel work that has not finished."
        actions={<button className="btn btn-ghost" onClick={() => load()}><RefreshCw size={15} /> Refresh</button>}
      />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      <div className="tasks-layout">
        <div className="tasks-main">
          <Card>
            <form onSubmit={createTask} className="task-create">
              <Field label="New task goal"><input className="input" required value={goal} onChange={(e) => setGoal(e.target.value)} placeholder="e.g. Prepare the weekly release summary" /></Field>
              <Field label="Steps (optional, one per line)"><textarea className="input" rows={2} value={steps} onChange={(e) => setSteps(e.target.value)} placeholder="Collect completed work&#10;Write the summary" /></Field>
              <button className="btn btn-primary" disabled={creating}><Plus size={16} /> {creating ? 'Creating…' : 'Create task'}</button>
            </form>
          </Card>
          <div className="filter-tabs">
            {['', 'pending', 'running', 'awaiting_approval', 'completed', 'failed', 'cancelled'].map((s) => (
              <button key={s || 'all'} className={statusFilter === s ? 'active' : ''} onClick={() => { setStatusFilter(s); load(s) }}>{s ? s.replace(/_/g, ' ') : 'all'}</button>
            ))}
          </div>
          {loading && tasks.length === 0 ? <Spinner label="Loading tasks…" /> : tasks.length === 0 ? (
            <Card><EmptyState title="No tasks found">Tasks appear here when you chat with the assistant, schedule a task, run a skill, or create one manually.</EmptyState></Card>
          ) : (
            <div className="task-list">
              {tasks.map((t) => (
                <button key={t.id} className={`task-card card ${detail?.id === t.id ? 'selected' : ''}`} onClick={() => openTask(t.id)}>
                  <div className="task-card-head"><StatusBadge status={t.status} /><span className="muted small">{fmtRelative(t.updated_at)}</span></div>
                  <b>{t.goal}</b>
                  <div className="progress"><i style={{ width: `${Math.round((t.progress || 0) * 100)}%` }} /></div>
                  <div className="task-card-foot"><span>{Math.round((t.progress || 0) * 100)}% · {t.plan?.steps?.length || 0} steps</span><ChevronRight size={15} /></div>
                </button>
              ))}
            </div>
          )}
        </div>
        <aside className="task-detail card">
          {!detail ? (
            <EmptyState title="Select a task">Choose a task to see its plan, status, result and event history.</EmptyState>
          ) : (
            <>
              <div className="task-detail-head">
                <div><span className="fine">Task {detail.id.slice(0, 8)}</span><h3>{detail.goal}</h3></div>
                <StatusBadge status={detail.status} />
              </div>
              <div className="progress"><i style={{ width: `${Math.round((detail.progress || 0) * 100)}%` }} /></div>
              <div className="task-meta"><span><Clock3 size={13} /> Created {fmtDate(detail.created_at)}</span><span>Updated {fmtDate(detail.updated_at)}</span></div>
              {canCancel(detail.status) && <button className="btn btn-danger btn-sm" onClick={() => cancelTask(detail.id)}><Ban size={15} /> Cancel task</button>}
              {detail.error && <Notice tone="bad">{detail.error}</Notice>}
              {detail.result && (
                <div className="detail-block"><h4>Result</h4><pre className="result-pre">{typeof detail.result === 'string' ? detail.result : JSON.stringify(detail.result, null, 2)}</pre></div>
              )}
              <div className="detail-block">
                <h4><ListChecks size={15} /> Structured plan</h4>
                <div className="plan-detail">
                  {(detail.plan?.steps || []).map((step: any, i: number) => (
                    <div key={i} className="plan-detail-row">
                      <span className="plan-index">{step.step ?? i + 1}</span>
                      <div><b>{step.action || 'step'}</b>{step.tool && <Badge tone="info">{step.tool}</Badge>}{step.note && <p className="fine">{step.note}</p>}{step.arguments && <pre className="code-block compact">{JSON.stringify(step.arguments, null, 2)}</pre>}</div>
                    </div>
                  ))}
                </div>
                {detail.plan?.requires_approval && <p className="fine">This plan requires explicit approval before a side-effecting step runs.</p>}
              </div>
              <div className="detail-block">
                <h4>Event history</h4>
                <div className="timeline">
                  {(detail.events || []).map((e: any) => (
                    <div key={e.id} className="timeline-row"><span className="timeline-dot" /><div><b>{e.event_type.replace(/_/g, ' ')}</b><small>{e.detail || '—'}</small></div><time>{fmtRelative(e.created_at)}</time></div>
                  ))}
                </div>
              </div>
            </>
          )}
        </aside>
      </div>
    </div>
  )
}
