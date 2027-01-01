import { useEffect, useState, type FormEvent } from 'react'
import { CheckCircle2, Code2, FlaskConical, History, Play, Plus, RefreshCw, RotateCcw, ShieldCheck, Workflow, XCircle } from 'lucide-react'
import { api, errorMessage, fmtDate } from '../api'
import { useAuth } from '../auth'
import { Badge, Card, EmptyState, Field, Notice, PageHeader, Spinner, StatusBadge } from '../components/ui'

const TOOL_TEMPLATES: Record<string, { label: string; definition: string; test_input: string; expect: string }> = {
  calculator: { label: 'Calculator expression', definition: JSON.stringify({ workflow: [{ tool: 'calculator', arguments: { expression: '$input' } }] }, null, 2), test_input: '10 + 5', expect: '{"result": 15}' },
  data_analyze: { label: 'Number summary', definition: JSON.stringify({ workflow: [{ tool: 'data_analyze', arguments: { numbers: '$input' } }] }, null, 2), test_input: '[1, 2, 3, 4]', expect: '{"count": 4, "mean": 2.5}' },
  report_generate: { label: 'Report builder', definition: JSON.stringify({ workflow: [{ tool: 'report_generate', arguments: { title: '$title', sections: '$sections' } }] }, null, 2), test_input: '{"title": "Demo report", "sections": ["First point"]}', expect: '{"title": "Demo report", "section_count": 1}' },
}

function parseLoose(text: string): any {
  try { return JSON.parse(text) } catch { return text }
}

