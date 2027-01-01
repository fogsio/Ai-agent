import { useEffect, useState, type FormEvent } from 'react'
import { Brain, History, Merge, Pencil, Plus, RefreshCw, Search, Tag, Trash2, X } from 'lucide-react'
import { api, errorMessage, fmtDate, fmtRelative } from '../api'
import { Badge, Card, EmptyState, Field, Notice, PageHeader, Spinner, Toggle } from '../components/ui'

const TYPES = ['semantic', 'preference', 'procedural', 'episodic', 'project', 'working']
const RETENTION = ['until_deleted', '30_days', '90_days', 'session']

export default function MemoryCenter() {
  const [memories, setMemories] = useState<any[]>([])
  const [enabled, setEnabled] = useState(true)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [query, setQuery] = useState('')
  const [typeFilter, setTypeFilter] = useState('')
  const [content, setContent] = useState('')
  const [newType, setNewType] = useState('semantic')
  const [newTags, setNewTags] = useState('')
  const [adding, setAdding] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editContent, setEditContent] = useState('')
  const [editTags, setEditTags] = useState('')
  const [editRetention, setEditRetention] = useState('until_deleted')
  const [versionsFor, setVersionsFor] = useState<string | null>(null)
  const [versions, setVersions] = useState<any[]>([])

  async function load(q = query, type = typeFilter) {
    setLoading(true); setError('')
    try {
      const params = new URLSearchParams()
      if (q.trim()) params.set('q', q.trim())
      if (type) params.set('memory_type', type)
      const data = await api(`/api/memories${params.toString() ? `?${params}` : ''}`)
      setMemories(data.memories || [])
      setEnabled(Boolean(data.memory_enabled))
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load('', '') }, [])

  async function addMemory(e: FormEvent) {
    e.preventDefault()
    if (!content.trim()) return
    setAdding(true); setError(''); setNotice('')
    try {
      const tags = newTags.split(',').map((t) => t.trim()).filter(Boolean)
      const data = await api('/api/memories', { method: 'POST', body: { content: content.trim(), memory_type: newType, tags } })
      setContent(''); setNewTags('')
      setNotice(data.created ? 'Memory saved to your private store.' : 'That memory already exists.')
      await load()
    } catch (err) { setError(errorMessage(err)) } finally { setAdding(false) }
  }

  async function remove(id: string) {
    if (!window.confirm('Delete this memory permanently? Its version history will be removed too.')) return
    try {
      await api(`/api/memories/${id}`, { method: 'DELETE' })
      if (versionsFor === id) { setVersionsFor(null); setVersions([]) }
      setNotice('Memory deleted. It can no longer be retrieved.')
      await load()
    } catch (err) { setError(errorMessage(err)) }
  }

  function startEdit(m: any) {
    setEditingId(m.id); setEditContent(m.content); setEditTags((m.tags || []).join(', ')); setEditRetention(m.retention_policy || 'until_deleted')
  }

  async function saveEdit(id: string) {
    setError('')
    try {
      await api(`/api/memories/${id}`, { method: 'PATCH', body: { content: editContent, tags: editTags.split(',').map((t) => t.trim()).filter(Boolean), retention_policy: editRetention } })
      setEditingId(null)
      setNotice('Memory updated. A new version was recorded.')
      await load()
    } catch (err) { setError(errorMessage(err)) }
  }

  async function toggleVersions(id: string) {
    if (versionsFor === id) { setVersionsFor(null); return }
    try {
      const data = await api(`/api/memories/${id}/versions`)
      setVersions(data.versions || []); setVersionsFor(id)
    } catch (err) { setError(errorMessage(err)) }
  }

  async function toggleMemory(next: boolean) {
    setError('')
    try {
      const data = await api('/api/users/me/preferences', { method: 'PATCH', body: { memory_enabled: next } })
      setEnabled(Boolean(data.user.preferences.memory_enabled))
      setNotice(next ? 'Personal memory is enabled.' : 'Personal memory is disabled. Retrieval and assistant writes are blocked.')
    } catch (err) { setError(errorMessage(err)) }
  }

  async function consolidate() {
    setError(''); setNotice('')
    try {
      const data = await api('/api/memories/consolidate', { method: 'POST' })
      setNotice(`Consolidation job queued (${data.job.id.slice(0, 8)}). A background worker will merge duplicates and retire expired records.`)
    } catch (err) { setError(errorMessage(err)) }
  }

  function onSearch(e: FormEvent) { e.preventDefault(); load(query, typeFilter) }

  return (
    <div>
      <PageHeader
        title="Memory Center"
        subtitle="Private, versioned memory owned by your account. Retrieval uses BM25 keyword ranking — no pretrained embedding model."
        actions={<>
          <button className="btn btn-ghost" onClick={() => load()}><RefreshCw size={15} /> Refresh</button>
          <button className="btn btn-outline" onClick={consolidate}><Merge size={15} /> Consolidate duplicates</button>
        </>}
      />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      <div className="memory-layout">
        <div className="memory-main">
          <Card>
            <div className="memory-toolbar">
              <form className="search-box grow" onSubmit={onSearch}>
                <Search size={15} />
                <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search your memories by keywords…" />
                <button className="btn btn-sm btn-outline" type="submit">Search</button>
              </form>
              <select className="input select-sm" value={typeFilter} onChange={(e) => { setTypeFilter(e.target.value); load(query, e.target.value) }}>
                <option value="">All types</option>
                {TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </div>
            <div className="memory-toggle-row">
              <div><b>Personal memory</b><span className="fine">When off, the assistant cannot retrieve or save personal memories. Existing records stay until you delete them.</span></div>
              <Toggle checked={enabled} onChange={toggleMemory} label="Personal memory" />
            </div>
          </Card>
          {loading && memories.length === 0 ? <Spinner label="Loading memories…" /> : memories.length === 0 ? (
            <Card><EmptyState title={query ? 'No matching memories' : 'No memories yet'}>Try broader keywords, add a memory on the right, or say “remember that …” in the AI Workspace.</EmptyState></Card>
          ) : memories.map((m) => (
            <Card key={m.id} className="memory-card">
              {editingId === m.id ? (
                <div className="form-stack">
                  <Field label="Content"><textarea className="input" rows={3} value={editContent} onChange={(e) => setEditContent(e.target.value)} /></Field>
                  <div className="form-row">
                    <Field label="Tags (comma separated)"><input className="input" value={editTags} onChange={(e) => setEditTags(e.target.value)} /></Field>
                    <Field label="Retention"><select className="input" value={editRetention} onChange={(e) => setEditRetention(e.target.value)}>{RETENTION.map((r) => <option key={r} value={r}>{r.replace(/_/g, ' ')}</option>)}</select></Field>
                  </div>
                  <div className="row-actions"><button className="btn btn-primary btn-sm" onClick={() => saveEdit(m.id)}>Save changes</button><button className="btn btn-ghost btn-sm" onClick={() => setEditingId(null)}>Cancel</button></div>
                </div>
              ) : (
                <>
                  <div className="memory-card-head">
                    <div className="memory-badges"><Badge tone="violet">{m.memory_type}</Badge><Badge tone="info">{m.verification_status.replace(/_/g, ' ')}</Badge><Badge tone="neutral">v{m.version}</Badge></div>
                    <div className="row-actions">
                      <button className="btn btn-ghost btn-xs" onClick={() => toggleVersions(m.id)}><History size={13} /> {versionsFor === m.id ? 'Hide history' : 'History'}</button>
                      <button className="btn btn-ghost btn-xs" onClick={() => startEdit(m)}><Pencil size={13} /> Edit</button>
                      <button className="btn btn-ghost btn-xs danger" onClick={() => remove(m.id)}><Trash2 size={13} /> Delete</button>
                    </div>
                  </div>
                  <p className="memory-content">{m.content}</p>
                  <div className="memory-meta">
                    <span>source: {m.source}</span><span>confidence: {Math.round((m.confidence || 0) * 100)}%</span><span>retention: {(m.retention_policy || '').replace(/_/g, ' ')}</span>
                    {m.expires_at && <span>expires: {fmtDate(m.expires_at)}</span>}<span>updated {fmtRelative(m.updated_at)}</span>
                    {(m.tags || []).map((t: string) => <span key={t} className="tag"><Tag size={11} />{t}</span>)}
                  </div>
                  {versionsFor === m.id && (
                    <div className="version-list">
                      {versions.length === 0 && <span className="fine">No version rows.</span>}
                      {versions.map((v) => <div key={v.version} className="version-row"><Badge tone="neutral">v{v.version}</Badge><span>{v.content}</span><small>{v.change_reason} · {fmtDate(v.changed_at)}</small></div>)}
                    </div>
                  )}
                </>
              )}
            </Card>
          ))}
        </div>
        <aside className="memory-side">
          <Card title="Add a private memory">
            <form onSubmit={addMemory} className="form-stack">
              <Field label="What should the assistant remember?" hint="Only your account can retrieve this. Avoid storing passwords or secrets."><textarea className="input" rows={4} required maxLength={4000} value={content} onChange={(e) => setContent(e.target.value)} placeholder="e.g. The Atlas release review is on Friday." /></Field>
              <div className="form-row">
                <Field label="Type"><select className="input" value={newType} onChange={(e) => setNewType(e.target.value)}>{TYPES.map((t) => <option key={t} value={t}>{t}</option>)}</select></Field>
                <Field label="Tags"><input className="input" value={newTags} onChange={(e) => setNewTags(e.target.value)} placeholder="project, preference" /></Field>
              </div>
              <button className="btn btn-primary btn-block" disabled={adding}><Plus size={16} /> {adding ? 'Saving…' : 'Save memory'}</button>
            </form>
          </Card>
          <Card title="How memory works">
            <ul className="info-list">
              <li><Brain size={14} /> <span><b>Private scope.</b> Retrieval filters by your user ID in the backend. Other accounts cannot search or edit it.</span></li>
              <li><Search size={14} /> <span><b>BM25 ranking.</b> Keyword relevance over decrypted records, with no external embeddings.</span></li>
              <li><History size={14} /> <span><b>Versioned edits.</b> Each content change adds a row to memory version history.</span></li>
              <li><Merge size={14} /> <span><b>Consolidation.</b> A background job merges normalized duplicates and retires expired records.</span></li>
            </ul>
          </Card>
        </aside>
      </div>
    </div>
  )
}
