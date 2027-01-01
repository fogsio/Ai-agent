import { useState, type ReactNode } from 'react'
import { AlertTriangle, CheckCircle2, Info, X } from 'lucide-react'

export function Badge({ children, tone = 'neutral' }: { children: ReactNode; tone?: 'neutral' | 'good' | 'warn' | 'bad' | 'info' | 'violet' }) {
  return <span className={`badge badge-${tone}`}>{children}</span>
}

export function StatusBadge({ status }: { status?: string | null }) {
  const value = (status || 'unknown').toLowerCase()
  const tone = ['completed', 'approved', 'active', 'passed', 'deployed', 'ok', 'ready', 'verified', 'positive'].includes(value)
    ? 'good'
    : ['failed', 'rejected', 'blocked', 'suspended', 'pending_deletion', 'negative', 'expired', 'withdrawn', 'deleted'].includes(value)
      ? 'bad'
      : ['pending', 'queued', 'awaiting_approval', 'candidate', 'proposed', 'testing', 'paused', 'running'].includes(value)
        ? 'warn'
        : 'neutral'
  return <Badge tone={tone as any}>{value.replace(/_/g, ' ')}</Badge>
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: ReactNode }) {
  return (
    <div className="page-header">
      <div>
        <h1>{title}</h1>
        {subtitle && <p className="muted page-subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  )
}

export function Card({ children, className = '', title, actions }: { children: ReactNode; className?: string; title?: string; actions?: ReactNode }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="card-head">
          {title && <h3>{title}</h3>}
          {actions && <div className="card-actions">{actions}</div>}
        </div>
      )}
      {children}
    </section>
  )
}

export function Notice({ children, tone = 'info', onClose }: { children: ReactNode; tone?: 'info' | 'good' | 'bad' | 'warn'; onClose?: () => void }) {
  const Icon = tone === 'good' ? CheckCircle2 : tone === 'bad' || tone === 'warn' ? AlertTriangle : Info
  return (
    <div className={`notice notice-${tone}`}>
      <Icon size={17} />
      <div className="notice-body">{children}</div>
      {onClose && <button className="icon-btn" onClick={onClose} aria-label="Dismiss"><X size={15} /></button>}
    </div>
  )
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty-state">
      <h4>{title}</h4>
      {children && <p className="muted">{children}</p>}
    </div>
  )
}

export function Spinner({ label = 'Loading…' }: { label?: string }) {
  return <div className="inline-loader"><div className="spinner small" /><span>{label}</span></div>
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  )
}

export function Toggle({ checked, onChange, label, disabled = false }: { checked: boolean; onChange: (value: boolean) => void; label?: string; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label || 'Toggle'} disabled={disabled} className={`toggle ${checked ? 'on' : ''}`} onClick={() => onChange(!checked)}>
      <span />
    </button>
  )
}

export type ToastState = { text: string; tone: 'good' | 'bad' | 'info' } | null

export function useToast() {
  const [toast, setToast] = useState<ToastState>(null)
  const show = (text: string, tone: 'good' | 'bad' | 'info' = 'info') => {
    setToast({ text, tone })
    window.setTimeout(() => setToast((current) => (current && current.text === text ? null : current)), 6000)
  }
  return { toast, show, clear: () => setToast(null) }
}

export function Toast({ toast, onClose }: { toast: ToastState; onClose: () => void }) {
  if (!toast) return null
  return <div className="toast-wrap"><Notice tone={toast.tone} onClose={onClose}>{toast.text}</Notice></div>
}

export function JsonBlock({ value }: { value: unknown }) {
  return <pre className="code-block">{typeof value === 'string' ? value : JSON.stringify(value, null, 2)}</pre>
}
