import { useEffect, useState, type FormEvent } from 'react'
import { BrainCircuit, FlaskConical, Play, RefreshCw, RotateCcw, Search, Sparkles, Upload, X } from 'lucide-react'
import { api, errorMessage, fmtDate, fmtNumber, fmtRelative, pct } from '../../api'
import { Badge, Card, EmptyState, Field, Notice, PageHeader, Spinner, StatusBadge } from '../../components/ui'

const DEFAULT_FORM = {
  dataset_version: '', steps: 60, n_layer: 2, n_head: 4, n_embd: 64, block_size: 64, batch_size: 8, seed: 1337, learning_rate: 0.003, vocab_size: 280,
}

export default function AdminModels() {
  const [models, setModels] = useState<any[]>([])
  const [active, setActive] = useState<any | null>(null)
  const [datasets, setDatasets] = useState<any[]>([])
  const [jobs, setJobs] = useState<any[]>([])
  const [form, setForm] = useState<any>({ ...DEFAULT_FORM })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [detail, setDetail] = useState<any | null>(null)
  const [genFor, setGenFor] = useState<string | null>(null)
  const [genPrompt, setGenPrompt] = useState('User: calculate 12 + 7\nAssistant:')
  const [genResult, setGenResult] = useState<any | null>(null)

  async function loadAll() {
    setLoading(true); setError('')
    try {
      const [m, d, j] = await Promise.all([api('/api/admin/models'), api('/api/admin/datasets'), api('/api/admin/jobs')])
      setModels(m.models || []); setActive(m.active || null); setDatasets((d.datasets || []).filter((x: any) => x.status === 'ready')); setJobs(j.jobs || [])
      setForm((prev: any) => ({ ...prev, dataset_version: prev.dataset_version || (d.datasets || []).find((x: any) => x.status === 'ready')?.version || '' }))
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { loadAll() }, [])

  async function train(e: FormEvent) {
    e.preventDefault(); setError(''); setNotice(''); setBusy('train')
    const config = { steps: Number(form.steps), n_layer: Number(form.n_layer), n_head: Number(form.n_head), n_embd: Number(form.n_embd), block_size: Number(form.block_size), batch_size: Number(form.batch_size), seed: Number(form.seed), learning_rate: Number(form.learning_rate), vocab_size: Number(form.vocab_size), eval_interval: Math.max(2, Math.min(20, Math.floor(Number(form.steps) / 3))) }
    try {
      const data = await api('/api/admin/models/train', { method: 'POST', body: { dataset_version: form.dataset_version || null, include_seed: true, config } })
      setNotice(`Training job ${data.job.id.slice(0, 8)} queued for candidate ${data.run?.config?.version || ''}. A worker trains it in a separate version folder. Click Refresh to see completion.`)
      await loadAll()
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(null) }
  }

  async function inspect(id: string) {
    setError('')
    try {
      const data = await api(`/api/admin/models/${id}`)
      setDetail(detail?.model?.id === id ? null : data)
    } catch (err) { setError(errorMessage(err)) }
  }

  async function evaluate(model: any) {
    setBusy(model.id); setError(''); setNotice('')
    try { const data = await api(`/api/admin/models/${model.id}/evaluate`, { method: 'POST', body: { dataset_version: model.dataset_version } }); setNotice(`Evaluation job ${data.job.id.slice(0, 8)} queued for ${model.version}. Refresh shortly.`); await loadAll() }
    catch (err) { setError(errorMessage(err)) } finally { setBusy(null) }
  }

  async function promote(model: any) {
    const note = window.prompt(`Promote ${model.version} to active production? This requires an already approved approval request.`, 'Reviewed evaluation report')
    if (note === null) return
    setBusy(model.id); setError(''); setNotice('')
    try { const data = await api(`/api/admin/models/${model.id}/promote`, { method: 'POST', body: { note } }); setNotice(`${data.model.version} is now active. Previous weights remain for rollback.`); await loadAll() }
    catch (err) { setError(errorMessage(err)) } finally { setBusy(null) }
  }

  async function rollback(model: any) {
    if (!window.confirm(`Roll back production to ${model.version}? The current active model becomes retired.`)) return
    setBusy(model.id); setError(''); setNotice('')
    try { const data = await api(`/api/admin/models/${model.id}/rollback`, { method: 'POST', body: { note: 'Rollback from Model Lab' } }); setNotice(`Rollback complete. Active model is now ${data.model.version}.`); await loadAll() }
    catch (err) { setError(errorMessage(err)) } finally { setBusy(null) }
  }

  async function generate(model: any) {
    setBusy(model.id); setError(''); setGenResult(null)
    try { setGenResult(await api(`/api/admin/models/${model.id}/generate`, { method: 'POST', body: { prompt: genPrompt, max_new_tokens: 40, temperature: 0.7, top_k: 25 } })) }
    catch (err) { setError(errorMessage(err)) } finally { setBusy(null) }
  }

  async function cancelJob(id: string) {
    try { await api(`/api/admin/jobs/${id}/cancel`, { method: 'POST' }); setNotice('Cancellation requested for job.'); await loadAll() }
    catch (err) { setError(errorMessage(err)) }
  }

  const pendingApprovals = jobs.filter((j) => j.type === 'train_candidate' && ['queued', 'running'].includes(j.status)).slice(0, 5)

  return (
    <div>
      <PageHeader title="Model Laboratory" subtitle="Configure the original tiny transformer, train candidates from random weights, compare held-out metrics, test generation, request approval-gated promotion and roll back." actions={<button className="btn btn-ghost" onClick={loadAll}><RefreshCw size={15} /> Refresh</button>} />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}

      <div className="admin-grid">
        <Card title="Train a candidate model" className="span-2">
          <form onSubmit={train} className="form-stack">
            <div className="form-row four">
              <Field label="Dataset version"><select className="input" value={form.dataset_version} required onChange={(e) => setForm({ ...form, dataset_version: e.target.value })}><option value="">No ready dataset</option>{datasets.map((d) => <option key={d.id} value={d.version}>{d.version} ({d.size} examples)</option>)}</select></Field>
              <Field label="Steps" hint={`1–${400}`}><input className="input" type="number" min={1} max={400} value={form.steps} onChange={(e) => setForm({ ...form, steps: e.target.value })} /></Field>
              <Field label="Layers"><input className="input" type="number" min={1} max={6} value={form.n_layer} onChange={(e) => setForm({ ...form, n_layer: e.target.value })} /></Field>
              <Field label="Heads"><input className="input" type="number" min={1} max={8} value={form.n_head} onChange={(e) => setForm({ ...form, n_head: e.target.value })} /></Field>
            </div>
            <div className="form-row five">
              <Field label="Embedding size"><input className="input" type="number" min={16} max={256} step={16} value={form.n_embd} onChange={(e) => setForm({ ...form, n_embd: e.target.value })} /></Field>
              <Field label="Context block"><input className="input" type="number" min={16} max={256} value={form.block_size} onChange={(e) => setForm({ ...form, block_size: e.target.value })} /></Field>
              <Field label="Batch size"><input className="input" type="number" min={1} max={64} value={form.batch_size} onChange={(e) => setForm({ ...form, batch_size: e.target.value })} /></Field>
              <Field label="Vocabulary target"><input className="input" type="number" min={257} max={2000} value={form.vocab_size} onChange={(e) => setForm({ ...form, vocab_size: e.target.value })} /></Field>
              <Field label="Learning rate"><input className="input" type="number" min={0.00001} max={0.05} step={0.0005} value={form.learning_rate} onChange={(e) => setForm({ ...form, learning_rate: e.target.value })} /></Field>
            </div>
            <div className="train-row">
              <Field label="Random seed"><input className="input seed-input" type="number" value={form.seed} onChange={(e) => setForm({ ...form, seed: e.target.value })} /></Field>
              <button className="btn btn-primary" disabled={busy === 'train' || !form.dataset_version}><BrainCircuit size={16} /> {busy === 'train' ? 'Queueing…' : 'Queue candidate training'}</button>
              <span className="fine">Weights start from random initialization. The candidate trains in its own version folder. Promotion always needs a separate administrator approval.</span>
            </div>
          </form>
          {pendingApprovals.length > 0 && (
            <div className="job-list compact-list">
              {pendingApprovals.map((j) => <div key={j.id} className="job-row"><StatusBadge status={j.status} /><b>{j.result?.version || 'candidate training'}</b><span className="progress-text">{Math.round((j.progress || 0) * 100)}%</span><button className="btn btn-ghost btn-xs danger" onClick={() => cancelJob(j.id)}><X size={13} /> Cancel</button><small>{fmtRelative(j.created_at)}</small></div>)}
            </div>
          )}
        </Card>

        <Card title={`Registered models (${models.length})`} className="span-2">
          {loading && models.length === 0 ? <Spinner label="Loading models…" /> : models.length === 0 ? <EmptyState title="No models registered">Run bootstrap or queue training above.</EmptyState> : (
            <div className="model-list">
              {models.map((m) => {
                const ev = m.evaluation_results || {}
                const test = ev.test || {}
                const base = ev.baseline_test || {}
                const delta = ev.test_loss_delta_baseline_minus_candidate
                return (
                  <div key={m.id} className={`model-card ${m.active ? 'active' : ''}`}>
                    <div className="model-card-head">
                      <div className="model-title"><span className="model-orb"><Sparkles size={18} /></span><div><h3>{m.version} {m.active && <Badge tone="good">active production</Badge>}</h3><small>{m.architecture} · {fmtNumber(m.param_count)} parameters · parent {m.parent_version || 'random init'} · {fmtDate(m.training_date || m.created_at)}</small></div></div>
                      <div className="model-badges"><StatusBadge status={m.deployment_status} /><StatusBadge status={m.approval_status} /></div>
                    </div>
                    <div className="metric-grid">
                      <div><span className="stat-label">Test loss</span><b>{test.loss ?? '—'}</b><small>baseline {base.loss ?? 'n/a'}</small></div>
                      <div><span className="stat-label">Test perplexity</span><b>{test.perplexity ?? '—'}</b><small>baseline {base.perplexity ?? 'n/a'}</small></div>
                      <div><span className="stat-label">Token accuracy</span><b>{test.token_accuracy != null ? pct(test.token_accuracy) : '—'}</b><small>baseline {base.token_accuracy != null ? pct(base.token_accuracy) : 'n/a'}</small></div>
                      <div><span className="stat-label">Loss delta</span><b className={delta > 0 ? 'good-text' : delta < 0 ? 'bad-text' : ''}>{delta ?? '—'}</b><small>{delta == null ? 'no baseline yet' : delta > 0 ? 'candidate better on held-out test' : 'candidate worse on held-out test'}</small></div>
                      <div><span className="stat-label">Training time</span><b>{ev.training_duration_seconds != null ? `${ev.training_duration_seconds}s` : '—'}</b><small>{ev.device || '—'} · seed {ev.seed ?? '—'}</small></div>
                      <div><span className="stat-label">Dataset</span><b>{m.dataset_version || '—'}</b><small>{test.examples ?? 0} held-out test examples</small></div>
                    </div>
                    <div className="model-actions">
                      <button className="btn btn-ghost btn-sm" onClick={() => inspect(m.id)}><Search size={14} /> {detail?.model?.id === m.id ? 'Hide details' : 'Inspect checkpoints'}</button>
                      <button className="btn btn-ghost btn-sm" disabled={busy === m.id} onClick={() => evaluate(m)}><FlaskConical size={14} /> Evaluate</button>
                      <button className="btn btn-ghost btn-sm" onClick={() => { setGenFor(genFor === m.id ? null : m.id); setGenResult(null) }}><Play size={14} /> Generate</button>
                      {!m.active && m.approval_status === 'approved' && <button className="btn btn-primary btn-sm" disabled={busy === m.id} onClick={() => promote(m)}><Upload size={14} /> Promote</button>}
                      {!m.active && m.approval_status !== 'approved' && <a className="btn btn-outline btn-sm" href="/admin/approvals">Review approval request</a>}
                      {m.approval_status === 'approved' && !m.active && <button className="btn btn-ghost btn-sm" disabled={busy === m.id} onClick={() => rollback(m)}><RotateCcw size={14} /> Roll back to this version</button>}
                      {m.active && <span className="fine">Active model is serving inference.</span>}
                    </div>
                    {genFor === m.id && (
                      <div className="generate-box">
                        <Field label="Prompt"><textarea className="input" rows={2} value={genPrompt} onChange={(e) => setGenPrompt(e.target.value)} /></Field>
                        <button className="btn btn-primary btn-sm" disabled={busy === m.id} onClick={() => generate(m)}><Sparkles size={14} /> {busy === m.id ? 'Generating…' : 'Generate with this checkpoint'}</button>
                        {genResult && <div className="tool-result"><span className="stat-label">Completion ({genResult.generated_tokens} tokens, {fmtNumber(genResult.parameter_count)} parameters)</span><pre className="code-block neural">{genResult.completion || '(empty)'}</pre><p className="fine">Pattern completion from this project's own weights. It can be inaccurate.</p></div>}
                      </div>
                    )}
                    {detail?.model?.id === m.id && (
                      <div className="model-detail">
                        <div className="detail-block"><h4>Checkpoints</h4>{(detail.checkpoints || []).map((c: any) => <div key={c.id} className="checkpoint-row"><Badge tone="neutral">step {c.step}</Badge><code className="small-code">{c.path}</code><span>val loss {c.val_loss ?? '—'}</span><small>{fmtDate(c.created_at)}</small></div>)}</div>
                        <div className="detail-block"><h4>Evaluation history</h4>{(detail.evaluations || []).map((e: any) => <div key={e.id} className="checkpoint-row"><Badge tone="info">{e.dataset_version}</Badge><span>loss {e.metrics?.loss ?? '—'} · ppl {e.metrics?.perplexity ?? '—'} · acc {e.metrics?.tokens ? pct(e.metrics.token_accuracy) : '—'}</span><small>{fmtDate(e.created_at)}</small></div>)}</div>
                        <div className="detail-block"><h4>Architecture & training config</h4><pre className="code-block compact">{JSON.stringify({ architecture_config: m.architecture_config, training_config: m.training_config, checkpoint_location: m.checkpoint_location }, null, 2)}</pre></div>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </Card>
      </div>
    </div>
  )
}
