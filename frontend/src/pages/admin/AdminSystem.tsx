import { useEffect, useState, type FormEvent } from 'react'
import {
  Activity, AlertOctagon, Ban, BookOpenCheck, Cpu, Gauge, Globe, HardDrive, KeyRound, Play, PlugZap, RefreshCw, Save,
  ScrollText, ShieldAlert, Timer,
} from 'lucide-react'
import { api, errorMessage, fmtDate, fmtNumber, pct } from '../../api'
import { Badge, Card, EmptyState, Field, Notice, PageHeader, Spinner, Toggle } from '../../components/ui'

const BOOL_CONTROLS = [
  { key: 'learning_enabled', title: 'Learning ingestion', icon: BookOpenCheck, text: 'Allow consenting users to create new sanitized learning records from feedback. Disabling does not delete existing data.' },
  { key: 'training_paused', title: 'Pause training', icon: Timer, text: 'Queued candidate training jobs wait. Learning and dataset preparation continue.' },
  { key: 'task_execution_paused', title: 'Pause task & tool execution', icon: Ban, text: 'Blocks every tool call through the execution layer for all users, including approvals.' },
  { key: 'emergency_stop', title: 'Emergency stop', icon: AlertOctagon, text: 'Blocks all tool execution, task execution and background job processing. Inference in the workspace still answers with symbolic tools disabled. Use only in an incident.' },
]
const INT_CONTROLS = [
  { key: 'max_concurrent_inference', min: 1, max: 16, label: 'Max concurrent inference requests', hint: 'Requests above this limit wait in the queue (HTTP 503 with retry hint when the queue is full).' },
  { key: 'queue_limit', min: 1, max: 10000, label: 'Inference queue limit', hint: 'Maximum waiting requests. This is a capacity control, not a usage quota.' },
  { key: 'worker_timeout_seconds', min: 30, max: 86400, label: 'Worker job timeout (seconds)', hint: 'Jobs abandoned past this limit are re-queued or failed by restart recovery.' },
]

