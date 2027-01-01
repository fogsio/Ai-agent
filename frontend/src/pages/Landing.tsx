import { Link } from 'react-router-dom'
import {
  ArrowRight, BrainCircuit, Database, GitBranch, Globe, LockKeyhole, MessageSquareText,
  Network, ShieldCheck, Sparkles, UserCheck, Workflow,
} from 'lucide-react'
import { useAuth } from '../auth'

const features = [
  { icon: BrainCircuit, title: 'Original neural engine', text: 'A decoder-only transformer implemented in this project. It starts from random weights, trains locally, and loads only checkpoints it produced.' },
  { icon: MessageSquareText, title: 'Transparent cognition', text: 'Goals become structured plans. Deterministic tools handle arithmetic, number summaries, reports, memory, knowledge and safe workspace files.' },
  { icon: Globe, title: 'Optional Cloud AI & web search', text: 'An administrator can connect OpenAI, Anthropic Claude or OpenRouter. General chat then uses that model with native internet search and cited sources, while the local engine stays available.' },
  { icon: Database, title: 'Persistent private memory', text: 'Personal memory uses BM25 retrieval and is isolated per account. Content is encrypted with AES-256-GCM before storage.' },
  { icon: UserCheck, title: 'Consent-based learning', text: 'Conversations never enter shared training by default. You opt in, review your contributions, withdraw consent, or delete examples.' },
  { icon: GitBranch, title: 'Approval-gated evolution', text: 'Candidate models train in separate version folders. They never reach production without an administrator approval and keep rollback available.' },
  { icon: ShieldCheck, title: 'Enforced permissions', text: 'Approval mode, bounded autonomy and an emergency stop are enforced in the execution layer, not through prompt instructions.' },
]

const pipeline = [
  ['01', 'Interact', 'Chat or submit a goal. Sign-in, sessions and activity are logged without secrets.'],
  ['02', 'Plan', 'Rules identify the intent and build a task plan. Relevant private memory and approved knowledge are retrieved.'],
  ['03', 'Execute', 'A permitted local tool runs. Tools with side effects wait for approval when your autonomy level requires it.'],
  ['04', 'Review', 'Administrators review sanitized learning records. Only approved, consented records enter a versioned dataset.'],
  ['05', 'Train', 'A background worker trains a candidate from random weights or a chosen checkpoint and evaluates it on held-out groups.'],
  ['06', 'Approve', 'You compare baseline and candidate reports. An administrator promotes or rejects. Previous weights remain for rollback.'],
]

