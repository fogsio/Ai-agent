import { Navigate, Route, Routes } from 'react-router-dom'
import { ProtectedRoute } from './auth'
import AppLayout from './components/Layout'
import Landing from './pages/Landing'
import {
  AuthCallbackPage, ForgotPasswordPage, LoginPage, PolicyPage, RegisterPage, ResetPasswordPage, VerifyEmailPage,
} from './pages/AuthPages'
import Dashboard from './pages/Dashboard'
import Workspace from './pages/Workspace'
import MemoryCenter from './pages/MemoryCenter'
import Tasks from './pages/Tasks'
import Skills from './pages/Skills'
import Tools from './pages/Tools'
import Approvals from './pages/Approvals'
import PrivacyCenter from './pages/PrivacyCenter'
import Settings from './pages/Settings'
import AdminLayout from './pages/admin/AdminLayout'
import AdminOverview from './pages/admin/AdminOverview'
import AdminUsers from './pages/admin/AdminUsers'
import AdminActivity from './pages/admin/AdminActivity'
import AdminLearning from './pages/admin/AdminLearning'
import AdminModels from './pages/admin/AdminModels'
import AdminExperiments from './pages/admin/AdminExperiments'
import AdminApprovals from './pages/admin/AdminApprovals'
import AdminSystem from './pages/admin/AdminSystem'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/verify-email" element={<VerifyEmailPage />} />
      <Route path="/auth/google/callback" element={<AuthCallbackPage />} />
      <Route path="/privacy-policy" element={<PolicyPage kind="privacy" />} />
      <Route path="/terms" element={<PolicyPage kind="terms" />} />
      <Route path="/app" element={<ProtectedRoute><AppLayout /></ProtectedRoute>}>
        <Route index element={<Navigate to="/app/dashboard" replace />} />
        <Route path="dashboard" element={<Dashboard />} />
        <Route path="workspace" element={<Workspace />} />
        <Route path="memory" element={<MemoryCenter />} />
        <Route path="tasks" element={<Tasks />} />
        <Route path="skills" element={<Skills />} />
        <Route path="tools" element={<Tools />} />
        <Route path="approvals" element={<Approvals />} />
        <Route path="privacy" element={<PrivacyCenter />} />
        <Route path="settings" element={<Settings />} />
      </Route>
      <Route path="/admin" element={<ProtectedRoute requireAdmin><AdminLayout /></ProtectedRoute>}>
        <Route index element={<Navigate to="/admin/overview" replace />} />
        <Route path="overview" element={<AdminOverview />} />
        <Route path="users" element={<AdminUsers />} />
        <Route path="activity" element={<AdminActivity />} />
        <Route path="learning" element={<AdminLearning />} />
        <Route path="models" element={<AdminModels />} />
        <Route path="experiments" element={<AdminExperiments />} />
        <Route path="approvals" element={<AdminApprovals />} />
        <Route path="system" element={<AdminSystem />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