export default function AdminSystem() {
  const [system, setSystem] = useState<any | null>(null)
  const [logs, setLogs] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [ints, setInts] = useState<Record<string, string>>({})
  const [cloud, setCloud] = useState<any | null>(null)
  const [cloudBusy, setCloudBusy] = useState(false)
  const [cloudTest, setCloudTest] = useState<any | null>(null)
  const [cloudForm, setCloudForm] = useState({
    enabled: false, provider: 'openai', model: '', base_url: '', web_search: true, api_key: '',
  })

  async function load() {
    setLoading(true); setError('')
    try {
      const [s, l, c] = await Promise.all([
        api('/api/admin/system'), api('/api/admin/audit-logs?limit=120'), api('/api/admin/cloud-ai'),
      ])
      setSystem(s); setLogs(l.logs || []); setCloud(c.config)
      if (s.controls) setInts(Object.fromEntries(INT_CONTROLS.map((ctrl) => [ctrl.key, String(s.controls[ctrl.key])])))
      setCloudForm({
        enabled: Boolean(c.config.enabled), provider: c.config.provider || 'openai', model: c.config.model || '',
        base_url: c.config.base_url || '', web_search: Boolean(c.config.web_search), api_key: '',
      })
    } catch (err) { setError(errorMessage(err)) } finally { setLoading(false) }
  }
  useEffect(() => { load() }, [])

  function changeCloudProvider(providerId: string) {
    const info = cloud?.providers?.find((p: any) => p.id === providerId)
    setCloudForm((prev) => ({
      ...prev, provider: providerId, model: info?.default_model || '', base_url: '',
      web_search: providerId === 'openai_compatible' ? false : prev.web_search,
    }))
    setCloudTest(null)
  }

  async function refreshLogs() {
    try {
      const l = await api('/api/admin/audit-logs?limit=120')
      setLogs(l.logs || [])
    } catch { /* the main action already succeeded */ }
  }

  async function saveCloud(e: FormEvent) {
    e.preventDefault(); setCloudBusy(true); setError(''); setNotice(''); setCloudTest(null)
    try {
      const body: any = {
        enabled: cloudForm.enabled, provider: cloudForm.provider, model: cloudForm.model.trim(),
        base_url: cloudForm.base_url.trim(), web_search: cloudForm.web_search,
      }
      if (cloudForm.api_key.trim()) body.api_key = cloudForm.api_key.trim()
      const data = await api('/api/admin/cloud-ai', { method: 'PUT', body })
      setCloud(data.config)
      setCloudForm((prev) => ({
        ...prev, enabled: Boolean(data.config.enabled), provider: data.config.provider, model: data.config.model || '',
        base_url: data.config.base_url || '', web_search: Boolean(data.config.web_search), api_key: '',
      }))
      setNotice(data.config.usable
        ? `Cloud AI saved. General chat now uses ${data.config.provider} / ${data.config.model}${data.config.web_search ? ' with web search' : ''}.`
        : 'Cloud AI settings saved. Enable Cloud AI and add an API key when you are ready.')
      await refreshLogs()
    } catch (err) { setError(errorMessage(err)) } finally { setCloudBusy(false) }
  }

  async function testCloud() {
    setCloudBusy(true); setError(''); setNotice(''); setCloudTest(null)
    try {
      const data = await api('/api/admin/cloud-ai/test', { method: 'POST', body: {} })
      setCloudTest(data)
      await refreshLogs()
    } catch (err) { setError(errorMessage(err)) } finally { setCloudBusy(false) }
  }

  async function removeSavedKey() {
    if (!window.confirm('Remove the saved Cloud AI API key? Cloud AI will be disabled unless CLOUD_AI_API_KEY is set in the server environment.')) return
    setCloudBusy(true); setError(''); setNotice(''); setCloudTest(null)
    try {
      const data = await api('/api/admin/cloud-ai', { method: 'PUT', body: { clear_api_key: true, enabled: false } })
      setCloud(data.config)
      setCloudForm((prev) => ({ ...prev, enabled: false, api_key: '' }))
      setNotice('Saved API key removed and Cloud AI disabled.')
      await refreshLogs()
    } catch (err) { setError(errorMessage(err)) } finally { setCloudBusy(false) }
  }

  async function update(key: string, value: boolean | number) {
    setBusy(key); setError(''); setNotice('')
    try {
      const data = await api('/api/admin/system/controls', { method: 'PATCH', body: { key, value } })
      setSystem((prev: any) => ({ ...prev, controls: data.controls }))
      const l = await api('/api/admin/audit-logs?limit=120')
      setLogs(l.logs || [])
      setNotice(`${key.replace(/_/g, ' ')} set to ${String(value)}. Change recorded in the audit log.`)
    } catch (err) { setError(errorMessage(err)) } finally { setBusy(null) }
  }

  function saveInt(ctrl: any) {
    const raw = ints[ctrl.key]
    const value = Number(raw)
    if (!Number.isInteger(value) || value < ctrl.min || value > ctrl.max) { setError(`${ctrl.label} must be an integer between ${ctrl.min} and ${ctrl.max}.`); return }
    update(ctrl.key, value)
  }

  if (loading && !system) return <Spinner label="Loading system controls…" />
  if (!system) return <Notice tone="bad">{error || 'Could not load system state.'}</Notice>
  const c = system.controls
  const r = system.resources
  const cloudInfo = cloud?.providers?.find((p: any) => p.id === cloudForm.provider)
  const cloudSupportsWeb = Boolean(cloudInfo?.supports_web_search)
  return (
    <div>
      <PageHeader title="System controls & audit log" subtitle="Infrastructure controls, emergency stop, resource budgets and the complete administrative audit trail." actions={<button className="btn btn-ghost" onClick={load}><RefreshCw size={15} /> Refresh</button>} />
      {error && <Notice tone="bad" onClose={() => setError('')}>{error}</Notice>}
      {notice && <Notice tone="good" onClose={() => setNotice('')}>{notice}</Notice>}
      {c.emergency_stop && <Notice tone="bad"><b>Emergency stop is active.</b> Tool execution, task execution and background job processing are blocked for all users. Infrastructure controls are still available.</Notice>}

      <div className="admin-grid">
        <Card
          title="Cloud AI brain & internet access"
          className="span-2"
          actions={<Badge tone={cloud?.usable ? 'good' : cloud?.enabled ? 'warn' : 'neutral'}>{cloud?.usable ? 'connected' : cloud?.enabled ? 'needs setup' : 'local engine only'}</Badge>}
        >
          <form className="form-stack" onSubmit={saveCloud}>
            <div className="setting-row">
              <div><b><Globe size={15} /> Enable Cloud AI for chat</b><p className="muted">When on, open-ended chat uses a high-power model instead of the small local continuation. Deterministic tools, memory search, files and reports still run locally when a goal matches. When off, chat stays fully local.</p></div>
              <Toggle checked={cloudForm.enabled} onChange={(v) => setCloudForm({ ...cloudForm, enabled: v })} label="Enable Cloud AI" />
            </div>
            <div className="form-row">
              <Field label="Provider" hint="OpenAI (GPT), Anthropic (Claude), OpenRouter for many models, or another OpenAI-compatible API.">
                <select className="input" value={cloudForm.provider} onChange={(e) => changeCloudProvider(e.target.value)}>
                  {(cloud?.providers || []).map((p: any) => <option key={p.id} value={p.id}>{p.label}</option>)}
                </select>
              </Field>
              <Field label="Model" hint="Use an exact model ID enabled for your account. Leave empty for the provider default.">
                <input className="input" value={cloudForm.model} placeholder={cloudInfo?.default_model || 'model-id'} onChange={(e) => setCloudForm({ ...cloudForm, model: e.target.value })} />
              </Field>
            </div>
            <div className="form-row">
              <Field label="API key" hint={cloud?.api_key_configured ? `Saved key: ${cloud.api_key_hint} (${cloud.api_key_source}). Leave empty to keep it; type a new key to replace it.` : 'Stored encrypted in the database. It is never returned by the API.'}>
                <input className="input" type="password" autoComplete="off" value={cloudForm.api_key} placeholder={cloud?.api_key_configured ? 'Key saved - leave empty to keep' : 'Paste provider API key'} onChange={(e) => setCloudForm({ ...cloudForm, api_key: e.target.value })} />
              </Field>
              <Field label="API base URL" hint={cloudForm.provider === 'openai_compatible' ? 'Required for a custom API. Include the version path, for example https://host/v1' : 'Leave empty for the provider default endpoint.'}>
                <input className="input" value={cloudForm.base_url} placeholder={cloudInfo?.default_base_url || 'https://host/v1'} onChange={(e) => setCloudForm({ ...cloudForm, base_url: e.target.value })} />
              </Field>
            </div>
            <div className="setting-row">
              <div><b><Globe size={15} /> Internet web search</b><p className="muted">{cloudSupportsWeb ? 'Uses the provider\'s native web search tool for current events and changing facts. Answers show cited sources when the provider returns them.' : 'This provider format has no native web search. Choose OpenAI, Anthropic or OpenRouter to give the model internet access.'}</p></div>
              <Toggle checked={cloudForm.web_search && cloudSupportsWeb} onChange={(v) => setCloudForm({ ...cloudForm, web_search: v })} disabled={!cloudSupportsWeb} label="Internet web search" />
            </div>
            <Notice tone="info">
              <b><KeyRound size={14} /> Privacy and safety:</b> when Cloud AI answers, the conversation text for that request and any retrieved private memory or approved knowledge are sent to the configured provider. The local model stays active for training and rollback. {cloudInfo?.key_url && <a className="link" href={cloudInfo.key_url} target="_blank" rel="noopener noreferrer">Get an API key for {cloudInfo.label}</a>}
            </Notice>
            {cloud?.enabled && !cloud?.usable && <Notice tone="warn">Cloud AI is enabled but not ready: {cloud?.status_message}</Notice>}
            {cloudTest && (
              <Notice tone={cloudTest.ok ? 'good' : 'bad'} onClose={() => setCloudTest(null)}>
                {cloudTest.ok ? `Connection test passed in ${(cloudTest.latency_ms / 1000).toFixed(2)} s. Reply: ${cloudTest.reply || 'OK'}` : `Connection test failed: ${cloudTest.error}`}
              </Notice>
            )}
            <div className="cloud-actions">
              <button className="btn btn-primary" disabled={cloudBusy}><Save size={16} /> {cloudBusy ? 'Working…' : 'Save Cloud AI settings'}</button>
              <button type="button" className="btn btn-outline" disabled={cloudBusy || !cloud?.usable} onClick={testCloud}><PlugZap size={15} /> Test saved connection</button>
              {cloud?.api_key_source === 'database' && <button type="button" className="btn btn-ghost" disabled={cloudBusy} onClick={removeSavedKey}>Remove saved key</button>}
            </div>
            <p className="fine">The test uses the saved configuration. Save first after changing provider, model or key. All changes are written to the audit log.</p>
          </form>
        </Card>

        <Card title="Safety switches" className="span-2">
          <div className="switch-grid">
            {BOOL_CONTROLS.map((ctrl) => (
              <div key={ctrl.key} className={`switch-card ${c[ctrl.key] ? 'on' : ''} ${ctrl.key === 'emergency_stop' && c[ctrl.key] ? 'danger-on' : ''}`}>
                <div className="switch-head"><span className="switch-icon"><ctrl.icon size={18} /></span><div><b>{ctrl.title}</b><Badge tone={c[ctrl.key] ? (ctrl.key === 'learning_enabled' || ctrl.key === 'training_paused' ? 'warn' : 'bad') : 'good'}>{c[ctrl.key] ? 'ON' : 'off'}</Badge></div><Toggle checked={Boolean(c[ctrl.key])} onChange={(v) => update(ctrl.key, v)} disabled={busy === ctrl.key} label={ctrl.title} /></div>
                <p>{ctrl.text}</p>
              </div>
            ))}
          </div>
        </Card>

        <Card title="Resource budgets" className="span-2">
          {INT_CONTROLS.map((ctrl) => (
            <div key={ctrl.key} className="budget-row">
              <div><b>{ctrl.label}</b><small>{ctrl.hint}</small></div>
              <div className="budget-input"><input className="input" type="number" min={ctrl.min} max={ctrl.max} value={ints[ctrl.key] ?? ''} onChange={(e) => setInts({ ...ints, [ctrl.key]: e.target.value })} /><button className="btn btn-outline btn-sm" disabled={busy === ctrl.key} onClick={() => saveInt(ctrl)}><Save size={14} /> {busy === ctrl.key ? 'Saving…' : 'Save'}</button></div>
            </div>
          ))}
          <p className="fine">{system.limits_note} No token, message or hourly quota exists in the application.</p>
        </Card>

        <Card title="Server resources" className="span-2">
          <div className="system-facts four">
            <div><span><Cpu size={14} /> CPU</span><b>{r.cpu_percent != null ? `${r.cpu_percent.toFixed(1)}%` : 'n/a'} · {r.cpu_count || '?'} cores</b></div>
            <div><span><Activity size={14} /> RAM</span><b>{r.ram_percent != null ? `${r.ram_percent.toFixed(1)}%` : 'n/a'} · {fmtNumber(r.ram_used_mb)} / {fmtNumber(r.ram_total_mb)} MB</b></div>
            <div><span><HardDrive size={14} /> Disk</span><b>{r.disk_percent != null ? `${r.disk_percent.toFixed(1)}%` : 'n/a'} · {r.disk_used_gb} / {r.disk_total_gb} GB</b></div>
            <div><span><Gauge size={14} /> GPU</span><b>{r.gpu_available ? (r.gpu_name || 'available') : 'not available (CPU mode)'}</b></div>
          </div>
          <div className="bar"><i style={{ width: `${Math.min(100, r.ram_percent || 0)}%` }} /></div>
          <p className="fine">API process memory: {fmtNumber(r.process_ram_mb)} MB · load average: {(r.load_average || []).map((x: number) => x.toFixed(2)).join(', ') || 'n/a'}</p>
        </Card>

        <Card title={`Audit log (${logs.length} most recent)`} className="span-2" actions={<span className="fine"><ScrollText size={13} /> Append-only records of administrative and security-relevant actions</span>}>
          {logs.length === 0 ? <EmptyState title="No audit entries yet" /> : (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>Time</th><th>Action</th><th>Target</th><th>Details</th><th>IP</th><th>Actor</th></tr></thead>
                <tbody>
                  {logs.map((l) => (
                    <tr key={l.id}>
                      <td className="nowrap">{fmtDate(l.created_at)}</td>
                      <td><Badge tone={l.action.startsWith('admin.') ? 'violet' : 'neutral'}>{l.action}</Badge></td>
                      <td>{l.target_type || '—'}{l.target_id ? <small className="cell-sub"><code>{l.target_id.slice(0, 12)}</code></small> : null}</td>
                      <td><code className="small-code">{Object.keys(l.details || {}).length ? JSON.stringify(l.details).slice(0, 220) : '—'}</code></td>
                      <td>{l.ip_address || '—'}</td>
                      <td><code>{l.actor_id ? l.actor_id.slice(0, 8) : 'system'}</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
      <div className="fine footer-note"><ShieldAlert size={13} /> Administrative access to private content is restricted. The user detail view never shows conversation or memory text. Learning record and dataset views are logged in this audit trail.</div>
    </div>
  )
}
