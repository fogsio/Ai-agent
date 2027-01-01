import { useEffect, useState, type FormEvent } from 'react'
import { BookOpenCheck, Check, Database, Download, Eye, FileJson, FlaskConical, RefreshCw, Trash2, X } from 'lucide-react'
import { api, downloadFile, errorMessage, fmtDate, fmtNumber, fmtRelative, pct } from '../../api'
import { Badge, Card, EmptyState, Field, Notice, PageHeader, Spinner, StatusBadge, Toggle } from '../../components/ui'

export default function AdminLearning() {
  const [learning, setLearning] = useState<any | null>(null)
  const [datasets, setDatasets] = useState<any[]>([])
  const [jobs, setJobs] = useState<any[]>([])
  const [filter, setFilter] = useState('pending')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [datasetName, setDatasetName] = useState('central-learning')
  const [includeSeed, setIncludeSeed] = useState(true)
  const [examples, setExamples] = useState<any | null>(null)
  const [preparing, setPreparing] = useState(false)

  async function loadAll(f = filter) {
    setLoading(true); setError('')
    try {
      const [l, d, j] = await Promise.all([
        api(`/api/admin/learning${f ? `?review_status=${f}` : ''}`), api('/api/admin/datasets'), api('/api/admin/jobs'),
      ])
      setLearning(l); setDatasets(d.datasets || []); setJobs(j.jobs || [])
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { loadAll() }, [])

  async function review(id: string, decision: 'approved' | 'rejected') {
    setBusy(id); setError(''); setNotice('')
    try { await api(`/api/admin/learning/${id}/review`, { method: 'POST', body: { decision } }); setNotice(`Record ${decision}.`); await loadAll() }
    catch (err) { setError(errorMessage(err)) } finally { setBusy(null) }
  }

  async function deleteRecord(id: string) {
    if (!window.confirm('Delete this learning record and deactivate its dataset examples?')) return
    setBusy(id); setError(''); setNotice('')
    try { await api(`/api/admin/learning/${id}`, { method: 'DELETE' }); setNotice('Learning record deleted.'); await loadAll() }
    catch (err) { setError(errorMessage(err)) } finally { setBusy(null) }
  }

  async function prepare(e: FormEvent) {
    e.preventDefault(); setPreparing(true); setError(''); setNotice('')
    try {
      const data = await api('/api/admin/datasets/prepare', { method: 'POST', body: { name: datasetName, include_seed: includeSeed } })
      setNotice(`Dataset job ${data.job.id.slice(0, 8)} queued. A background worker is building it. Click Refresh in a few seconds.`)
      await loadAll()
    } catch (err) { setError(errorMessage(err)) } finally { setPreparing(false) }
  }

  async function cancelJob(id: string) {
    setError(''); setNotice('')
    try { await api(`/api/admin/jobs/${id}/cancel`, { method: 'POST' }); setNotice('Cancellation requested. Running training stops at its next progress checkpoint.'); await loadAll() }
    catch (err) { setError(errorMessage(err)) }
  }

  async function toggleExamples(ds: any) {
    if (examples?.dataset?.id === ds.id) { setExamples(null); return }
    setError('')
    try { setExamples(await api(`/api/admin/datasets/${ds.id}/examples`)); setNotice('Dataset content viewed. This access is recorded in the audit log.') }
    catch (err) { setError(errorMessage(err)) }
  }

  async function exportDataset(ds: any) {
    setError('')
    try { await downloadFile(`/api/admin/datasets/${ds.id}/export`, `${ds.version}.jsonl`); setNotice('Sanitized dataset exported. This access is recorded in the audit log.') }
    catch (err) { setError(errorMessage(err)) }
  }

  async function deleteDataset(ds: any) {
    if (!window.confirm(`Delete dataset ${ds.version}? Its examples will be deactivated and it cannot be used for new training.`)) return
    setError(''); setNotice('')
    try { await api(`/api/admin/datasets/${ds.id}`, { method: 'DELETE' }); setNotice('Dataset deleted (soft delete; examples deactivated).'); await loadAll() }
    catch (err) { setError(errorMessage(err)) }
  }

  if (loading && !learning) return <Spinner label="Loading learning dashboard…" />
  if (!learning) return <Notice tone="bad">{error || 'Could not load learning dashboard.'}</Notice>
  const s = learning.stats
  return (
    <div>
      <PageHeader title="Learning dashboard" subtitle="Review sanitized contributions, manage versioned datasets, watch the training queue and inspect candidates. Learning content access is audited." actions={<button className="btn btn-ghost" onClick={() => loadAll()}><RefreshCw size={15} /> Refresh</button>} />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      <div className="stat-grid admin-stats">
        <div className="stat-card card"><span className="stat-icon violet"><BookOpenCheck size={19} /></span><span className="stat-label">Learning records</span><b>{s.total_records}</b><small>{s.pending} pending · {s.rejected} rejected · {s.withdrawn} withdrawn</small></div>
        <div className="stat-card card"><span className="stat-icon green"><Check size={19} /></span><span className="stat-label">Approved examples</span><b>{s.approved}</b><small>avg quality {s.average_quality}</small></div>
        <div className="stat-card card"><span className="stat-icon amber"><FlaskConical size={19} /></span><span className="stat-label">Recurring mistakes</span><b>{s.recurring_mistakes}</b><small>negative feedback or corrections</small></div>
        <div className="stat-card card"><span className="stat-icon blue"><Database size={19} /></span><span className="stat-label">Consent coverage</span><b>{pct(s.consent_coverage)}</b><small>{s.consenting_users} of {s.total_users} users opted in</small></div>
      </div>

      <div className="admin-grid">
        <Card title="Create a versioned dataset" className="span-2">
          <form className="filter-row" onSubmit={prepare}>
            <Field label="Dataset name"><input className="input" value={datasetName} maxLength={120} onChange={(e) => setDatasetName(e.target.value)} /></Field>
            <div className="inline-toggle"><Toggle checked={includeSeed} onChange={setIncludeSeed} label="Include seed corpus" /><span>Include the CC0 project seed corpus</span></div>
            <button className="btn btn-primary" disabled={preparing}><Database size={16} /> {preparing ? 'Queueing…' : 'Queue dataset preparation'}</button>
          </form>
          <p className="fine">Only approved records from consenting users plus the approved seed corpus are included. Groups are split by conversation/source so one conversation cannot appear in both training and evaluation. Sensitive identifiers were redacted before storage.</p>
        </Card>

        <Card title="Training queue & workers" className="span-2">
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Created</th><th>Type</th><th>Status</th><th>Progress</th><th>Attempts</th><th>Result / error</th><th /></tr></thead>
              <tbody>
                {jobs.slice(0, 12).map((j) => (
                  <tr key={j.id}>
                    <td className="nowrap">{fmtRelative(j.created_at)}</td><td><b>{j.type.replace(/_/g, ' ')}</b></td>
                    <td><StatusBadge status={j.status} /></td>
                    <td><div className="progress small"><i style={{ width: `${Math.round((j.progress || 0) * 100)}%` }} /></div><small>{Math.round((j.progress || 0) * 100)}%</small></td>
                    <td>{j.attempts}/{j.max_attempts}</td>
                    <td className="cell-wrap">{j.status === 'failed' ? <span className="bad-text">{j.error?.split('\n')[0]}</span> : j.type === 'prepare_dataset' && j.result?.dataset ? <span>{j.result.dataset.version} · {j.result.dataset.size} examples</span> : <code className="small-code">{Object.keys(j.result || {}).slice(0, 4).join(', ') || '—'}</code>}</td>
                    <td>{['queued', 'running'].includes(j.status) ? <button className="btn btn-ghost btn-xs danger" onClick={() => cancelJob(j.id)}><X size={13} /> Cancel</button> : '—'}</td>
                  </tr>
                ))}
                {jobs.length === 0 && <tr><td colSpan={7} className="muted">No background jobs yet.</td></tr>}
              </tbody>
            </table>
          </div>
          <p className="fine">Jobs persist in the database. A queue job survives API restarts. The worker re-queues jobs abandoned beyond their timeout with bounded retries. Training pause and emergency stop are controlled on the System page.</p>
        </Card>

        <Card title="Learning records for review" className="span-2" actions={
          <div className="filter-tabs inline">{[['pending', 'Pending'], ['approved', 'Approved'], ['rejected', 'Rejected'], ['withdrawn', 'Withdrawn'], ['', 'All']].map(([v, l]) => <button key={v || 'all'} className={filter === v ? 'active' : ''} onClick={() => { setFilter(v); loadAll(v) }}>{l}</button>)}</div>
        }>
          {loading ? <Spinner /> : learning.records.length === 0 ? <EmptyState title="No records in this view">Records appear when consenting users submit feedback with corrections or positive ratings.</EmptyState> : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Created</th><th>Category</th><th>Sanitized input</th><th>Original response</th><th>Correction / expected</th><th>Score</th><th>Quality</th><th>Review</th><th>Consent</th><th /></tr></thead>
                <tbody>
                  {learning.records.map((r: any) => (
                    <tr key={r.id}>
                      <td className="nowrap">{fmtDate(r.created_at)}<small className="cell-sub">{r.pseudonym}</small></td>
                      <td><Badge tone="info">{r.category.replace(/_/g, ' ')}</Badge><small className="cell-sub">conf {r.confidence}</small></td>
                      <td className="cell-wrap">{r.input}</td>
                      <td className="cell-wrap">{r.original_response}</td>
                      <td className="cell-wrap">{r.correction || r.expected_output || <span className="muted">—</span>}</td>
                      <td>{r.feedback_score === 1 ? <Badge tone="good">+1</Badge> : r.feedback_score === -1 ? <Badge tone="bad">−1</Badge> : '—'}</td>
                      <td>{r.quality_score}</td>
                      <td><StatusBadge status={r.review_status} /></td>
                      <td><StatusBadge status={r.consent_status} /></td>
                      <td>
                        <div className="row-actions vertical">
                          {r.review_status === 'pending' && <><button className="btn btn-primary btn-xs" disabled={busy === r.id} onClick={() => review(r.id, 'approved')}><Check size={13} /> Approve</button><button className="btn btn-ghost btn-xs" disabled={busy === r.id} onClick={() => review(r.id, 'rejected')}><X size={13} /> Reject</button></>}
                          <button className="btn btn-ghost btn-xs danger" disabled={busy === r.id} onClick={() => deleteRecord(r.id)}><Trash2 size={13} /> Delete</button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="fine">Corrections are marked verified when approved. Unverified claims are never promoted to shared knowledge automatically. Withdrawn records cannot be approved.</p>
        </Card>

        <Card title="Datasets" className="span-2">
          {examples && (
            <div className="dataset-examples">
              <div className="dataset-examples-head"><b>Examples from {examples.dataset.version}</b><button className="btn btn-ghost btn-xs" onClick={() => setExamples(null)}><X size={13} /> Close</button></div>
              {examples.examples.map((ex: any) => <div key={ex.id} className="example-row"><Badge tone={ex.split === 'train' ? 'info' : ex.split === 'validation' ? 'warn' : 'violet'}>{ex.split}</Badge><div><small>{ex.provenance}</small><p><b>Input:</b> {ex.input || '—'}</p><p><b>Output:</b> {ex.output}</p></div></div>)}
            </div>
          )}
          <div className="dataset-list">
            {datasets.length === 0 && <EmptyState title="No datasets yet">Queue dataset preparation above.</EmptyState>}
            {datasets.map((d) => (
              <div key={d.id} className={`dataset-card ${d.status === 'deleted' ? 'deleted' : ''}`}>
                <div className="dataset-head"><div><b>{d.name}</b><code>{d.version}</code><StatusBadge status={d.status} /></div><span className="muted small">{fmtDate(d.created_at)}</span></div>
                <div className="dataset-counts"><span><b>{d.size}</b> examples</span><span>train <b>{d.train_count}</b></span><span>validation <b>{d.validation_count}</b></span><span>test <b>{d.test_count}</b></span></div>
                <p className="fine">{d.description}</p>
                {d.status !== 'deleted' && <div className="row-actions"><button className="btn btn-outline btn-xs" onClick={() => toggleExamples(d)}><Eye size={13} /> Examples</button><button className="btn btn-outline btn-xs" onClick={() => exportDataset(d)}><Download size={13} /> Export JSONL</button><button className="btn btn-ghost btn-xs danger" onClick={() => deleteDataset(d)}><Trash2 size={13} /> Delete</button></div>}
              </div>
            ))}
          </div>
        </Card>

        <Card title="Candidate models" className="span-2">
          {learning.candidates.length === 0 ? <EmptyState title="No candidate models">Queue training in the Model Lab after a dataset is ready.</EmptyState> : (
            <div className="candidate-list">
              {learning.candidates.map((m: any) => (
                <div key={m.id} className="candidate-row"><div><b>{m.version}</b><code>{m.architecture}</code><small>{fmtNumber(m.param_count)} params · dataset {m.dataset_version}</small></div><div className="candidate-metrics"><span>test loss <b>{m.evaluation_results?.test?.loss ?? '—'}</b></span><span>delta vs baseline <b>{m.evaluation_results?.test_loss_delta_baseline_minus_candidate ?? '—'}</b></span></div><div><Badge tone="warn">{m.deployment_status}</Badge><StatusBadge status={m.approval_status} /></div></div>
              ))}
            </div>
          )}
          <p className="fine">A candidate is never active until an administrator approves the pending promotion request in the Approvals section.</p>
        </Card>
      </div>
    </div>
  )
}