export default function Landing() {
  const { user, googleEnabled } = useAuth()
  return (
    <div className="landing">
      <header className="landing-nav">
        <Link to="/" className="brand">
          <span className="brand-mark"><Sparkles size={18} /></span>
          <span>Self-Evolving <b>AI</b></span>
        </Link>
        <nav className="landing-links">
          <a href="#platform">Platform</a>
          <a href="#pipeline">Learning loop</a>
          <a href="#honesty">Limits</a>
          <Link to="/privacy-policy">Privacy</Link>
        </nav>
        <div className="landing-actions">
          {user ? (
            <Link className="btn btn-primary" to={user.role === 'admin' ? '/admin/overview' : '/app/dashboard'}>Open workspace <ArrowRight size={16} /></Link>
          ) : (
            <>
              <Link className="btn btn-ghost" to="/login">Sign in</Link>
              <Link className="btn btn-primary" to="/register">Create account</Link>
            </>
          )}
        </div>
      </header>

      <main>
        <section className="hero">
          <div className="hero-glow" />
          <div className="hero-copy">
            <div className="eyebrow"><span className="pulse-dot" /> Original local engine · optional Cloud AI with web search</div>
            <h1>An AI platform that <span className="grad-text">learns with you</span> — and answers to you.</h1>
            <p className="hero-lead">
              Self-Evolving AI is a complete multi-user application with its own tokenizer, trainable neural network,
              cognitive pipeline, private memory, consent-based learning loop, background workers and administrator control.
              An administrator can also connect a high-power Cloud AI model for general chat and internet search.
            </p>
            <div className="hero-cta">
              {user ? (
                <Link className="btn btn-primary btn-lg" to="/app/workspace">Go to AI workspace <ArrowRight size={18} /></Link>
              ) : (
                <>
                  <Link className="btn btn-primary btn-lg" to="/register">Start free <ArrowRight size={18} /></Link>
                  <Link className="btn btn-outline btn-lg" to="/login">Sign in with email</Link>
                </>
              )}
              {!user && googleEnabled && (
                <button className="btn btn-outline btn-lg" onClick={() => { window.location.href = '/api/auth/google/start' }}>Continue with Google</button>
              )}
            </div>
            <div className="hero-facts">
              <div><b>Local + Cloud</b><span>engine options</span></div>
              <div><b>0</b><span>token or hourly quotas</span></div>
              <div><b>100%</b><span>original local model code</span></div>
              <div><b>Random</b><span>local weight initialization</span></div>
            </div>
          </div>
          <div className="hero-panel card">
            <div className="panel-head"><span className="dot red" /><span className="dot amber" /><span className="dot green" /><span className="panel-title">live reasoning trace</span></div>
            <div className="trace">
              <div className="trace-row"><span className="trace-tag">goal</span><code>calculate 12 + 7 * 3</code></div>
              <div className="trace-row"><span className="trace-tag">intent</span><span>calculate · deterministic rule</span></div>
              <div className="trace-row"><span className="trace-tag">memory</span><span>BM25 over private records only</span></div>
              <div className="trace-row"><span className="trace-tag">permission</span><span>tool: calculator · low risk · allowed</span></div>
              <div className="trace-row"><span className="trace-tag">tool</span><span>calculator → <b>33</b></span></div>
              <div className="trace-row"><span className="trace-tag">task</span><span>plan saved · status completed</span></div>
              <div className="trace-row trace-answer"><span className="trace-tag">answer</span><span>The result of <code>12 + 7 * 3</code> is <b>33</b>.</span></div>
            </div>
            <div className="panel-foot">
              <LockKeyhole size={14} /> Deterministic tools and neural continuations are always labeled separately.
            </div>
          </div>
        </section>

        <section id="platform" className="section">
          <div className="section-head">
            <span className="eyebrow">The platform</span>
            <h2>Everything a real AI application needs — in one repository.</h2>
            <p className="muted">No hidden provider fallback. Deterministic tools, local memory, the from-scratch model and optional Cloud AI are labeled separately, and every permission, memory and training control is implemented here.</p>
          </div>
          <div className="feature-grid">
            {features.map((f) => (
              <article className="feature-card card" key={f.title}>
                <div className="feature-icon"><f.icon size={21} /></div>
                <h3>{f.title}</h3>
                <p>{f.text}</p>
              </article>
            ))}
          </div>
        </section>

        <section id="pipeline" className="section">
          <div className="section-head">
            <span className="eyebrow">Controlled learning loop</span>
            <h2>From an approved interaction to a better model — with a human at every gate.</h2>
          </div>
          <div className="pipeline-grid">
            {pipeline.map(([num, title, text]) => (
              <div className="pipeline-step" key={num}>
                <span className="step-num">{num}</span>
                <div><h4>{title}</h4><p>{text}</p></div>
              </div>
            ))}
          </div>
        </section>

        <section id="honesty" className="section">
          <div className="honesty card">
            <div>
              <span className="eyebrow">Honest by design</span>
              <h2>A small local model that really learns — plus an optional Cloud AI brain.</h2>
              <p>
                The local neural model is a compact decoder-only transformer. It learns patterns from approved local data and can complete short text.
                It is <b>not</b> a general-purpose assistant with the knowledge of a large commercial model.
              </p>
              <p>
                For general conversation, an administrator can connect OpenAI, Anthropic Claude or OpenRouter in Admin &gt; System.
                Open-ended chat then uses that provider, with native internet search and cited sources when enabled. Without a Cloud AI key, chat stays fully local:
                deterministic tools answer matching goals, the system shows relevant private memory or approved knowledge, and any neural continuation is labeled clearly.
                The local baseline has about <b>262,000 parameters</b> — real learning, measurable loss reduction, real checkpoints.
              </p>
              <div className="honesty-points">
                <span><Network size={15} /> Original byte-level BPE tokenizer</span>
                <span><Workflow size={15} /> Manual causal attention blocks</span>
                <span><ShieldCheck size={15} /> Human approval before production weights change</span>
              </div>
            </div>
            <div className="honesty-stats">
              <div><span className="stat-label">Baseline parameters</span><b>262,080</b></div>
              <div><span className="stat-label">Training data</span><b>92 CC0 seed examples</b></div>
              <div><span className="stat-label">Architecture</span><b>tiny_transformer</b></div>
              <div><span className="stat-label">Local model weights</span><b>Trained here</b></div>
              <div><span className="stat-label">Cloud AI</span><b>Optional, admin-configured</b></div>
            </div>
          </div>
        </section>
      </main>

      <footer className="landing-footer">
        <div className="brand"><span className="brand-mark small"><Sparkles size={14} /></span><span>Self-Evolving AI</span></div>
        <p className="muted">Independent local intelligence, private memory and controlled evolution. Runs on your own server; optional Cloud AI with web search is configured by an administrator.</p>
        <div className="footer-links">
          <Link to="/privacy-policy">Privacy policy</Link>
          <Link to="/terms">Terms of use</Link>
          <Link to="/login">Sign in</Link>
          <Link to="/register">Create account</Link>
        </div>
      </footer>
    </div>
  )
}
