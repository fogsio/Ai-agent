import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { api, ApiError, setCsrfToken } from './api'

export type User = {
  id: string
  email: string
  name: string
  role: 'user' | 'operator' | 'admin'
  status: string
  email_verified: boolean
  created_at: string
  last_login_at?: string | null
  preferences: { autonomy_level?: number; memory_enabled?: boolean; theme?: 'dark' | 'light'; [key: string]: unknown }
  deletion_requested_at?: string | null
}

type AuthState = {
  user: User | null
  loading: boolean
  googleEnabled: boolean
  appName: string
  login: (email: string, password: string) => Promise<void>
  register: (email: string, password: string, name: string) => Promise<{ verification?: { debug_token?: string; email_sent?: boolean } }>
  logout: () => Promise<void>
  refresh: () => Promise<User | null>
  setUser: (user: User | null) => void
}

const AuthContext = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const [googleEnabled, setGoogleEnabled] = useState(false)
  const [appName, setAppName] = useState('Self-Evolving AI')

  const refresh = useCallback(async (): Promise<User | null> => {
    try {
      const data = await api('/api/auth/me')
      setCsrfToken(data.csrf_token)
      setUser(data.user)
      setGoogleEnabled(Boolean(data.google_enabled))
      return data.user as User
    } catch (error) {
      if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
        setUser(null)
        setCsrfToken(null)
        return null
      }
      return null
    }
  }, [])

  useEffect(() => {
    let active = true
    ;(async () => {
      try {
        const config = await api('/api/auth/config')
        if (active) {
          setGoogleEnabled(Boolean(config.google_enabled))
          setAppName(config.app_name || 'Self-Evolving AI')
        }
      } catch { /* backend may be starting */ }
      await refresh()
      if (active) setLoading(false)
    })()
    return () => { active = false }
  }, [refresh])

  useEffect(() => {
    const theme = user?.preferences?.theme || 'dark'
    document.documentElement.dataset.theme = theme
  }, [user])

  const login = useCallback(async (email: string, password: string) => {
    const data = await api('/api/auth/login', { method: 'POST', body: { email, password } })
    setCsrfToken(data.csrf_token)
    setUser(data.user)
    setGoogleEnabled(Boolean(data.google_enabled))
  }, [])

  const register = useCallback(async (email: string, password: string, name: string) => {
    const data = await api('/api/auth/register', { method: 'POST', body: { email, password, name } })
    setCsrfToken(data.csrf_token)
    setUser(data.user)
    return { verification: data.verification }
  }, [])

  const logout = useCallback(async () => {
    try {
      await api('/api/auth/logout', { method: 'POST' })
    } catch { /* session may already be gone */ }
    setCsrfToken(null)
    setUser(null)
  }, [])

  const value = useMemo<AuthState>(() => ({ user, loading, googleEnabled, appName, login, register, logout, refresh, setUser }), [user, loading, googleEnabled, appName, login, register, logout, refresh])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}

export function ProtectedRoute({ children, requireAdmin = false }: { children: ReactNode; requireAdmin?: boolean }) {
  const { user, loading } = useAuth()
  const location = useLocation()
  if (loading) return <div className="page-loader"><div className="spinner" /><span>Loading workspace…</span></div>
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  if (requireAdmin && user.role !== 'admin') {
    return (
      <div className="page-loader">
        <div className="card empty-state">
          <h2>Administrator access required</h2>
          <p className="muted">This area is protected by backend role-based access control. Your account does not have the administrator role.</p>
          <a className="btn" href="/app/dashboard">Return to your dashboard</a>
        </div>
      </div>
    )
  }
  return <>{children}</>
}
