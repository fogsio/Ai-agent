import { useEffect, useState } from 'react'
import { ArrowRight, FlaskConical, Lightbulb, RefreshCw, ShieldCheck, Sparkles } from 'lucide-react'
import { api, errorMessage, fmtDate, fmtNumber, pct } from '../../api'
import { Badge, Card, EmptyState, Notice, PageHeader, Spinner, StatusBadge } from '../../components/ui'

export default function AdminExperiments() {
  const [proposals, setProposals] = useState<any[]>([])
  const [experiments, setExperiments] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [generating, setGenerating] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function load() {
    setLoading(true); setError('')
    try {
      const [p, e] = await Promise.all([api('/api/admin/proposals'), api('/api/admin/experiments')])
      setProposals(p.proposals || []); setExperiments(e.experiments || [])
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  async function generate() {
    setGenerating(true); setError(''); setNotice('')
    try {
      const data = await api('/api/admin/proposals/generate', { method: 'POST' })
      setNotice(data.created.length ? `${data.created.length} new improvement proposal(s) generated from measured evidence.` : 'No new proposal: existing proposals already cover the current evidence, or no weakness evidence exists yet.')
      await load()
    } catch (err) { setError(errorMessage(err)) } finally { setGenerating(false) }
  }

  async function requestApproval(proposal: any) {
    setError(''); setNotice('')
    try {
      const data = await api(`/api/admin/proposals/${proposal.id}/request-approval`, { method: 'POST' })
      setNotice(`Approval request ${data.existing ? '(already pending) ' : ''}created. Review it in the Approvals section. Approval allows isolated sandbox work only; it does not change production code, permissions or weights.`)
      await load()
    } catch (err) { setError(errorMessage(err)) }
  }

  return (
    <div>
      <PageHeader
        title="Experiment Center"
        subtitle="Self-improvement proposals come from measured evidence: feedback records, failed jobs and model evaluations. Nothing changes in production without tests and explicit administrator approval."
        actions={<><button className="btn btn-primary" disabled={generating} onClick={generate}><Sparkles size={15} /> {generating ? 'Analyzing evidence…' : 'Generate proposals from evidence'}</button><button className="btn btn-ghost" onClick={load}><RefreshCw size={15} /> Refresh</button></>}
      />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      <div className="info-banner"><ShieldCheck size={18} /><div><b>Controlled self-improvement.</b> The agent can identify weaknesses, write proposals and request experiments. It cannot modify production code, security controls, permissions or active model weights by itself. Candidate model experiments run in separate version directories; evaluation reports and rollback stay available.</div></div>

      <h2 className="section-heading"><Lightbulb size={18} /> Improvement proposals <Badge tone="violet">{proposals.length}</Badge></h2>
      {loading && proposals.length === 0 ? <Spinner label="Loading proposals…" /> : proposals.length === 0 ? (
        <Card><EmptyState title="No improvement proposals yet">Use the workspace with feedback, or run training, then choose “Generate proposals from evidence”. New proposals appear only when measured evidence supports them.</EmptyState></Card>
      ) : (
        <div className="proposal-list">
          {proposals.map((p) => (
            <Card key={p.id} className="proposal-card">
              <div className="proposal-head">
                <div className="proposal-title"><span className="proposal-icon"><Lightbulb size={18} /></span><div><h3>{p.title}</h3><small className="muted">Created {fmtDate(p.created_at)}</small></div></div>
                <StatusBadge status={p.status} />
              </div>
              <div className="proposal-grid">
                <div><span className="stat-label">Measured weakness</span><p>{p.weakness}</p></div>
                <div><span className="stat-label">Proposed change</span><p>{p.proposed_change}</p></div>
                <div><span className="stat-label">Evaluation criteria</span><pre className="code-block compact">{JSON.stringify(p.evaluation_criteria, null, 2)}</pre></div>
                <div><span className="stat-label">Evidence</span><pre className="code-block compact">{JSON.stringify(p.evidence, null, 2).slice(0, 1600)}</pre></div>
              </div>
              <div className="row-actions">
                {['proposed', 'testing'].includes(p.status) && <button className="btn btn-primary btn-sm" onClick={() => requestApproval(p)}><ShieldCheck size={14} /> Request approval for sandbox work</button>}
                {p.status === 'awaiting_approval' && <a className="btn btn-outline btn-sm" href="/admin/approvals">Open Approvals <ArrowRight size={14} /></a>}
                {p.experiment_id && <span className="fine">Linked experiment: {p.experiment_id.slice(0, 8)}</span>}
              </div>
            </Card>
          ))}
        </div>
      )}

      <h2 className="section-heading"><FlaskConical size={18} /> Experiments & candidate comparisons <Badge tone="violet">{experiments.length}</Badge></h2>
      {experiments.length === 0 ? <Card><EmptyState title="No experiments yet">Every candidate training run creates an experiment with baseline comparison, evaluation metrics and a written report.</EmptyState></Card> : (
        <div className="experiment-list">
          {experiments.map((e) => {
            const m = e.metrics || {}
            const test = m.test || {}
            const base = m.baseline_test || {}
            const delta = m.test_loss_delta_baseline_minus_candidate
            return (
              <Card key={e.id} className="experiment-card">
                <div className="experiment-head">
                  <div><h3>{e.name}</h3><small className="muted">{fmtDate(e.created_at)} · sandbox report: <code>{e.sandbox_path || '—'}</code></small></div>
                  <StatusBadge status={e.status} />
                </div>
                <div className="metric-grid">
                  <div><span className="stat-label">Baseline test loss</span><b>{base.loss ?? 'n/a (random init)'}</b><small>perplexity {base.perplexity ?? 'n/a'}</small></div>
                  <div><span className="stat-label">Candidate test loss</span><b>{test.loss ?? '—'}</b><small>perplexity {test.perplexity ?? '—'}</small></div>
                  <div><span className="stat-label">Token accuracy</span><b>{test.token_accuracy != null ? pct(test.token_accuracy) : '—'}</b><small>baseline {base.token_accuracy != null ? pct(base.token_accuracy) : 'n/a'}</small></div>
                  <div><span className="stat-label">Loss delta</span><b className={delta > 0 ? 'good-text' : delta < 0 ? 'bad-text' : ''}>{delta ?? '—'}</b><small>positive = candidate better</small></div>
                  <div><span className="stat-label">Parameters</span><b>{fmtNumber(m.parameter_count)}</b><small>{m.device || '—'} · seed {m.seed ?? '—'}</small></div>
                  <div><span className="stat-label">Training time</span><b>{m.training_duration_seconds != null ? `${m.training_duration_seconds}s` : '—'}</b><small>candidate {e.candidate_version}</small></div>
                </div>
                {e.report && <details className="raw-details" open><summary>Experiment report</summary><pre className="result-pre">{e.report}</pre></details>}
                <p className="fine">{m.limitations || 'Promotion requires administrator approval in the Approvals section. Rollback is available in the Model Lab.'}</p>
              </Card>
            )
          })}
        </div>
      )}
    </div>
  )
}