export default function Skills() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const [skills, setSkills] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [expanded, setExpanded] = useState<string | null>(null)
  const [runInputs, setRunInputs] = useState<Record<string, string>>({})
  const [runResults, setRunResults] = useState<Record<string, any>>({})
  const [busyId, setBusyId] = useState<string | null>(null)
  const [showCreate, setShowCreate] = useState(false)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [trigger, setTrigger] = useState('')
  const [templateKey, setTemplateKey] = useState('calculator')
  const [definitionText, setDefinitionText] = useState(TOOL_TEMPLATES.calculator.definition)
  const [testInput, setTestInput] = useState(TOOL_TEMPLATES.calculator.test_input)
  const [expectText, setExpectText] = useState(TOOL_TEMPLATES.calculator.expect)
  const [creating, setCreating] = useState(false)
  const [versionFor, setVersionFor] = useState<string | null>(null)
  const [vDefinition, setVDefinition] = useState('')
  const [vCases, setVCases] = useState('')
  const [vInput, setVInput] = useState('')
  const [vExpect, setVExpect] = useState('')
  const [addVersionFor, setAddVersionFor] = useState<string | null>(null)

  async function load() {
    setLoading(true); setError('')
    try { setSkills((await api('/api/skills')).skills || []) }
    catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  function applyTemplate(key: string) {
    setTemplateKey(key)
    const tpl = TOOL_TEMPLATES[key]
    setDefinitionText(tpl.definition); setTestInput(tpl.test_input); setExpectText(tpl.expect)
  }

  async function createSkill(e: FormEvent) {
    e.preventDefault(); setError(''); setNotice('')
    let definition: any, expected: any
    try { definition = JSON.parse(definitionText) } catch { setError('Workflow definition must be valid JSON.'); return }
    try { expected = JSON.parse(expectText) } catch { setError('Expected output must be valid JSON.'); return }
    if (trigger.trim()) definition = { ...definition, triggers: [trigger.trim().toLowerCase()] }
    setCreating(true)
    try {
      const data = await api('/api/skills', { method: 'POST', body: { name, description, definition, test_cases: [{ input: parseLoose(testInput), expect: expected }] } })
      setNotice(`Skill “${data.skill.name}” created as a draft. Run its tests, then activate it.`)
      setName(''); setDescription(''); setTrigger(''); setShowCreate(false)
      await load(); setExpanded(data.skill.id)
    } catch (err) { setError(errorMessage(err)) } finally { setCreating(false) }
  }

  async function action(skill: any, actionName: 'test' | 'activate' | 'disable' | 'rollback', extra: any = {}) {
    setBusyId(skill.id); setError(''); setNotice('')
    try {
      const data = await api(`/api/skills/${skill.id}/${actionName}`, { method: 'POST', body: extra })
      if (actionName === 'test') {
        const r = data.test_results
        setNotice(r.status === 'passed' ? `All ${r.total} test case(s) passed for ${skill.name}.` : `Tests failed (${r.passed}/${r.total} passed). Inspect case details.`)
      } else if (actionName === 'activate') setNotice(`${skill.name} is now active at version ${data.skill.current_version}.`)
      else if (actionName === 'disable') setNotice(`${skill.name} disabled.`)
      else setNotice(`${skill.name} rolled back to version ${data.skill.current_version}.`)
      await load()
    } catch (err) { setError(errorMessage(err)) } finally { setBusyId(null) }
  }

  async function execute(skill: any, version?: number) {
    setBusyId(skill.id); setError(''); setNotice('')
    try {
      const input = parseLoose(runInputs[skill.id] ?? '')
      const data = await api(`/api/skills/${skill.id}/execute`, { method: 'POST', body: { input, version: version ?? null } })
      setRunResults((prev) => ({ ...prev, [skill.id]: data }))
    } catch (err) { setError(errorMessage(err)) } finally { setBusyId(null) }
  }

  async function addVersion(skill: any) {
    setError(''); setNotice('')
    let definition: any, expected: any
    try { definition = JSON.parse(vDefinition) } catch { setError('Definition must be valid JSON.'); return }
    try { expected = JSON.parse(vExpect) } catch { setError('Expected output must be valid JSON.'); return }
    try {
      await api(`/api/skills/${skill.id}/versions`, { method: 'POST', body: { definition, test_cases: [{ input: parseLoose(vInput), expect: expected }] } })
      setAddVersionFor(null)
      setNotice('New skill version created. Test it, then activate it.')
      await load()
    } catch (err) { setError(errorMessage(err)) }
  }

  function openAddVersion(skill: any) {
    const current = skill.versions.find((v: any) => v.version === skill.current_version) || skill.versions[0]
    setAddVersionFor(skill.id)
    setVDefinition(JSON.stringify(current?.definition || {}, null, 2))
    setVInput(JSON.stringify(current?.test_cases?.[0]?.input ?? '', null, 0) === '""' ? '' : JSON.stringify(current?.test_cases?.[0]?.input ?? ''))
    setVExpect(JSON.stringify(current?.test_cases?.[0]?.expect ?? {}))
  }

  return (
    <div>
      <PageHeader
        title="Skill Library"
        subtitle="A skill is a tested, versioned workflow of existing tools. It never expands permissions. New skills and versions stay disabled until all tests pass and you activate them."
        actions={<><button className="btn btn-ghost" onClick={load}><RefreshCw size={15} /> Refresh</button><button className="btn btn-primary" onClick={() => setShowCreate((v) => !v)}><Plus size={16} /> {showCreate ? 'Close builder' : 'New skill'}</button></>}
      />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}

      {showCreate && (
        <Card title="Build a reusable skill" className="skill-builder">
          <form onSubmit={createSkill} className="form-stack">
            <div className="form-row three">
              <Field label="Name"><input className="input" required minLength={2} maxLength={100} value={name} onChange={(e) => setName(e.target.value)} placeholder="add_ten" /></Field>
              <Field label="Description"><input className="input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="What does this workflow do?" /></Field>
              <Field label="Chat trigger phrase (optional)"><input className="input" value={trigger} onChange={(e) => setTrigger(e.target.value)} placeholder="e.g. add ten" /></Field>
            </div>
            <div className="form-row">
              <Field label="Start from an approved tool template">
                <select className="input" value={templateKey} onChange={(e) => applyTemplate(e.target.value)}>{Object.entries(TOOL_TEMPLATES).map(([k, v]) => <option key={k} value={k}>{v.label} ({k})</option>)}</select>
              </Field>
              <Field label="Test input" hint="Plain text for string inputs, or JSON for arrays/objects."><input className="input" value={testInput} onChange={(e) => setTestInput(e.target.value)} /></Field>
              <Field label="Expected output (JSON subset)"><input className="input" value={expectText} onChange={(e) => setExpectText(e.target.value)} /></Field>
            </div>
            <Field label="Workflow definition (JSON)" hint="Up to 10 steps. Only tools from the registry are accepted. Use $input or $field for inputs."><textarea className="input code-input" rows={7} value={definitionText} onChange={(e) => setDefinitionText(e.target.value)} required /></Field>
            <div className="row-actions"><button className="btn btn-primary" disabled={creating}><FlaskConical size={16} /> {creating ? 'Creating draft…' : 'Create draft skill'}</button><button type="button" className="btn btn-ghost" onClick={() => setShowCreate(false)}>Cancel</button></div>
          </form>
        </Card>
      )}

      {loading && skills.length === 0 ? <Spinner label="Loading skills…" /> : skills.length === 0 ? <Card><EmptyState title="No skills yet" /></Card> : (
        <div className="skill-list">
          {skills.map((skill) => {
            const current = skill.versions.find((v: any) => v.version === skill.current_version) || skill.versions[0]
            const canManage = !skill.builtin || isAdmin
            const open = expanded === skill.id
            const result = runResults[skill.id]
            return (
              <Card key={skill.id} className={`skill-card ${skill.enabled ? 'enabled' : ''}`}>
                <div className="skill-head">
                  <div className="skill-title">
                    <span className="skill-icon"><Workflow size={19} /></span>
                    <div>
                      <h3>{skill.name} <small>v{skill.current_version}</small> {skill.builtin && <Badge tone="info">built-in</Badge>}</h3>
                      <p className="muted">{skill.description || 'No description.'}</p>
                    </div>
                  </div>
                  <div className="skill-badges"><Badge tone={skill.enabled ? 'good' : 'neutral'}>{skill.enabled ? 'enabled' : 'disabled'}</Badge><StatusBadge status={current?.test_results?.status} /></div>
                </div>
                <div className="skill-actions">
                  <button className="btn btn-outline btn-sm" disabled={busyId === skill.id} onClick={() => action(skill, 'test')}><FlaskConical size={14} /> {busyId === skill.id ? 'Working…' : 'Run tests'}</button>
                  {canManage && !skill.enabled && current?.test_results?.status === 'passed' && <button className="btn btn-primary btn-sm" disabled={busyId === skill.id} onClick={() => action(skill, 'activate', { version: null })}><CheckCircle2 size={14} /> Activate v{skill.current_version}</button>}
                  {canManage && skill.enabled && <button className="btn btn-ghost btn-sm" disabled={busyId === skill.id} onClick={() => action(skill, 'disable')}><XCircle size={14} /> Disable</button>}
                  {canManage && skill.versions.filter((v: any) => v.test_results?.status === 'passed' && v.version !== skill.current_version).map((v: any) => <button key={v.id} className="btn btn-ghost btn-sm" disabled={busyId === skill.id} onClick={() => action(skill, 'activate', { version: v.version })}><History size={14} /> Activate v{v.version}</button>)}
                  <button className="btn btn-ghost btn-sm" onClick={() => setExpanded(open ? null : skill.id)}>{open ? 'Hide details' : 'Inspect versions & tests'}</button>
                </div>
                {open && (
                  <div className="skill-details">
                    <div className="skill-meta-grid">
                      <div><span className="stat-label">Required permissions</span><div className="chip-row">{(current?.required_permissions || []).map((p: string) => <code key={p} className="perm-chip">{p}</code>)}</div></div>
                      <div><span className="stat-label">Failure strategy</span><b>{current?.failure_strategy || 'stop'}</b></div>
                      <div><span className="stat-label">Source experience</span><span>{skill.source_experience || '—'}</span></div>
                      <div><span className="stat-label">Created</span><span>{fmtDate(skill.created_at)}</span></div>
                    </div>
                    {current?.test_results?.cases?.length > 0 ? (
                      <div className="test-cases">
                        <span className="stat-label">Test cases · {current.test_results.passed}/{current.test_results.total} passed · {current.test_results.tested_at ? fmtDate(current.test_results.tested_at) : 'untested'}</span>
                        {current.test_results.cases.map((c: any, i: number) => (
                          <div key={i} className={`test-case ${c.passed ? 'pass' : 'fail'}`}>
                            {c.passed ? <CheckCircle2 size={15} /> : <XCircle size={15} />}
                            <div><b>Input:</b> <code>{typeof c.input === 'string' ? c.input : JSON.stringify(c.input)}</code><small>{c.passed ? 'Matched expected output.' : (c.error || `Expected ${JSON.stringify(c.expect)}, got ${JSON.stringify(c.result)}`)}</small></div>
                          </div>
                        ))}
                      </div>
                    ) : <Notice tone={current?.test_results?.status === 'passed' ? 'good' : 'info'}>Built-in skill tests are verified by the automated suite and the Run tests button. {current?.test_results?.status !== 'passed' && 'Run tests before activation.'}</Notice>}
                    <details className="raw-details"><summary><Code2 size={13} /> Workflow definition, test cases & metrics</summary><pre className="code-block compact">{JSON.stringify({ versions: skill.versions.map((v: any) => ({ version: v.version, active: v.active, definition: v.definition, test_cases: v.test_cases, test_results: v.test_results, metrics: v.metrics, created_at: v.created_at })) }, null, 2)}</pre></details>
                    {canManage && !skill.builtin && (
                      <>
                        <div className="row-actions"><button className="btn btn-ghost btn-sm" onClick={() => addVersionFor === skill.id ? setAddVersionFor(null) : openAddVersion(skill)}><Plus size={14} /> New version</button></div>
                        {addVersionFor === skill.id && (
                          <div className="skill-version-form">
                            <Field label="New version definition (JSON)"><textarea className="input code-input" rows={5} value={vDefinition} onChange={(e) => setVDefinition(e.target.value)} /></Field>
                            <div className="form-row"><Field label="Test input"><input className="input" value={vInput} onChange={(e) => setVInput(e.target.value)} /></Field><Field label="Expected output (JSON subset)"><input className="input" value={vExpect} onChange={(e) => setVExpect(e.target.value)} /></Field></div>
                            <button className="btn btn-primary btn-sm" onClick={() => addVersion(skill)}><Plus size={14} /> Create version {Math.max(...skill.versions.map((v: any) => v.version)) + 1}</button>
                          </div>
                        )}
                      </>
                    )}
                  </div>
                )}
                <div className="skill-run">
                  <div className="skill-run-input"><span className="stat-label">Run current version {skill.current_version}</span><div className="inline-run"><input className="input" value={runInputs[skill.id] || ''} onChange={(e) => setRunInputs((prev) => ({ ...prev, [skill.id]: e.target.value }))} placeholder={current?.test_cases?.[0] ? `e.g. ${typeof current.test_cases[0].input === 'string' ? current.test_cases[0].input : JSON.stringify(current.test_cases[0].input)}` : 'Input (text or JSON)'} /><button className="btn btn-primary btn-sm" disabled={busyId === skill.id || !skill.enabled} onClick={() => execute(skill)}><Play size={14} /> Run</button></div></div>
                  {!skill.enabled && <span className="fine">Activate the skill to run it.</span>}
                  {result && <div className="skill-result"><Badge tone={result.status === 'completed' ? 'good' : result.status === 'awaiting_approval' ? 'warn' : 'bad'}>{result.status}</Badge>{result.result && <pre className="code-block compact">{JSON.stringify(result.result, null, 2)}</pre>}{result.approval_id && <span className="fine">Needs approval: {result.approval_id}. Each step still passes through the permission layer.</span>}{result.error && <span className="fine">{result.error}</span>}</div>}
                </div>
              </Card>
            )
          })}
        </div>
      )}
      <div className="fine footer-note"><ShieldCheck size={13} /> Skills compose only existing tools. They never create PermissionGrant rows and cannot grant themselves new access.</div>
    </div>
  )
}
