import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  AlertTriangle, Brain, Check, ChevronDown, ChevronUp, Globe, MessageSquarePlus, Pencil, Plus,
  Search, Send, Sparkles, ThumbsDown, ThumbsUp, Trash2, Wrench, X,
} from 'lucide-react'
import { api, errorMessage, fmtRelative } from '../api'
import { Badge, Card, EmptyState, Notice, Spinner, StatusBadge } from '../components/ui'

const markdownComponents = {
  a: ({ href, children }: any) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>,
}

function PlanView({ details }: { details: any }) {
  const plan = details?.plan
  if (!plan) return null
  return (
    <div className="inspector-section">
      <h4>Structured plan</h4>
      <ol className="plan-list">
        {(plan.steps || []).map((step: any, i: number) => (
          <li key={i}>
            <span className="plan-index">{step.step ?? i + 1}</span>
            <div><b>{String(step.action || '').replace(/_/g, ' ')}</b>{step.tool && <Badge tone="info">{step.tool}</Badge>}{step.result && <small>{String(step.result)}</small>}</div>
          </li>
        ))}
      </ol>
    </div>
  )
}

function Inspector({ message, onClose }: { message: any | null; onClose: () => void }) {
  if (!message) {
    return (
      <div className="inspector-empty">
        <Sparkles size={24} />
        <h4>Reasoning inspector</h4>
        <p>Select an assistant answer to see its plan, tool permissions, retrieved memory and confidence. Deterministic tools and neural pattern completion are always labeled separately.</p>
      </div>
    )
  }
  const d = message.details || {}
  return (
    <div className="inspector">
      <div className="inspector-head"><h3>Reasoning trace</h3><button className="icon-btn" onClick={onClose} aria-label="Close inspector"><X size={16} /></button></div>
      <div className="inspector-badges">
        <Badge tone="info">{d.reasoning_type || 'symbolic'}</Badge>
        <Badge tone="violet">{d.intent || 'conversation'}</Badge>
        <StatusBadge status={d.status} />
      </div>
      <dl className="kv compact">
        <div><dt>Answer style</dt><dd>{d.style || 'concise'}</dd></div>
        <div><dt>Confidence</dt><dd>{typeof d.confidence === 'number' ? d.confidence.toFixed(2) : '—'}</dd></div>
        <div><dt>Tool</dt><dd>{d.tool || 'none'}</dd></div>
        <div><dt>Model version</dt><dd>{message.model_version || '—'}</dd></div>
        {d.task_id && <div><dt>Task</dt><dd><Link className="link" to="/app/tasks">Open task</Link></dd></div>}
      </dl>
      {d.approval_id && (
        <Notice tone="warn">This action waits for approval. <Link className="link" to="/app/approvals">Open Approval Center</Link></Notice>
      )}
      <PlanView details={d} />
      <div className="inspector-section">
        <h4><Brain size={14} /> Private memory used ({d.memory_used?.length || 0})</h4>
        {d.memory_used?.length ? d.memory_used.map((m: any) => <div key={m.id} className="evidence-item"><span>{m.content}</span><small>BM25 {m.score}</small></div>) : <p className="fine">No matching private memory for this goal.</p>}
      </div>
      <div className="inspector-section">
        <h4>Approved knowledge used ({d.knowledge_used?.length || 0})</h4>
        {d.knowledge_used?.length ? d.knowledge_used.map((k: any) => <div key={k.id} className="evidence-item"><span>{k.content}</span><small>score {k.score}</small></div>) : <p className="fine">No matching knowledge record.</p>}
      </div>
      {d.tool_result && (
        <div className="inspector-section">
          <h4><Wrench size={14} /> Deterministic tool result</h4>
          <pre className="code-block">{JSON.stringify(d.tool_result, null, 2)}</pre>
        </div>
      )}
      {d.neural_completion && (
        <div className="inspector-section">
          <h4><Sparkles size={14} /> Local neural continuation</h4>
          <pre className="code-block neural">{d.neural_completion.completion || '(empty)'}</pre>
          <p className="fine">Generated only from this project's trained weights. This is pattern completion and may be wrong.</p>
        </div>
      )}
      {d.cloud_ai && !d.cloud_ai.attempted && (
        <div className="inspector-section">
          <h4><Globe size={14} /> Cloud AI</h4>
          <p>{d.cloud_ai.provider_label || d.cloud_ai.provider} · <code>{d.cloud_ai.model}</code> · web search {d.cloud_ai.web_search ? 'on' : 'off'}{d.cloud_ai.web_search_used ? ' (used for this answer)' : ''}</p>
          {d.cloud_ai.sources?.length ? (
            <div className="source-list">
              {d.cloud_ai.sources.map((s: any) => <a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer">{s.title || s.url}</a>)}
            </div>
          ) : <p className="fine">No cited web sources in this answer.</p>}
          {d.cloud_ai.latency_ms != null && <p className="fine">Response time: {(d.cloud_ai.latency_ms / 1000).toFixed(2)} s{d.cloud_ai.usage?.total_tokens ? ` · ${d.cloud_ai.usage.total_tokens} tokens` : ''}</p>}
        </div>
      )}
      {d.cloud_ai?.attempted && d.cloud_ai?.error && (
        <Notice tone="warn">Cloud AI could not answer, so the local engine answered instead. {d.cloud_ai.error}</Notice>
      )}
      {d.neural_note && <Notice tone="info">{d.neural_note}</Notice>}
      <details className="raw-details"><summary>Raw metadata</summary><pre className="code-block">{JSON.stringify(d, null, 2)}</pre></details>
    </div>
  )
}

export default function Workspace() {
  const [params, setParams] = useSearchParams()
  const activeId = params.get('c')
  const [convs, setConvs] = useState<any[]>([])
  const [messages, setMessages] = useState<any[]>([])
  const [input, setInput] = useState('')
  const [query, setQuery] = useState('')
  const [sending, setSending] = useState(false)
  const [loadingMsgs, setLoadingMsgs] = useState(false)
  const [selected, setSelected] = useState<any | null>(null)
  const [error, setError] = useState('')
  const [feedbackFor, setFeedbackFor] = useState<string | null>(null)
  const [score, setScore] = useState<1 | -1>(1)
  const [correction, setCorrection] = useState('')
  const [comment, setComment] = useState('')
  const [fbBusy, setFbBusy] = useState(false)
  const [fbResults, setFbResults] = useState<Record<string, any>>({})
  const [fbOpen, setFbOpen] = useState<Record<string, boolean>>({})
  const [showConvs, setShowConvs] = useState(false)
  const [cloud, setCloud] = useState<any | null>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const textRef = useRef<HTMLTextAreaElement>(null)

  const loadConvs = useCallback(async (q = query) => {
    try {
      const data = await api(`/api/conversations${q ? `?q=${encodeURIComponent(q)}` : ''}`)
      setConvs(data.conversations || [])
    } catch (err) { setError(errorMessage(err)) }
  }, [query])

  const loadMessages = useCallback(async (id: string) => {
    setLoadingMsgs(true); setError(''); setSelected(null)
    try {
      const data = await api(`/api/conversations/${id}`)
      setMessages(data.messages || [])
      const lastAssistant = [...(data.messages || [])].reverse().find((m: any) => m.role === 'assistant')
      setSelected(lastAssistant || null)
    } catch (err) { setError(errorMessage(err)); setMessages([]) }
    finally { setLoadingMsgs(false) }
  }, [])

  useEffect(() => { loadConvs('') }, [])
  useEffect(() => { api('/api/meta/policy').then((d) => setCloud(d?.intelligence?.cloud_ai || null)).catch(() => setCloud(null)) }, [])
  useEffect(() => { if (activeId) loadMessages(activeId); else { setMessages([]); setSelected(null) } }, [activeId, loadMessages])
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: 'smooth' }) }, [messages, sending])

  async function newConversation() {
    setError('')
    try {
      const data = await api('/api/conversations', { method: 'POST', body: {} })
      await loadConvs('')
      setParams({ c: data.conversation.id })
      setShowConvs(false)
      window.setTimeout(() => textRef.current?.focus(), 50)
    } catch (err) { setError(errorMessage(err)) }
  }

  async function renameConversation(conv: any) {
    const title = window.prompt('Rename conversation', conv.title)
    if (!title || !title.trim() || title === conv.title) return
    try {
      await api(`/api/conversations/${conv.id}`, { method: 'PATCH', body: { title: title.trim() } })
      await loadConvs(query)
    } catch (err) { setError(errorMessage(err)) }
  }

  async function deleteConversation(conv: any) {
    if (!window.confirm(`Delete “${conv.title}”? Its messages and eligible learning records will be removed.`)) return
    try {
      await api(`/api/conversations/${conv.id}`, { method: 'DELETE' })
      if (activeId === conv.id) setParams({})
      await loadConvs(query)
    } catch (err) { setError(errorMessage(err)) }
  }

  async function searchConversations() { await loadConvs(query) }

  async function send() {
    const content = input.trim()
    if (!content || sending) return
    setError(''); setSending(true)
    let cid = activeId
    try {
      if (!cid) {
        const created = await api('/api/conversations', { method: 'POST', body: {} })
        cid = created.conversation.id
        setParams({ c: cid as string })
        setMessages([])
      }
      setInput('')
      const data = await api(`/api/conversations/${cid}/messages`, { method: 'POST', body: { content } })
      setMessages((prev) => [...prev, data.user_message, data.assistant_message])
      setSelected(data.assistant_message)
      await loadConvs('')
      setQuery('')
    } catch (err) {
      setError(errorMessage(err))
      setInput(content)
    } finally { setSending(false) }
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() }
  }

  function openFeedback(message: any, initialScore: 1 | -1) {
    if (feedbackFor === message.id) { setFeedbackFor(null); return }
    setFeedbackFor(message.id); setScore(initialScore); setCorrection(''); setComment('')
  }

  async function submitFeedback(message: any) {
    if (!activeId) return
    setFbBusy(true); setError('')
    try {
      const data = await api(`/api/conversations/${activeId}/feedback`, {
        method: 'POST',
        body: { message_id: message.id, score, correction: correction.trim() || null, comment: comment.trim() || null },
      })
      setFbResults((prev) => ({ ...prev, [message.id]: data }))
      setFbOpen((prev) => ({ ...prev, [message.id]: true }))
      setFeedbackFor(null); setCorrection(''); setComment('')
    } catch (err) { setError(errorMessage(err)) }
    finally { setFbBusy(false) }
  }

  const activeConv = convs.find((c) => c.id === activeId)
  const cloudOn = Boolean(cloud?.enabled)
  const suggestions = [
    'calculate 12 + 7 * 3', 'analyze numbers: 4, 8, 15, 16, 23, 42', 'remember that my project is Atlas',
    'search my memories about project', 'write file notes.txt with content Weekly review notes',
    'make a report: Weekly review; Tools completed; Memory updated', 'read notes.txt',
    ...(cloudOn ? ['Explain how a neural network learns, in simple terms'] : []),
    ...(cloudOn && cloud?.web_search ? ["Search the web for today's top technology news"] : []),
  ]

  return (
    <div className="workspace-page">
      <div className="workspace-top">
        <div>
          <h1>AI Workspace</h1>
          <p className="muted">Submit goals, review the structured plan, approve side effects and give feedback. Every answer is labeled by how it was produced.</p>
        </div>
        <button className="btn btn-outline mobile-conv-toggle" onClick={() => setShowConvs((v) => !v)}><MessageSquarePlus size={16} /> Conversations</button>
      </div>
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      <div className="workspace-grid">
        <aside className={`conv-pane ${showConvs ? 'show' : ''}`}>
          <button className="btn btn-primary btn-block" onClick={newConversation}><Plus size={17} /> New conversation</button>
          <div className="search-box"><Search size={15} /><input value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') searchConversations() }} placeholder="Search messages…" /><button className="icon-btn" onClick={searchConversations} aria-label="Search"><Search size={14} /></button></div>
          <div className="conv-list">
            {convs.length === 0 && <p className="fine pad">No conversations yet. Start one above.</p>}
            {convs.map((c) => (
              <div key={c.id} className={`conv-item ${c.id === activeId ? 'active' : ''}`}>
                <button className="conv-main" onClick={() => { setParams({ c: c.id }); setShowConvs(false) }}>
                  <b>{c.title}</b>
                  <small>{c.preview ? c.preview.slice(0, 70) : 'No messages yet'} · {fmtRelative(c.updated_at)}</small>
                </button>
                <div className="conv-actions">
                  <button className="icon-btn" title="Rename" onClick={() => renameConversation(c)}><Pencil size={13} /></button>
                  <button className="icon-btn danger" title="Delete" onClick={() => deleteConversation(c)}><Trash2 size={13} /></button>
                </div>
              </div>
            ))}
          </div>
        </aside>

        <section className="chat-pane card">
          <div className="chat-head">
            <div><b>{activeConv?.title || 'New conversation'}</b><small>{activeId ? 'Private to your account · encrypted at rest' : 'Type a goal below to start'}</small></div>
            <span className="chat-head-badges">
              {cloud && (cloudOn
                ? <Badge tone="info"><Globe size={12} /> Cloud AI · {cloud.model}{cloud.web_search ? ' · web search' : ''}</Badge>
                : <Badge tone="neutral">Local engine</Badge>)}
              {activeConv?.learning_consent ? <Badge tone="good">learning consent saved</Badge> : <Badge tone="neutral">learning consent not granted</Badge>}
            </span>
          </div>
          <div className="chat-scroll" ref={scrollRef}>
            {!activeId && messages.length === 0 && (
              <div className="chat-empty">
                <div className="chat-empty-icon"><Sparkles size={28} /></div>
                <h2>What should we work on?</h2>
                <p>{cloudOn
                  ? `Connected to ${cloud.provider_label} — model ${cloud.model}${cloud.web_search ? ' with internet search' : ''}. Deterministic tools still handle arithmetic, files, memory and reports. Open-ended chat sent to the provider leaves this server.`
                  : 'This is a hybrid assistant: deterministic tools, isolated memory retrieval and a small from-scratch neural model. No external AI service is active. An administrator can connect a Cloud AI provider in Admin > System for general chat and internet search.'}</p>
                <div className="suggestion-grid">
                  {suggestions.map((s) => (
                    <button key={s} className="suggestion" onClick={() => { setInput(s); textRef.current?.focus() }}>{s}</button>
                  ))}
                </div>
              </div>
            )}
            {loadingMsgs && <Spinner label="Loading conversation…" />}
            {messages.map((m) => {
              const d = m.details || {}
              const fb = fbResults[m.id]
              return (
                <div key={m.id} className={`msg-row ${m.role}`}>
                  <div className={`msg-avatar ${m.role}`}>{m.role === 'user' ? 'You' : <Sparkles size={15} />}</div>
                  <div className="msg-body">
                    <div className="msg-meta">
                      <b>{m.role === 'user' ? 'You' : 'Self-Evolving AI'}</b>
                      <span>{fmtRelative(m.created_at)}</span>
                      {m.role === 'assistant' && d.reasoning_type && <Badge tone={d.tool ? 'info' : 'violet'}>{d.tool ? `tool · ${d.tool}` : d.reasoning_type.replace(/_/g, ' ')}</Badge>}
                      {m.role === 'assistant' && d.cloud_ai && !d.cloud_ai.attempted && <Badge tone="info">cloud · {d.cloud_ai.provider}{d.cloud_ai.web_search ? ' + web' : ''}</Badge>}
                      {m.role === 'assistant' && d.status === 'awaiting_approval' && <Badge tone="warn">approval needed</Badge>}
                    </div>
                    <div className={`msg-bubble ${m.role} ${m.role === 'assistant' ? 'markdown' : ''}`}>
                      {m.role === 'assistant'
                        ? <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{m.content}</ReactMarkdown>
                        : m.content}
                    </div>
                    {m.role === 'assistant' && d.cloud_ai?.sources?.length > 0 && (
                      <div className="source-list">
                        <span className="source-label"><Globe size={13} /> Sources</span>
                        {d.cloud_ai.sources.map((s: any) => <a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer">{s.title || s.url}</a>)}
                      </div>
                    )}
                    {m.role === 'assistant' && (
                      <div className="msg-actions">
                        <button className={`btn btn-ghost btn-xs ${selected?.id === m.id ? 'active' : ''}`} onClick={() => setSelected(m)}><Sparkles size={14} /> {selected?.id === m.id ? 'Showing trace' : 'View reasoning'}</button>
                        <button className="btn btn-ghost btn-xs" onClick={() => openFeedback(m, 1)}><ThumbsUp size={14} /> Helpful</button>
                        <button className="btn btn-ghost btn-xs" onClick={() => openFeedback(m, -1)}><ThumbsDown size={14} /> Needs work</button>
                        {d.approval_id && <Link className="btn btn-outline btn-xs" to="/app/approvals"><AlertTriangle size={14} /> Review approval</Link>}
                        {fb && <span className="fb-saved"><Check size={13} /> Feedback saved · {fb.learning_record_id ? 'learning record stored' : 'no learning record (consent off)'}</span>}
                      </div>
                    )}
                    {feedbackFor === m.id && (
                      <div className="feedback-box">
                        <div className="feedback-head"><b>{score > 0 ? 'What worked well?' : 'What should change?'}</b><span className="fine">{score < 0 ? 'A correction is saved as private procedural memory and, with consent, as a learning record.' : 'Positive feedback reinforces the current answer style.'}</span></div>
                        <div className="segmented">
                          <button className={score === 1 ? 'on' : ''} onClick={() => setScore(1)}><ThumbsUp size={14} /> Helpful</button>
                          <button className={score === -1 ? 'on' : ''} onClick={() => setScore(-1)}><ThumbsDown size={14} /> Needs work</button>
                        </div>
                        <textarea className="input" rows={2} value={correction} onChange={(e) => setCorrection(e.target.value)} placeholder={score < 0 ? 'Correction or expected answer (optional)' : 'Correction (optional)'} />
                        <input className="input" value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Short comment (optional)" />
                        <div className="feedback-actions">
                          <button className="btn btn-primary btn-sm" disabled={fbBusy} onClick={() => submitFeedback(m)}>{fbBusy ? 'Saving…' : 'Submit feedback'}</button>
                          <button className="btn btn-ghost btn-sm" onClick={() => setFeedbackFor(null)}>Cancel</button>
                        </div>
                      </div>
                    )}
                    {fb && fbOpen[m.id] && fb.style_stats?.length > 0 && (
                      <button className="fb-trace-toggle" onClick={() => setFbOpen((p) => ({ ...p, [m.id]: false }))}><ChevronUp size={13} /> Hide style learning update</button>
                    )}
                    {fb && fbOpen[m.id] && fb.style_stats?.length > 0 && (
                      <div className="fb-trace">
                        {fb.style_stats.map((st: any) => <span key={st.strategy}>{st.strategy}: {Math.round(st.mean_success * 100)}% success ({st.trials} trials)</span>)}
                      </div>
                    )}
                  </div>
                </div>
              )
            })}
            {sending && (
              <div className="msg-row assistant"><div className="msg-avatar assistant"><Sparkles size={15} /></div><div className="msg-body"><div className="msg-bubble assistant typing"><span /><span /><span /></div><small className="muted">{cloudOn ? `Thinking with ${cloud.provider_label}${cloud.web_search ? ' and searching the web when needed' : ''}…` : 'Interpreting goal, checking memory and permissions…'}</small></div></div>
            )}
          </div>
          <div className="composer">
            <textarea ref={textRef} className="composer-input" rows={2} value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKeyDown} placeholder="Ask a question or submit a goal…  (Enter to send, Shift+Enter for a new line)" maxLength={8000} />
            <button className="btn btn-primary send-btn" onClick={send} disabled={sending || !input.trim()}><Send size={16} /> {sending ? 'Working…' : 'Send'}</button>
          </div>
          <div className="composer-hint"><span>{cloudOn ? `Cloud AI: ${cloud.provider_label} · ${cloud.model}${cloud.web_search ? ' · internet search on' : ''}. Prompts go to the configured provider when no local tool matches.` : 'Local engine: deterministic tools and a small neural model. No external AI service is active.'}</span><span>{input.length}/8000</span></div>
        </section>

        <aside className="inspector-pane card">
          <Inspector message={selected} onClose={() => setSelected(null)} />
        </aside>
      </div>
    </div>
  )
}
