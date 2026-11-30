import { lazy, Suspense } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useParams } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AuthProvider } from './app/auth-context'
import { AppLayout } from './app/app-layout'
import { ProtectedRoute } from './app/protected-route'
import { ErrorBoundary } from './components/error-boundary'
import { Skeleton } from './components/ui/skeleton'

const LoginPage = lazy(() =>
  import('./features/auth/login-page').then((m) => ({ default: m.LoginPage }))
)
const DashboardPage = lazy(() =>
  import('./features/dashboard/dashboard-page').then((m) => ({ default: m.DashboardPage }))
)
const OpportunityList = lazy(() =>
  import('./features/opportunities/opportunity-list').then((m) => ({ default: m.OpportunityList }))
)
const OpportunityDetailView = lazy(() =>
  import('./features/opportunities/opportunity-detail').then((m) => ({
    default: m.OpportunityDetailView,
  }))
)
const ReviewQueuePage = lazy(() =>
  import('./features/review/review-queue-page').then((m) => ({ default: m.ReviewQueuePage }))
)
const FollowUpsPage = lazy(() =>
  import('./features/followups/follow-ups-page').then((m) => ({ default: m.FollowUpsPage }))
)
const ContactsPage = lazy(() =>
  import('./features/contacts/contacts-page').then((m) => ({ default: m.ContactsPage }))
)
const SettingsPage = lazy(() =>
  import('./features/settings/settings-page').then((m) => ({ default: m.SettingsPage }))
)

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

function RouteFallback() {
  return (
    <div className="space-y-4 py-4" role="status" aria-live="polite" aria-label="Loading view">
      <Skeleton className="h-8 w-56" />
      <Skeleton className="h-32 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  )
}

function OpportunitiesPage() {
  const { opportunityId } = useParams<{ opportunityId: string }>()

  if (opportunityId) {
    return <OpportunityDetailView opportunityId={opportunityId} />
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">
          Opportunities & Pipeline
        </h1>
        <p className="mt-1 text-sm text-ink-muted">
          Track formal applications separately from inbound recruiter leads and interview loops.
        </p>
      </div>

      <OpportunityList />
    </div>
  )
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <ErrorBoundary>
            <Suspense fallback={<RouteFallback />}>
              <Routes>
                <Route path="/login" element={<LoginPage />} />
                <Route element={<ProtectedRoute />}>
                  <Route element={<AppLayout />}>
                    <Route path="/" element={<DashboardPage />} />
                    <Route path="/opportunities" element={<OpportunitiesPage />} />
                    <Route path="/opportunities/:opportunityId" element={<OpportunitiesPage />} />
                    <Route path="/review" element={<ReviewQueuePage />} />
                    <Route path="/follow-ups" element={<FollowUpsPage />} />
                    <Route path="/contacts" element={<ContactsPage />} />
                    <Route path="/settings" element={<SettingsPage />} />
                  </Route>
                </Route>
                <Route path="*" element={<Navigate to="/" replace />} />
              </Routes>
            </Suspense>
          </ErrorBoundary>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  )
}

export default App
