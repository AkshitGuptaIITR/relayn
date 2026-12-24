import { Suspense, lazy, useEffect, useState, type KeyboardEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Inbox, RefreshCw } from 'lucide-react'
import { apiClient } from '../../lib/api'
import { cn } from '../../lib/cn'
import { formatNumber } from '../../lib/format'
import { queryKeys, refreshCareerData } from '../../lib/query-keys'
import type { PipelineAnalytics } from '../../types/career'
import type { JobStatus, SyncTriggerResponse } from '../../types/sync'
import { Alert } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { EmptyState } from '../../components/ui/empty-state'
import { Skeleton } from '../../components/ui/skeleton'
import { TodayPanel } from '../today/today-panel'

const PipelineAnalyticsDashboard = lazy(() =>
  import('./pipeline-analytics-dashboard').then((mod) => ({
    default: mod.PipelineAnalyticsDashboard,
  })),
)

type DashboardTab = 'today' | 'analytics'

export function DashboardPage() {
  const queryClient = useQueryClient()
  const [searchParams, setSearchParams] = useSearchParams()

  const activeTab: DashboardTab = searchParams.get('tab') === 'analytics' ? 'analytics' : 'today'

  const [syncFeedback, setSyncFeedback] = useState<{
    variant: 'success' | 'danger'
    message: string
  } | null>(null)

  const { data: syncStatus } = useQuery<JobStatus>({
    queryKey: queryKeys.syncStatus,
    queryFn: () => apiClient<JobStatus>('/api/sync/status'),
    refetchInterval: 8000,
  })

  const {
    data: analytics,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<PipelineAnalytics>({
    queryKey: queryKeys.analyticsFunnel,
    queryFn: () => apiClient<PipelineAnalytics>('/api/career/analytics/funnel'),
    refetchInterval: 10000,
  })

  useEffect(() => {
    if (!syncFeedback || syncFeedback.variant !== 'success') return
    const timer = window.setTimeout(() => setSyncFeedback(null), 6000)
    return () => window.clearTimeout(timer)
  }, [syncFeedback])

  const syncMutation = useMutation<SyncTriggerResponse, Error>({
    mutationFn: () => apiClient<SyncTriggerResponse>('/api/sync/trigger', { method: 'POST' }),
    onSuccess: (data) => {
      setSyncFeedback({ variant: 'success', message: data.message })
      void refreshCareerData(queryClient)
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings })
    },
    onError: (err) => {
      setSyncFeedback({ variant: 'danger', message: err.message || 'Unable to sync mailbox.' })
    },
  })

  const setActiveTab = (tab: DashboardTab) => {
    const next = new URLSearchParams(searchParams)
    if (tab === 'today') {
      next.delete('tab')
    } else {
      next.set('tab', tab)
    }
    setSearchParams(next, { replace: true })
  }

  const handleTabKeyDown = (event: KeyboardEvent<HTMLButtonElement>, current: DashboardTab) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
    event.preventDefault()
    const nextTab: DashboardTab = current === 'today' ? 'analytics' : 'today'
    setActiveTab(nextTab)
    document.getElementById(`dashboard-tab-${nextTab}`)?.focus()
  }

  const activeQueueCount = (syncStatus?.queued_jobs ?? 0) + (syncStatus?.running_jobs ?? 0)
  const isSyncing = syncMutation.isPending || syncStatus?.sync_status === 'syncing'
  const hasSyncAttention = Boolean(syncStatus?.sync_error || (syncStatus?.failed_jobs ?? 0) > 0)
  const summary = analytics?.summary

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      {/* Page Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">
            {activeTab === 'today' ? 'Today' : 'Analytics'}
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            {activeTab === 'today'
              ? 'What to do now, what is coming up and what happened.'
              : 'Which channels and stages work, and where applications stop.'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 self-start sm:self-auto">
          <Button
            variant="secondary"
            size="sm"
            isLoading={isSyncing}
            loadingText={
              activeQueueCount > 0 ? `Syncing (${formatNumber(activeQueueCount)})…` : 'Syncing…'
            }
            leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
            onClick={() => syncMutation.mutate()}
          >
            Sync now
          </Button>
          <Link
            to="/opportunities"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-primary hover:text-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
          >
            <span>Open full pipeline</span>
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>
      </div>

      {/* Conditional Sync & Action Feedback */}
      {hasSyncAttention && (
        <Alert
          variant="danger"
          title="Mailbox synchronization needs attention"
          action={
            <Link
              to="/settings"
              className="text-xs font-semibold underline hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-danger rounded"
            >
              View Settings
            </Link>
          }
        >
          {syncStatus?.sync_error ||
            `${formatNumber(syncStatus?.failed_jobs ?? 0)} background processing job(s) failed.`}
        </Alert>
      )}

      {syncFeedback && (
        <Alert variant={syncFeedback.variant} onDismiss={() => setSyncFeedback(null)}>
          {syncFeedback.message}
        </Alert>
      )}

      {isLoading && (
        <div className="space-y-6" role="status" aria-live="polite" aria-label="Loading overview">
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-24 w-full" />
          </div>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <Skeleton className="h-72 w-full lg:col-span-7" />
            <Skeleton className="h-72 w-full lg:col-span-5" />
          </div>
        </div>
      )}

      {isError && (
        <Alert
          variant="danger"
          title="Could not load career overview"
          action={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void refetch()}
              leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
            >
              Retry
            </Button>
          }
        >
          {error instanceof Error ? error.message : 'Unable to fetch analytics from the server.'}
        </Alert>
      )}

      {!isLoading && !isError && analytics && summary && summary.total_opportunities === 0 && (
        <EmptyState
          icon={<Inbox className="h-6 w-6" />}
          title="Your career pipeline is ready for its first sync"
          description="Connect your Gmail account in Settings for live job tracking, or trigger a sync now to ingest the bundled synthetic engineering demo emails."
          action={
            <>
              <Button
                variant="primary"
                isLoading={isSyncing}
                loadingText="Syncing…"
                leftIcon={<RefreshCw className="h-4 w-4" />}
                onClick={() => syncMutation.mutate()}
              >
                Sync Mailbox Now
              </Button>
              <Link
                to="/settings"
                className="inline-flex min-h-10 items-center justify-center rounded-lg border border-border bg-surface px-4 py-2 text-sm font-medium text-ink transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                Configure Gmail
              </Link>
            </>
          }
        />
      )}

      {!isLoading && !isError && analytics && summary && summary.total_opportunities > 0 && (
        <div className="space-y-6">
          {/* Today vs Analytics Tab Bar */}
          <div
            role="tablist"
            aria-label="Overview sections"
            className="flex items-center gap-6 border-b border-border"
          >
            <button
              id="dashboard-tab-today"
              type="button"
              role="tab"
              aria-selected={activeTab === 'today'}
              aria-controls="dashboard-panel-today"
              tabIndex={activeTab === 'today' ? 0 : -1}
              onClick={() => setActiveTab('today')}
              onKeyDown={(e) => handleTabKeyDown(e, 'today')}
              className={cn(
                'min-h-10 border-b-2 px-1 pb-2.5 text-sm font-medium transition-colors cursor-pointer',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded-t',
                activeTab === 'today'
                  ? 'border-primary text-ink'
                  : 'border-transparent text-ink-muted hover:text-ink',
              )}
            >
              Today
            </button>
            <button
              id="dashboard-tab-analytics"
              type="button"
              role="tab"
              aria-selected={activeTab === 'analytics'}
              aria-controls="dashboard-panel-analytics"
              tabIndex={activeTab === 'analytics' ? 0 : -1}
              onClick={() => setActiveTab('analytics')}
              onKeyDown={(e) => handleTabKeyDown(e, 'analytics')}
              className={cn(
                'min-h-10 border-b-2 px-1 pb-2.5 text-sm font-medium transition-colors cursor-pointer',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded-t',
                activeTab === 'analytics'
                  ? 'border-primary text-ink'
                  : 'border-transparent text-ink-muted hover:text-ink',
              )}
            >
              Analytics
            </button>
          </div>

          {activeTab === 'today' ? (
            <div id="dashboard-panel-today" role="tabpanel" aria-labelledby="dashboard-tab-today">
              <TodayPanel />
            </div>
          ) : (
            <div
              id="dashboard-panel-analytics"
              role="tabpanel"
              aria-labelledby="dashboard-tab-analytics"
            >
              <Suspense
                fallback={
                  <div className="space-y-6" role="status" aria-live="polite" aria-label="Loading analytics">
                    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
                      <Skeleton className="h-72 w-full lg:col-span-6" />
                      <Skeleton className="h-72 w-full lg:col-span-6" />
                    </div>
                    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
                      <Skeleton className="h-64 w-full lg:col-span-6" />
                      <Skeleton className="h-64 w-full lg:col-span-6" />
                    </div>
                  </div>
                }
              >
                <PipelineAnalyticsDashboard analytics={analytics} />
              </Suspense>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
