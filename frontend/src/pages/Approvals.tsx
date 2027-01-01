import { useEffect, useState } from 'react'
import { Check, Clock3, RefreshCw, ShieldAlert, ShieldCheck, X } from 'lucide-react'
import { api, errorMessage, fmtDate, fmtRelative } from '../api'
import { Badge, Card, EmptyState, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui'

export function ApprovalCard({ approval, onDecided, admin = false }: { approval: any; onDecided: () => void; admin?: boolean }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<any>(null)

  async function decide(decision: 'approved' | 'rejected') {
    setBusy(true); setError('')
    try {
      const data = await api(`/api/approvals/${approval.id}/decide`, { method: 'POST', body: { decision, note } })
      setResult(data.result)
      setBusy(false)
      onDecided()
    } catch (err) { setError(errorMessage(err)); setBusy(false) }
  }

  const riskTone = approval.risk === 'high' ? 'bad' : approval.risk === 'medium' ? 'warn' : 'good'
  return (
    <Card className={`approval-card risk-${approval.risk}`}>
      <div className="approval-head">
        <div className="approval-title">
          <span className={`approval-icon risk-${approval.risk}`}><ShieldAlert size={19} /></span>
          <div><h3>{approval.action}</h3><small className="muted">{approval.target_type.replace(/_/g, ' ')} · requested {fmtRelative(approval.created_at)}{approval.user_id ? ` · user ${approval.user_id.slice(0, 8)}` : ''}</small></div>
        </div>
        <div className="approval-badges"><Badge tone={riskTone as any}>{approval.risk} risk</Badge><StatusBadge status={approval.status} /></div>
      </div>
      <div className="approval-grid">
        <div><span className="stat-label">Reason</span><p>{approval.reason}</p></div>
        <div><span className="stat-label">Expected side effects</span><p>{approval.expected_side_effects}</p></div>
        <div><span className="stat-label">Required permissions</span><div className="chip-row">{(approval.permissions || []).map((p: string) => <code key={p} className="perm-chip">{p}</code>)}{(!approval.permissions || approval.permissions.length === 0) && <span className="muted">none</span>}</div></div>
        <div><span className="stat-label">Expires</span><p>{approval.expires_at ? fmtDate(approval.expires_at) : 'no expiry set'}</p></div>
      </div>
      {approval.tool && (
        <div className="approval-args"><span className="stat-label">Tool: <code>{approval.tool}</code></span><pre className="code-block compact">{approval.tool_arguments ? (() => { try { return JSON.stringify(JSON.parse(approval.tool_arguments), null, 2) } catch { return approval.tool_arguments } })() : '{}'}</pre></div>
      )}
      {approval.target_type === 'model_promotion' && <div className="approval-report"><span className="stat-label">Evaluation report</span><pre className="result-pre">{approval.reason}</pre></div>}
      {approval.status === 'pending' && (
        <>
          {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
          <div className="approval-decision">
            <input className="input" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Decision note (optional, recorded in audit log)" maxLength={1000} />
            <div className="row-actions">
              <button className="btn btn-primary" disabled={busy} onClick={() => decide('approved')}><Check size={16} /> {busy ? 'Working…' : 'Approve'}</button>
              <button className="btn btn-danger" disabled={busy} onClick={() => decide('rejected')}><X size={16} /> Reject</button>
            </div>
          </div>
        </>
      )}
      {approval.status !== 'pending' && (
        <div className="approval-outcome">
          <span><Clock3 size={14} /> Decided {approval.decided_at ? fmtDate(approval.decided_at) : '—'}</span>
          {approval.decision_note && <span>Note: {approval.decision_note}</span>}
          {result && <pre className="code-block compact">{JSON.stringify(result, null, 2)}</pre>}
        </div>
      )}
    </Card>
  )
}

export default function Approvals() {
  const [approvals, setApprovals] = useState<any[]>([])
  const [status, setStatus] = useState('pending')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function load(s = status) {
    setLoading(true); setError('')
    try {
      const data = await api(`/api/approvals${s ? `?status=${s}` : ''}`)
      setApprovals(data.approvals || [])
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  function onDecided() {
    setNotice('Decision recorded. Execution result and audit log were updated.')
    load()
  }

  return (
    <div>
      <PageHeader
        title="Approval Center"
        subtitle="Side-effecting actions wait here. Approving runs the action through the permission layer again; rejecting leaves it unexecuted."
        actions={<button className="btn btn-ghost" onClick={() => load()}><RefreshCw size={15} /> Refresh</button>}
      />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      <div className="info-banner"><ShieldCheck size={18} /><div><b>You stay in control.</b> Requests expire after one hour. Cancelling a task expires its pending approval. Level 3 bounded autonomy runs only medium-risk local tools; high-risk actions still need approval.</div></div>
      <div className="filter-tabs">
        {[['pending', 'Pending'], ['approved', 'Approved'], ['rejected', 'Rejected'], ['expired', 'Expired'], ['', 'All']].map(([value, label]) => (
          <button key={value || 'all'} className={status === value ? 'active' : ''} onClick={() => { setStatus(value); load(value) }}>{label}</button>
        ))}
      </div>
      {loading && approvals.length === 0 ? <Spinner label="Loading approvals…" /> : approvals.length === 0 ? (
        <Card><EmptyState title={status === 'pending' ? 'Nothing needs your approval' : 'No approvals in this view'}>Ask the assistant to write a file, or select suggestion mode in Settings, to see approval requests here.</EmptyState></Card>
      ) : approvals.map((a) => <ApprovalCard key={a.id} approval={a} onDecided={onDecided} />)}
    </div>
  )
}
