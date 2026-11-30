import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import { formatDateTime, formatNumber } from '../../lib/format'
import { queryKeys } from '../../lib/query-keys'
import type { SettingsData } from '../../types/settings'
import type { JobStatus, SyncTriggerResponse } from '../../types/sync'
import { Alert } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'

export function SyncControlPanel() {
  const queryClient = useQueryClient()
  const { auth } = useAuth()
  const [feedback, setFeedback] = useState<{ variant: 'success' | 'danger'; message: string } | null>(
    null
  )

  const { data: status } = useQuery<JobStatus>({
    queryKey: queryKeys.syncStatus,
    queryFn: () => apiClient<JobStatus>('/api/sync/status'),
    refetchInterval: 8000,
  })

  const { data: settings } = useQuery<SettingsData>({
    queryKey: queryKeys.settings,
    queryFn: () => apiClient<SettingsData>('/api/settings'),
    staleTime: 30000,
  })

  useEffect(() => {
    if (!feedback || feedback.variant !== 'success') return
    const timer = window.setTimeout(() => setFeedback(null), 6000)
    return () => window.clearTimeout(timer)
  }, [feedback])

  const syncMutation = useMutation<SyncTriggerResponse, Error>({
    mutationFn: () => apiClient<SyncTriggerResponse>('/api/sync/trigger', { method: 'POST' }),
    onSuccess: (data) => {
      setFeedback({ variant: 'success', message: data.message })
      void queryClient.invalidateQueries({ queryKey: queryKeys.syncStatus })
      void queryClient.invalidateQueries({ queryKey: queryKeys.opportunities })
      void queryClient.invalidateQueries({ queryKey: queryKeys.reviewProposals })
      void queryClient.invalidateQueries({ queryKey: queryKeys.analyticsFunnel })
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings })
    },
    onError: (err) => {
      setFeedback({ variant: 'danger', message: err.message || 'Mailbox sync failed' })
    },
  })

  const timeZone = settings?.timezone || auth?.timezone || 'UTC'
  const isSyncing = syncMutation.isPending || status?.sync_status === 'syncing'
  const sourceLabel = settings?.has_google_credentials
    ? settings.mailbox_email || 'Gmail connected'
    : settings?.is_demo_mode
    ? 'Demo fixtures'
    : 'Offline fixtures'

  const lastSyncedLabel = status?.last_synced_at
    ? `Last synced ${formatDateTime(status.last_synced_at, timeZone)}`
    : 'Not synced yet'

  const activeQueueCount = (status?.queued_jobs ?? 0) + (status?.running_jobs ?? 0)

  return (
    <div className="space-y-3">
      <div className="flex flex-col gap-3 rounded-xl border border-border bg-surface px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <span className="font-medium text-ink">{sourceLabel}</span>
          <span className="text-border-strong" aria-hidden="true">
            ·
          </span>
          <span className="text-ink-secondary tabular-nums">{lastSyncedLabel}</span>
          {activeQueueCount > 0 && (
            <>
              <span className="text-border-strong" aria-hidden="true">
                ·
              </span>
              <span className="text-primary font-medium tabular-nums">
                {formatNumber(activeQueueCount)} processing
              </span>
            </>
          )}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <Button
            variant="secondary"
            size="sm"
            isLoading={isSyncing}
            loadingText="Syncing…"
            leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
            onClick={() => syncMutation.mutate()}
          >
            Sync now
          </Button>
        </div>
      </div>

      {(status?.sync_error || (status?.failed_jobs ?? 0) > 0) && (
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
          {status?.sync_error ||
            `${formatNumber(status?.failed_jobs ?? 0)} background processing job(s) failed.`}
        </Alert>
      )}

      {feedback && (
        <Alert variant={feedback.variant} onDismiss={() => setFeedback(null)}>
          {feedback.message}
        </Alert>
      )}
    </div>
  )
}
