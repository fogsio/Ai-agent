import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom'
import {
  Activity, BarChart3, BookOpenCheck, FlaskConical, LayoutDashboard, LogOut, ShieldCheck,
  SlidersHorizontal, Sparkles, UserCog, Users, BrainCircuit,
} from 'lucide-react'
import { useAuth } from '../../auth'
import { Badge } from '../../components/ui'

const items = [
  { to: '/admin/overview', label: 'Overview', icon: LayoutDashboard },
  { to: '/admin/users', label: 'Users', icon: Users },
  { to: '/admin/activity', label: 'Activity', icon: Activity },
  { to: '/admin/learning', label: 'Learning', icon: BookOpenCheck },
  { to: '/admin/models', label: 'Model Lab', icon: BrainCircuit },
  { to: '/admin/experiments', label: 'Experiments', icon: FlaskConical },
  { to: '/admin/approvals', label: 'Approvals', icon: ShieldCheck },
  { to: '/admin/system', label: 'System', icon: SlidersHorizontal },
]

export default function AdminLayout() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  async function handleLogout() { await logout(); navigate('/', { replace: true }) }
  return (
    <div className="admin-shell">
      <header className="admin-topbar">
        <Link to="/admin/overview" className="brand"><span className="brand-mark"><Sparkles size={17} /></span><span>Self-Evolving <b>AI</b></span><Badge tone="violet">Admin Console</Badge></Link>
        <div className="admin-topbar-right">
          <Link to="/app/dashboard" className="btn btn-ghost btn-sm"><UserCog size={15} /> User workspace</Link>
          <span className="admin-user"><b>{user?.name}</b><small>{user?.email}</small></span>
          <button className="btn btn-ghost btn-sm" onClick={handleLogout}><LogOut size={15} /> Sign out</button>
        </div>
      </header>
      <nav className="admin-nav">
        {items.map((item) => (
          <NavLink key={item.to} to={item.to} className={({ isActive }) => `admin-tab ${isActive ? 'active' : ''}`}><item.icon size={16} /><span>{item.label}</span></NavLink>
        ))}
      </nav>
      <main className="admin-content"><Outlet /></main>
      <footer className="admin-footer"><BarChart3 size={13} /> All metrics come from the live backend database and process resources. Administrative private-content access is written to the audit log.</footer>
    </div>
  )
}
