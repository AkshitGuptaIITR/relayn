import { Navigate, Outlet } from 'react-router-dom'
import { Loader2, RefreshCw } from 'lucide-react'
import { useAuth } from './use-auth'
import { Alert } from '../components/ui/alert'
import { Button } from '../components/ui/button'

export function ProtectedRoute() {
  const { auth, isLoading, error, refreshAuth } = useAuth()

  if (isLoading) {
    return (
      <div
        role="status"
        aria-live="polite"
        className="min-h-screen bg-canvas flex flex-col items-center justify-center px-4 text-ink-secondary"
      >
        <Loader2 className="h-7 w-7 animate-spin text-primary mb-3" aria-hidden="true" />
        <p className="text-sm font-medium">Verifying session…</p>
      </div>
    )
  }

  if (error && !auth) {
    return (
      <div className="min-h-screen bg-canvas flex items-center justify-center px-4">
        <div className="w-full max-w-md space-y-4">
          <Alert
            variant="danger"
            title="Unable to reach Relayn server"
            action={
              <Button
                variant="secondary"
                size="sm"
                onClick={() => void refreshAuth()}
                leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
              >
                Retry
              </Button>
            }
          >
            {error}. Verify the backend server is running and try again.
          </Alert>
        </div>
      </div>
    )
  }

  if (!auth?.authenticated) {
    return <Navigate to="/login" replace />
  }

  return <Outlet />
}
