import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  Brain, ChevronRight, LayoutDashboard, ListChecks, LockKeyhole, LogOut, Menu,
  MessageSquareText, Settings, ShieldCheck, Sparkles, Wrench, Workflow, X,
} from 'lucide-react'
import { useAuth } from '../auth'
import { Badge } from './ui'

const navItems = [
  { to: '/app/dashboard', label: 'Dashboard', icon: LayoutDashboard, title: 'Dashboard' },
  { to: '/app/workspace', label: 'AI Workspace', icon: MessageSquareText, title: 'AI Workspace' },
  { to: '/app/memory', label: 'Memory Center', icon: Brain, title: 'Memory Center' },
  { to: '/app/tasks', label: 'Task Manager', icon: ListChecks, title: 'Task Manager' },
  { to: '/app/skills', label: 'Skill Library', icon: Workflow, title: 'Skill Library' },
  { to: '/app/tools', label: 'Tool Manager', icon: Wrench, title: 'Tool Manager' },
  { to: '/app/approvals', label: 'Approval Center', icon: ShieldCheck, title: 'Approval Center' },
  { to: '/app/privacy', label: 'Privacy Center', icon: LockKeyhole, title: 'Privacy Center' },
  { to: '/app/settings', label: 'Settings', icon: Settings, title: 'Settings' },
]

export default function AppLayout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [open, setOpen] = useState(false)
  const current = [...navItems].sort((a, b) => b.to.length - a.to.length).find((item) => location.pathname.startsWith(item.to))
  const title = current?.title || 'Workspace'

  async function handleLogout() {
    await logout()
    navigate('/', { replace: true })
  }

  return (
    <div className="app-shell">
      <aside className={`sidebar ${open ? 'open' : ''}`}>
        <div className="sidebar-top">
          <Link to="/app/dashboard" className="brand" onClick={() => setOpen(false)}>
            <span className="brand-mark"><Sparkles size={17} /></span><span>Self-Evolving <b>AI</b></span>
          </Link>
          <button className="icon-btn sidebar-close" onClick={() => setOpen(false)} aria-label="Close navigation"><X size={18} /></button>
        </div>
        <div className="sidebar-section-label">Workspace</div>
        <nav className="side-nav">
          {navItems.map((item) => (
            <NavLink key={item.to} to={item.to} onClick={() => setOpen(false)} className={({ isActive }) => `side-link ${isActive ? 'active' : ''}`}>
              <item.icon size={18} /><span>{item.label}</span>
            </NavLink>
          ))}
        </nav>
        {user?.role === 'admin' && (
          <>
            <div className="sidebar-section-label">Administration</div>
            <nav className="side-nav">
              <NavLink to="/admin/overview" className={({ isActive }) => `side-link admin-link ${isActive ? 'active' : ''}`} onClick={() => setOpen(false)}>
                <ShieldCheck size={18} /><span>Admin Console</span>
              </NavLink>
            </nav>
          </>
        )}
        <div className="sidebar-spacer" />
        <div className="sidebar-user">
          <div className="avatar">{(user?.name || user?.email || 'U').slice(0, 1).toUpperCase()}</div>
          <div className="sidebar-user-info">
            <b>{user?.name || 'User'}</b>
            <span>{user?.email}</span>
            <div className="sidebar-badges"><Badge tone={user?.role === 'admin' ? 'violet' : 'info'}>{user?.role}</Badge>{!user?.email_verified && <Badge tone="warn">unverified</Badge>}</div>
          </div>
        </div>
        <button className="btn btn-ghost btn-block logout-btn" onClick={handleLogout}><LogOut size={16} /> Sign out</button>
      </aside>
      {open && <div className="sidebar-overlay" onClick={() => setOpen(false)} />}
      <div className="main-area">
        <header className="topbar">
          <button className="icon-btn mobile-menu" onClick={() => setOpen(true)} aria-label="Open navigation"><Menu size={20} /></button>
          <div className="topbar-title">{title}</div>
          <div className="topbar-right">
            <span className="quota-pill">Unlimited usage · no token quotas</span>
            <Link className="topbar-link" to="/app/workspace">New goal <ChevronRight size={14} /></Link>
          </div>
        </header>
        <main className="content"><Outlet /></main>
      </div>
    </div>
  )
}
