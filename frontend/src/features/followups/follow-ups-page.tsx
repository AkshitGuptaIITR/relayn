import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, CheckSquare, Clock, RefreshCw, X } from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import { cn } from '../../lib/cn'
import { formatDate, formatNumber } from '../../lib/format'
import { queryKeys } from '../../lib/query-keys'
import { STAGE_META } from '../../lib/stage-meta'
import type { FollowUpDirectoryItem } from '../../types/career'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card'
import { EmptyState } from '../../components/ui/empty-state'
import { Skeleton } from '../../components/ui/skeleton'

type TabKey = 'pending' | 'resolved'

export function FollowUpsPage() {
  const queryClient = useQueryClient()
  const { auth } = useAuth()
  const timeZone = auth?.timezone || 'UTC'

  const [activeTab, setActiveTab] = useState<TabKey>('pending')
  const [actionError, setActionError] = useState<string | null>(null)
  const [resolvingKey, setResolvingKey] = useState<string | null>(null)

  const {
    data: tasks = [],
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<FollowUpDirectoryItem[]>({
    queryKey: queryKeys.followUps,
    queryFn: () => apiClient<FollowUpDirectoryItem[]>('/api/career/follow-ups'),
    refetchInterval: 10000,
  })

  const resolveMutation = useMutation({
    mutationFn: ({
      taskId,
      action,
    }: {
      taskId: string
      opportunityId: string
      action: 'completed' | 'dismissed'
    }) => apiClient(`/api/career/follow-ups/${taskId}/resolve?action=${action}`, { method: 'POST' }),
    onMutate: ({ taskId, action }) => {
      setActionError(null)
      setResolvingKey(`${taskId}:${action}`)
    },
    onSuccess: (_data, vars) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.followUps })
      void queryClient.invalidateQueries({ queryKey: queryKeys.opportunities })
      void queryClient.invalidateQueries({ queryKey: queryKeys.analyticsFunnel })
      void queryClient.invalidateQueries({ queryKey: queryKeys.opportunity(vars.opportunityId) })
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : 'Unable to update follow-up task.')
    },
    onSettled: () => {
      setResolvingKey(null)
    },
  })

  const { overdueTasks, upcomingTasks, resolvedTasks } = useMemo(() => {
    const overdue: FollowUpDirectoryItem[] = []
    const upcoming: FollowUpDirectoryItem[] = []
    const resolved: FollowUpDirectoryItem[] = []

    for (const task of tasks) {
      if (task.status === 'pending') {
        if (task.is_overdue) overdue.push(task)
        else upcoming.push(task)
      } else {
        resolved.push(task)
      }
    }

    return { overdueTasks: overdue, upcomingTasks: upcoming, resolvedTasks: resolved }
  }, [tasks])

  const pendingCount = overdueTasks.length + upcomingTasks.length

  const renderTaskRow = (task: FollowUpDirectoryItem) => {
    const stage = STAGE_META[task.opportunity_status] ?? {
      label: task.opportunity_status,
      variant: 'neutral' as const,
    }
    const isCompleting = resolvingKey === `${task.id}:completed`
    const isDismissing = resolvingKey === `${task.id}:dismissed`
    const isResolved = task.status !== 'pending'

    return (
      <li key={task.id} className="flex flex-col gap-3 p-5 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 space-y-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to={`/opportunities/${task.opportunity_id}`}
              className="text-sm font-semibold text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
            >
              {task.company_name} — {task.role_title}
            </Link>
            <Badge variant={stage.variant} dot>
              {stage.label}
            </Badge>
          </div>

          <div
            className={cn(
              'text-sm font-medium',
              isResolved ? 'line-through text-ink-muted' : 'text-ink'
            )}
          >
            {task.title}
          </div>

          {task.description && (
            <p className="text-xs text-ink-secondary leading-relaxed max-w-2xl">
              {task.description}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
            <span
              className={cn(
                'inline-flex items-center gap-1',
                task.is_overdue ? 'font-semibold text-danger' : 'text-ink-muted'
              )}
            >
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              Due {formatDate(task.due_date, timeZone)}
            </span>
            {task.is_overdue && <Badge variant="danger">Overdue</Badge>}
            {isResolved && (
              <Badge variant="neutral">
                {task.status === 'completed' ? 'Completed' : 'Dismissed'}
              </Badge>
            )}
          </div>
        </div>

        {task.status === 'pending' && (
          <div className="flex items-center gap-2 shrink-0">
            <Button
              variant="secondary"
              size="sm"
              isLoading={isCompleting}
              disabled={isDismissing}
              leftIcon={<Check className="h-3.5 w-3.5" />}
              onClick={() =>
                resolveMutation.mutate({
                  taskId: task.id,
                  opportunityId: task.opportunity_id,
                  action: 'completed',
                })
              }
            >
              Complete
            </Button>
            <Button
              variant="ghost"
              size="sm"
              isLoading={isDismissing}
              disabled={isCompleting}
              leftIcon={<X className="h-3.5 w-3.5" />}
              onClick={() =>
                resolveMutation.mutate({
                  taskId: task.id,
                  opportunityId: task.opportunity_id,
                  action: 'dismissed',
                })
              }
            >
              Dismiss
            </Button>
          </div>
        )}
      </li>
    )
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">
            Follow-ups & Commitments
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Availability replies, take-home deadlines, and recruiter follow-ups extracted from threads.
          </p>
        </div>

        <div role="tablist" aria-label="Follow-up status" className="inline-flex rounded-lg border border-border bg-rail p-1 self-start sm:self-auto">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'pending'}
            onClick={() => setActiveTab('pending')}
            className={cn(
              'inline-flex min-h-9 items-center gap-2 rounded-md px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
              activeTab === 'pending'
                ? 'bg-surface text-ink border border-border'
                : 'text-ink-secondary hover:text-ink border border-transparent'
            )}
          >
            <span>Pending</span>
            <span className="text-ink-muted tabular-nums">{formatNumber(pendingCount)}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'resolved'}
            onClick={() => setActiveTab('resolved')}
            className={cn(
              'inline-flex min-h-9 items-center gap-2 rounded-md px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
              activeTab === 'resolved'
                ? 'bg-surface text-ink border border-border'
                : 'text-ink-secondary hover:text-ink border border-transparent'
            )}
          >
            <span>Completed & Dismissed</span>
            <span className="text-ink-muted tabular-nums">
              {formatNumber(resolvedTasks.length)}
            </span>
          </button>
        </div>
      </div>

      {actionError && (
        <Alert variant="danger" onDismiss={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}

      {isLoading && (
        <div className="space-y-3" role="status" aria-live="polite" aria-label="Loading follow-ups">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      )}

      {isError && (
        <Alert
          variant="danger"
          title="Could not load follow-up tasks"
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
          {error instanceof Error ? error.message : 'Unable to fetch follow-ups.'}
        </Alert>
      )}

      {!isLoading && !isError && activeTab === 'pending' && pendingCount === 0 && (
        <EmptyState
          icon={<CheckSquare className="h-5 w-5" />}
          title="No pending follow-ups"
          description="You are caught up on recruiter replies, take-home deadlines, and offer check-ins."
          action={
            <Link
              to="/opportunities"
              className="inline-flex min-h-10 items-center justify-center rounded-lg border border-border bg-surface px-4 py-2 text-sm font-medium text-ink hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
            >
              Browse pipeline
            </Link>
          }
        />
      )}

      {!isLoading && !isError && activeTab === 'pending' && pendingCount > 0 && (
        <div className="space-y-6">
          {overdueTasks.length > 0 && (
            <Card>
              <CardHeader className="flex-row items-center justify-between space-y-0">
                <div>
                  <CardTitle>Overdue</CardTitle>
                  <CardDescription>Past target date and waiting on a response.</CardDescription>
                </div>
                <Badge variant="danger" dot>
                  {formatNumber(overdueTasks.length)} overdue
                </Badge>
              </CardHeader>
              <CardContent className="p-0">
                <ul className="divide-y divide-border">{overdueTasks.map(renderTaskRow)}</ul>
              </CardContent>
            </Card>
          )}

          {upcomingTasks.length > 0 && (
            <Card>
              <CardHeader className="flex-row items-center justify-between space-y-0">
                <div>
                  <CardTitle>Due Soon</CardTitle>
                  <CardDescription>Upcoming actions ordered by due date.</CardDescription>
                </div>
                <Badge variant="warning" dot>
                  {formatNumber(upcomingTasks.length)} pending
                </Badge>
              </CardHeader>
              <CardContent className="p-0">
                <ul className="divide-y divide-border">{upcomingTasks.map(renderTaskRow)}</ul>
              </CardContent>
            </Card>
          )}
        </div>
      )}

      {!isLoading && !isError && activeTab === 'resolved' && resolvedTasks.length === 0 && (
        <EmptyState
          icon={<Check className="h-5 w-5" />}
          title="No completed or dismissed tasks yet"
          description="Follow-ups you complete or dismiss appear here as a reference log."
        />
      )}

      {!isLoading && !isError && activeTab === 'resolved' && resolvedTasks.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Resolved History</CardTitle>
            <CardDescription>Completed and dismissed follow-up items.</CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            <ul className="divide-y divide-border">{resolvedTasks.map(renderTaskRow)}</ul>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
