import { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, Code2, Play, RefreshCw, ShieldCheck, Wrench, XCircle } from 'lucide-react'
import { api, errorMessage } from '../api'
import { Badge, Card, EmptyState, Notice, PageHeader, Spinner, Toggle } from '../components/ui'

const SAMPLE_ARGS: Record<string, any> = {
  calculator: { expression: '12 + 7 * 3' },
  data_analyze: { numbers: [4, 8, 15, 16, 23, 42] },
  memory_write: { content: 'My demo project is called Atlas.' },
  memory_search: { query: 'project' },
  knowledge_search: { query: 'learning consent' },
  file_read: { path: 'notes.txt' },
  document_inspect: { path: 'notes.txt' },
  file_write: { path: 'demo.txt', content: 'Hello from the tool tester.' },
  report_generate: { title: 'Tool report', sections: ['First point', 'Second point'] },
  schedule_task: { goal: 'Review the weekly summary', note: 'Created from the tool tester' },
}

export default function Tools() {
  const [tools, setTools] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [argsFor, setArgsFor] = useState<string | null>(null)
  const [argsText, setArgsText] = useState('')
  const [running, setRunning] = useState(false)
  const [result, setResult] = useState<any | null>(null)

  async function load() {
    setLoading(true); setError('')
    try { setTools((await api('/api/tools')).tools || []) }
    catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  async function toggle(tool: any, enabled: boolean) {
    setError(''); setNotice('')
    try {
      await api(`/api/tools/${tool.name}/preference`, { method: 'POST', body: { enabled } })
      setTools((prev) => prev.map((t) => t.name === tool.name ? { ...t, user_enabled: enabled, allowed: enabled && t.enabled && Boolean(t.permission_checks && Object.values(t.permission_checks).every(Boolean)) } : t))
      setNotice(`${tool.name} ${enabled ? 'enabled' : 'disabled'} for your account.`)
      load()
    } catch (err) { setError(errorMessage(err)) }
  }

  function openTester(tool: any) {
    if (argsFor === tool.name) { setArgsFor(null); return }
    setArgsFor(tool.name); setArgsText(JSON.stringify(SAMPLE_ARGS[tool.name] || {}, null, 2)); setResult(null)
  }

  async function runTool(tool: any) {
    setError(''); setNotice(''); setResult(null)
    let parsed: any
    try { parsed = JSON.parse(argsText) } catch { setError('Arguments must be valid JSON.'); return }
    setRunning(true)
    try {
      const data = await api('/api/tools/execute', { method: 'POST', body: { tool: tool.name, arguments: parsed } })
      setResult(data)
      setNotice(data.status === 'awaiting_approval' ? 'The tool needs approval. Open the Approval Center to review it.' : data.status === 'completed' ? 'Tool call completed through the permission layer.' : 'The tool call failed. See details below.')
    } catch (err) { setError(errorMessage(err)) } finally { setRunning(false); load() }
  }

  return (
    <div>
      <PageHeader
        title="Tool Manager"
        subtitle="Inspect every registered tool, its permissions, risk, limits and side effects. Disable a tool for yourself, or test it through the same execution layer the assistant uses."
        actions={<button className="btn btn-ghost" onClick={load}><RefreshCw size={15} /> Refresh</button>}
      />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      <div className="info-banner"><ShieldCheck size={18} /><div><b>Central enforcement.</b> Every call passes through the permission layer: global administrator switch, your personal preference, required permissions, system controls, autonomy level and approval requirements. No shell tool exists.</div></div>
      {loading && tools.length === 0 ? <Spinner label="Loading tools…" /> : tools.length === 0 ? <Card><EmptyState title="No tools registered" /></Card> : (
        <div className="tool-grid">
          {tools.map((tool) => {
            const permsOk = Object.values(tool.permission_checks || {}).every(Boolean)
            return (
              <Card key={tool.name} className="tool-card">
                <div className="tool-head">
                  <div className="tool-title"><span className="tool-icon"><Wrench size={18} /></span><div><h3>{tool.name} <small>v{tool.version}</small></h3><p>{tool.description}</p></div></div>
                  <Toggle checked={Boolean(tool.user_enabled)} onChange={(v) => toggle(tool, v)} label={`${tool.name} enabled`} />
                </div>
                <div className="tool-badges">
                  <Badge tone={tool.risk === 'high' ? 'bad' : tool.risk === 'medium' ? 'warn' : 'good'}>{tool.risk} risk</Badge>
                  {tool.requires_approval ? <Badge tone="warn"><AlertTriangle size={12} /> approval unless bounded</Badge> : <Badge tone="good">no approval for low risk</Badge>}
                  {tool.enabled ? <Badge tone="good">global: enabled</Badge> : <Badge tone="bad">global: disabled by admin</Badge>}
                  {tool.allowed ? <Badge tone="good"><CheckCircle2 size={12} /> allowed</Badge> : <Badge tone="bad"><XCircle size={12} /> blocked</Badge>}
                </div>
                {tool.blocked_reason && <Notice tone="warn">{tool.blocked_reason}</Notice>}
                <div className="tool-facts">
                  <div><span className="stat-label">Required permissions</span><div className="chip-row">{(tool.required_permissions || []).map((p: string) => <code key={p} className={`perm-chip ${tool.permission_checks?.[p] ? 'ok' : 'denied'}`}>{p}</code>)}</div></div>
                  <div><span className="stat-label">Side effects</span><p>{tool.side_effects}</p></div>
                  <div className="tool-facts-row">
                    <div><span className="stat-label">Timeout</span><b>{tool.timeout_seconds}s</b></div>
                    <div><span className="stat-label">Resource limits</span><code className="small-code">{JSON.stringify(tool.resource_limits)}</code></div>
                  </div>
                </div>
                <details className="raw-details"><summary><Code2 size={13} /> Input & output schema</summary><pre className="code-block compact">{JSON.stringify({ input: tool.input_schema, output: tool.output_schema, implementation: tool.implementation }, null, 2)}</pre></details>
                <div className="row-actions">
                  <button className="btn btn-outline btn-sm" onClick={() => openTester(tool)}><Play size={14} /> {argsFor === tool.name ? 'Close tester' : 'Test tool'}</button>
                </div>
                {argsFor === tool.name && (
                  <div className="tool-tester">
                    <span className="stat-label">Arguments (JSON)</span>
                    <textarea className="input code-input" rows={4} value={argsText} onChange={(e) => setArgsText(e.target.value)} />
                    <button className="btn btn-primary btn-sm" disabled={running || !tool.allowed} onClick={() => runTool(tool)}><Play size={14} /> {running ? 'Running…' : 'Run through permission layer'}</button>
                    {!tool.allowed && <span className="fine">Enable the tool and resolve permissions before testing.</span>}
                    {result && <div className="tool-result"><span className="stat-label">Result · {result.status}</span><pre className="code-block compact">{JSON.stringify(result.result ?? result, null, 2)}</pre>{result.status === 'awaiting_approval' && <a className="link small" href="/app/approvals">Open Approval Center →</a>}</div>}
                  </div>
                )}
              </Card>
            )
          })}
        </div>
      )}
    </div>
  )
}
