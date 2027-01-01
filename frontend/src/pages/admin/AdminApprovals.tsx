import { useEffect, useState } from 'react'
import { RefreshCw, ShieldCheck } from 'lucide-react'
import { api, errorMessage } from '../../api'
import { Card, EmptyState, Notice, PageHeader, Spinner } from '../../components/ui'
import { ApprovalCard } from '../Approvals'

export default function AdminApprovals() {
  const [approvals, setApprovals] = useState<any[]>([])
  const [status, setStatus] = useState('pending')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function load(s = status) {
    setLoading(true); setError('')
    try { setApprovals((await api(`/api/admin/approvals${s ? `?status=${s}` : ''}`)).approvals || []) }
    catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  function onDecided() {
    setNotice('Decision recorded and written to the audit log. A model promotion approval applies the promotion immediately; a rejection marks the candidate rejected.')
    load()
  }

  return (
    <div>
      <PageHeader title="Approval governance" subtitle="Every pending promotion, improvement and side-effecting action across the platform. Administrator decisions are authenticated, authorized and audited." actions={<button className="btn btn-ghost" onClick={() => load()}><RefreshCw size={15} /> Refresh</button>} />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      <div className="info-banner"><ShieldCheck size={18} /><div><b>Explicit approval gate.</b> Approving a model promotion promotes the candidate and retires the previous active model, which stays available for rollback. Pending approvals expire automatically after their expiry time.</div></div>
      <div className="filter-tabs">
        {[['pending', 'Pending'], ['approved', 'Approved'], ['rejected', 'Rejected'], ['expired', 'Expired'], ['', 'All']].map(([value, label]) => (
          <button key={value || 'all'} className={status === value ? 'active' : ''} onClick={() => { setStatus(value); load(value) }}>{label}</button>
        ))}
      </div>
      {loading && approvals.length === 0 ? <Spinner label="Loading approvals…" /> : approvals.length === 0 ? (
        <Card><EmptyState title={status === 'pending' ? 'No pending approvals' : 'No approvals in this view'}>Promotion requests are created automatically when candidate training finishes. Improvement and tool requests appear here too.</EmptyState></Card>
      ) : approvals.map((a) => <ApprovalCard key={a.id} approval={a} onDecided={onDecided} admin />)}
    </div>
  )
}
