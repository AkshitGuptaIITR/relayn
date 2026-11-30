import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight,
  Calendar,
  Check,
  Clock,
  ExternalLink,
  Inbox,
  RefreshCw,
  Video,
} from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import {
  formatDate,
  formatDateTime,
  formatNumber,
  formatPercent,
  sanitizeExternalUrl,
} from '../../lib/format'
import { queryKeys } from '../../lib/query-keys'
import type { PipelineAnalytics } from '../../types/career'
import type { SyncTriggerResponse } from '../../types/sync'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card'
import { EmptyState } from '../../components/ui/empty-state'
import { Skeleton } from '../../components/ui/skeleton'
import { SyncControlPanel } from '../sync/sync-control-panel'
import { PipelineAnalyticsDashboard } from './pipeline-analytics-dashboard'

export function DashboardPage() {
  const queryClient = useQueryClient()
  const { auth } = useAuth()
  const timeZone = auth?.timezone || 'UTC'
  const [actionError, setActionError] = useState<string | null>(null)
  const [resolvingTaskId, setResolvingTaskId] = useState<string | null>(null)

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

  const resolveTaskMutation = useMutation({
    mutationFn: (taskId: string) =>
      apiClient(`/api/career/follow-ups/${taskId}/resolve?action=completed`, { method: 'POST' }),
    onMutate: (taskId) => {
      setActionError(null)
      setResolvingTaskId(taskId)
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.analyticsFunnel })
      void queryClient.invalidateQueries({ queryKey: queryKeys.opportunities })
      void queryClient.invalidateQueries({ queryKey: queryKeys.followUps })
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : 'Unable to complete follow-up task.')
    },
    onSettled: () => {
      setResolvingTaskId(null)
    },
  })

  const triggerInitialSyncMutation = useMutation<SyncTriggerResponse, Error>({
    mutationFn: () => apiClient<SyncTriggerResponse>('/api/sync/trigger', { method: 'POST' }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.syncStatus })
      void queryClient.invalidateQueries({ queryKey: queryKeys.analyticsFunnel })
      void queryClient.invalidateQueries({ queryKey: queryKeys.opportunities })
      void queryClient.invalidateQueries({ queryKey: queryKeys.reviewProposals })
    },
    onError: (err) => {
      setActionError(err.message || 'Unable to sync mailbox.')
    },
  })

  const summary = analytics?.summary

  return (
    <div className="mx-auto max-w-6xl space-y-8">
      {/* Page Header */}
      <div className="space-y-4">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">
              Career Overview
            </h1>
            <p className="mt-1 text-sm text-ink-muted">
              Today&apos;s interviews, pending follow-ups, and verified pipeline conversion.
            </p>
          </div>
          <Link
            to="/opportunities"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-primary hover:text-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded self-start sm:self-auto"
          >
            <span>Open full pipeline</span>
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>

        <SyncControlPanel />
      </div>

      {actionError && (
        <Alert variant="danger" onDismiss={() => setActionError(null)}>
          {actionError}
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
                isLoading={triggerInitialSyncMutation.isPending}
                loadingText="Syncing…"
                leftIcon={<RefreshCw className="h-4 w-4" />}
                onClick={() => triggerInitialSyncMutation.mutate()}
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
        <>
          {/* Restrained Overview Metrics Strip */}
          <section aria-label="Key metrics" className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <Link
              to="/opportunities"
              className="rounded-xl border border-border bg-surface p-4 transition-colors hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              <div className="text-xs font-medium text-ink-muted">Active Pipeline</div>
              <div className="mt-1.5 text-2xl font-semibold text-ink tabular-nums">
                {formatNumber(summary.active_pipeline)}
              </div>
              <div className="mt-1 text-xs text-ink-secondary tabular-nums">
                {formatNumber(summary.total_opportunities)} total tracked
              </div>
            </Link>

            <Link
              to="/opportunities?status=interviewing"
              className="rounded-xl border border-border bg-surface p-4 transition-colors hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              <div className="text-xs font-medium text-ink-muted">Active Interview Loops</div>
              <div className="mt-1.5 text-2xl font-semibold text-interview tabular-nums">
                {formatNumber(summary.active_interviews_count)}
              </div>
              <div className="mt-1 text-xs text-ink-secondary tabular-nums">
                {formatNumber(summary.upcoming_interviews_count)} upcoming scheduled
              </div>
            </Link>

            <Link
              to="/follow-ups"
              className="rounded-xl border border-border bg-surface p-4 transition-colors hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              <div className="text-xs font-medium text-ink-muted">Pending Follow-ups</div>
              <div
                className={`mt-1.5 text-2xl font-semibold tabular-nums ${
                  summary.overdue_follow_ups_count > 0 ? 'text-warning' : 'text-ink'
                }`}
              >
                {formatNumber(summary.pending_follow_ups_count)}
              </div>
              <div className="mt-1 text-xs text-ink-secondary tabular-nums">
                {summary.overdue_follow_ups_count > 0
                  ? `${formatNumber(summary.overdue_follow_ups_count)} overdue`
                  : 'All on schedule'}
              </div>
            </Link>

            <Link
              to="/opportunities?status=offer"
              className="rounded-xl border border-border bg-surface p-4 transition-colors hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              <div className="text-xs font-medium text-ink-muted">Offers Received</div>
              <div
                className={`mt-1.5 text-2xl font-semibold tabular-nums ${
                  summary.offers_count > 0 ? 'text-offer' : 'text-ink'
                }`}
              >
                {formatNumber(summary.offers_count)}
              </div>
              <div className="mt-1 text-xs text-ink-secondary tabular-nums">
                {formatPercent(summary.offer_rate)} overall offer rate
              </div>
            </Link>
          </section>

          {/* Daily Briefing & Priority Actions */}
          <section aria-labelledby="briefing-heading" className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            <div className="space-y-6 lg:col-span-7">
              {/* Priority Follow-ups */}
              <Card>
                <CardHeader className="flex-row items-center justify-between space-y-0">
                  <div>
                    <CardTitle id="briefing-heading">Today&apos;s Priority Follow-ups</CardTitle>
                    <CardDescription>
                      Outstanding replies, assessments, and offer decisions.
                    </CardDescription>
                  </div>
                  <Link
                    to="/follow-ups"
                    className="text-xs font-medium text-primary hover:text-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                  >
                    View all
                  </Link>
                </CardHeader>
                <CardContent className="p-0">
                  {analytics.priority_follow_ups.length === 0 ? (
                    <div className="px-5 py-8 text-center text-sm text-ink-muted">
                      No pending follow-ups right now.
                    </div>
                  ) : (
                    <ul className="divide-y divide-border">
                      {analytics.priority_follow_ups.map((task) => (
                        <li
                          key={task.id}
                          className="flex items-center justify-between gap-3 px-5 py-3.5"
                        >
                          <div className="min-w-0">
                            <Link
                              to={`/opportunities/${task.opportunity_id}`}
                              className="block truncate text-sm font-medium text-ink hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                            >
                              {task.title}
                            </Link>
                            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-muted tabular-nums">
                              <span>
                                {task.company_name} · {task.role_title}
                              </span>
                              <span aria-hidden="true">·</span>
                              <span
                                className={
                                  task.is_overdue
                                    ? 'font-medium text-danger inline-flex items-center gap-1'
                                    : 'inline-flex items-center gap-1'
                                }
                              >
                                <Clock className="h-3 w-3" aria-hidden="true" />
                                Due {formatDate(task.due_date, timeZone)}
                              </span>
                            </div>
                          </div>

                          <Button
                            variant="secondary"
                            size="sm"
                            isLoading={resolvingTaskId === task.id}
                            loadingText="Saving…"
                            leftIcon={<Check className="h-3.5 w-3.5" />}
                            onClick={() => resolveTaskMutation.mutate(task.id)}
                          >
                            Done
                          </Button>
                        </li>
                      ))}
                    </ul>
                  )}
                </CardContent>
              </Card>

              {/* Upcoming Interviews & Deadlines */}
              <Card>
                <CardHeader>
                  <CardTitle>Upcoming Interviews & Deadlines</CardTitle>
                  <CardDescription>
                    Scheduled rounds, assessment due dates, and meeting links.
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-0">
                  {analytics.upcoming_milestones.length === 0 ? (
                    <div className="px-5 py-8 text-center text-sm text-ink-muted">
                      No upcoming interview rounds or deadlines scheduled.
                    </div>
                  ) : (
                    <ul className="divide-y divide-border">
                      {analytics.upcoming_milestones.map((m) => {
                        const safeMeetingUrl = sanitizeExternalUrl(m.meeting_url)
                        const dateLabel = m.scheduled_at
                          ? formatDateTime(m.scheduled_at, timeZone)
                          : m.scheduled_date
                          ? formatDate(m.scheduled_date, timeZone)
                          : 'Time TBD'

                        return (
                          <li
                            key={m.id}
                            className="flex flex-col gap-2 px-5 py-3.5 sm:flex-row sm:items-center sm:justify-between"
                          >
                            <div className="min-w-0">
                              <Link
                                to={`/opportunities/${m.opportunity_id}`}
                                className="block truncate text-sm font-medium text-ink hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                              >
                                {m.company_name} — {m.title}
                              </Link>
                              <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-muted tabular-nums">
                                <span className="inline-flex items-center gap-1">
                                  <Calendar className="h-3 w-3" aria-hidden="true" />
                                  {dateLabel}
                                </span>
                                {m.is_time_uncertain && (
                                  <Badge variant="warning">Time pending</Badge>
                                )}
                                {m.round_category && (
                                  <Badge variant="interview">
                                    {m.round_category.replace(/_/g, ' ')}
                                  </Badge>
                                )}
                              </div>
                            </div>

                            {safeMeetingUrl && (
                              <a
                                href={safeMeetingUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-lg border border-interview-border bg-interview-tint px-3 py-1.5 text-xs font-medium text-interview transition-colors hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-interview"
                              >
                                <Video className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>Join call</span>
                                <ExternalLink className="h-3 w-3" aria-hidden="true" />
                              </a>
                            )}
                          </li>
                        )
                      })}
                    </ul>
                  )}
                </CardContent>
              </Card>
            </div>

            {/* Right Column: Review Alert + Recent Activity */}
            <div className="space-y-6 lg:col-span-5">
              {summary.pending_reviews_count > 0 && (
                <Alert
                  variant="warning"
                  title={`${formatNumber(summary.pending_reviews_count)} item${
                    summary.pending_reviews_count === 1 ? '' : 's'
                  } awaiting review`}
                  action={
                    <Link
                      to="/review"
                      className="text-xs font-semibold underline hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-warning rounded"
                    >
                      Review now
                    </Link>
                  }
                >
                  Low-confidence or ambiguous email updates were quarantined for your confirmation.
                </Alert>
              )}

              <Card>
                <CardHeader>
                  <CardTitle>Recent Activity</CardTitle>
                  <CardDescription>Latest state transitions extracted from email.</CardDescription>
                </CardHeader>
                <CardContent className="p-0">
                  {analytics.recent_activity.length === 0 ? (
                    <div className="px-5 py-8 text-center text-sm text-ink-muted">
                      No pipeline events recorded yet.
                    </div>
                  ) : (
                    <ul className="divide-y divide-border">
                      {analytics.recent_activity.map((ev) => (
                        <li key={ev.id} className="px-5 py-3.5 space-y-1">
                          <div className="flex items-baseline justify-between gap-2">
                            <Link
                              to={`/opportunities/${ev.opportunity_id}`}
                              className="truncate text-sm font-medium text-ink hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                            >
                              {ev.company_name}
                            </Link>
                            <span className="shrink-0 text-xs text-ink-muted tabular-nums">
                              {formatDate(ev.occurred_at, timeZone)}
                            </span>
                          </div>
                          <p className="text-xs text-ink-secondary leading-relaxed">{ev.summary}</p>
                        </li>
                      ))}
                    </ul>
                  )}
                </CardContent>
              </Card>
            </div>
          </section>

          {/* Option S1 Honest Pipeline Analytics */}
          <PipelineAnalyticsDashboard analytics={analytics} />
        </>
      )}
    </div>
  )
}
