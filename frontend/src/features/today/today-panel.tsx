import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CalendarPlus, RefreshCw, Share2, Video } from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import { cn } from '../../lib/cn'
import { formatDate, formatDateTime, formatNumber, formatTime, relativeDay, sanitizeExternalUrl } from '../../lib/format'
import { queryKeys, refreshCareerData } from '../../lib/query-keys'
import type { Brief, ScheduleItem, WeekStat } from '../../types/planner'
import { Alert } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/card'
import { Skeleton } from '../../components/ui/skeleton'
import { ActionList } from './action-list'
import { RecapCard } from './recap-card'
import { ShareDialog } from './share-dialog'

const REFRESH_MS = 60_000

export function TodayPanel() {
  const [isSharing, setIsSharing] = useState(false)
  const { data: brief, error, refetch } = useQuery<Brief>({
    queryKey: queryKeys.brief,
    queryFn: () => apiClient<Brief>('/api/brief'),
    refetchInterval: REFRESH_MS,
    refetchOnWindowFocus: true,
  })

  if (!brief && error) {
    return (
      <Alert
        variant="danger"
        title="Could not load today's list"
        action={
          <Button
            variant="secondary"
            size="sm"
            leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
            onClick={() => void refetch()}
          >
            Retry
          </Button>
        }
      >
        {error.message}
      </Alert>
    )
  }
  if (!brief) {
    return (
      <div className="space-y-6" role="status" aria-live="polite" aria-label="Loading today">
        <Skeleton className="h-16 w-full" />
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <Skeleton className="h-96 w-full lg:col-span-7" />
          <Skeleton className="h-96 w-full lg:col-span-5" />
        </div>
      </div>
    )
  }

  const { timezone: timeZone, day: today, freshness } = brief
  const upcoming = brief.schedule.filter((item) => !item.is_past)

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <p className="text-sm text-ink-muted">
            {formatDate(today, timeZone, { weekday: 'long', month: 'long', year: undefined })}
          </p>
          <p className="mt-0.5 max-w-2xl text-lg font-medium text-ink text-pretty">{brief.headline}</p>
        </div>
        <Button
          variant="secondary"
          size="sm"
          className="shrink-0 self-start"
          leftIcon={<Share2 className="h-3.5 w-3.5" />}
          onClick={() => setIsSharing(true)}
        >
          Copy as text
        </Button>
      </div>

      <TimezoneHint current={timeZone} />

      {freshness.ai_paused_until && (
        <AiPauseNotice
          until={freshness.ai_paused_until}
          isDaily={freshness.ai_pause_is_daily}
          waiting={freshness.waiting_emails}
          timeZone={timeZone}
        />
      )}

      {freshness.warnings.length > 0 && (
        <Alert
          variant="warning"
          action={
            <Link to="/settings" className="text-xs font-semibold underline">
              Settings
            </Link>
          }
        >
          {freshness.warnings.map((warning) => (
            <p key={warning}>{warning}</p>
          ))}
        </Alert>
      )}

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-7">
          <CardHeader className="flex-row items-center justify-between">
            <CardTitle>To do</CardTitle>
            <span className="text-xs font-medium text-ink-muted tabular-nums">
              {formatNumber(brief.actions.length)} open
            </span>
          </CardHeader>
          <ActionList actions={brief.actions} doneToday={brief.done_today} today={today} timeZone={timeZone} />
          {brief.nudges_later > 0 && (
            <div className="border-t border-border px-5 py-3 text-xs text-ink-muted">
              <Link to="/follow-ups" className="font-medium text-primary hover:underline">
                {formatNumber(brief.nudges_later)} more follow-up{brief.nudges_later === 1 ? '' : 's'}
              </Link>{' '}
              will come up on later days.
            </div>
          )}
        </Card>

        <div className="space-y-6 lg:col-span-5">
          <Card>
            <CardHeader>
              <CardTitle>Coming up</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {upcoming.length === 0 ? (
                <p className="px-5 py-6 text-sm text-ink-muted">Nothing booked in the next two weeks.</p>
              ) : (
                <ul className="divide-y divide-border">
                  {upcoming.map((item) => (
                    <ScheduleRow key={item.id} item={item} today={today} timeZone={timeZone} />
                  ))}
                </ul>
              )}
              {freshness.calendar_state === 'not_connected' && (
                <Link
                  to="/settings"
                  className="flex items-center gap-2 border-t border-border px-5 py-3 text-xs font-medium text-primary hover:underline"
                >
                  <CalendarPlus className="h-4 w-4 shrink-0" aria-hidden="true" />
                  Add Google Calendar so booked interviews show up by themselves
                </Link>
              )}
            </CardContent>
          </Card>

          <WeekCard stats={brief.week} insights={brief.insights} />
          <RecapCard yesterday={brief.recap} today={today} timeZone={timeZone} />
        </div>
      </div>

      {isSharing && <ShareDialog onClose={() => setIsSharing(false)} />}
    </div>
  )
}

/** Shown while Gemini work waits after a limit. New mail and the calendar still sync. */
function AiPauseNotice({
  until,
  isDaily,
  waiting,
  timeZone,
}: {
  until: string
  isDaily: boolean
  waiting: number
  timeZone: string
}) {
  const queryClient = useQueryClient()
  const resume = useMutation({
    mutationFn: () => apiClient('/api/sync/resume-ai', { method: 'POST' }),
    onSuccess: () => refreshCareerData(queryClient),
  })
  return (
    <Alert
      variant="info"
      title={`Gemini's ${isDaily ? 'daily ' : ''}limit is reached, continuing at ${formatDateTime(until, timeZone)}`}
      action={
        <Button variant="secondary" size="sm" isLoading={resume.isPending} onClick={() => resume.mutate()}>
          Try now
        </Button>
      }
    >
      {resume.isError
        ? resume.error.message
        : waiting > 0
          ? `${formatNumber(waiting)} email${waiting === 1 ? ' is' : 's are'} waiting to be read. You don't need to do anything.`
          : 'No emails are waiting.'}
    </Alert>
  )
}

/** "Yesterday" is only right in the right timezone, so offer the browser's one when the app still uses UTC. */
function TimezoneHint({ current }: { current: string }) {
  const queryClient = useQueryClient()
  const { refreshAuth } = useAuth()
  const local = Intl.DateTimeFormat().resolvedOptions().timeZone
  const save = useMutation({
    mutationFn: () =>
      apiClient('/api/settings', { method: 'PATCH', body: JSON.stringify({ timezone: local }) }),
    onSuccess: async () => {
      await refreshAuth()
      await queryClient.invalidateQueries()
    },
  })
  if (current !== 'UTC' || !local || ['UTC', 'Etc/UTC', 'GMT', 'Europe/London'].includes(local)) return null
  return (
    <Alert
      variant="info"
      action={
        <Button variant="secondary" size="sm" isLoading={save.isPending} onClick={() => save.mutate()}>
          Use {local}
        </Button>
      }
    >
      Relayn shows days and times in UTC, but your computer uses {local}.
    </Alert>
  )
}

function ScheduleRow({ item, today, timeZone }: { item: ScheduleItem; today: string; timeZone: string }) {
  const meetingUrl = sanitizeExternalUrl(item.meeting_url)
  const heading = item.company_name ?? item.title
  return (
    <li className="flex items-start gap-3 px-5 py-3">
      <div className="w-20 shrink-0 text-xs tabular-nums">
        <div className={cn('font-semibold', item.day === today ? 'text-primary' : 'text-ink')}>
          {relativeDay(item.day, today)}
        </div>
        <div className="text-ink-muted">
          {item.starts_at ? formatTime(item.starts_at, timeZone) : item.kind === 'deadline' ? 'Due' : 'All day'}
        </div>
      </div>
      <div className="min-w-0 flex-1 text-sm">
        {item.opportunity_id ? (
          <Link
            to={`/opportunities/${item.opportunity_id}`}
            className="rounded font-medium text-ink hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            {heading}
          </Link>
        ) : (
          <span className="font-medium text-ink">{heading}</span>
        )}
        {item.company_name && <div className="text-xs text-ink-secondary">{item.title}</div>}
      </div>
      {meetingUrl && (
        <a
          href={meetingUrl}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Join ${item.title}`}
          className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-ink-muted hover:bg-muted hover:text-interview focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        >
          <Video className="h-4 w-4" aria-hidden="true" />
        </a>
      )}
    </li>
  )
}

function WeekCard({ stats, insights }: { stats: WeekStat[]; insights: string[] }) {
  const hasGoal = stats.some((stat) => stat.goal)
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between">
        <CardTitle>This week</CardTitle>
        {!hasGoal && (
          <Link to="/settings" className="text-xs font-medium text-primary hover:underline">
            Set a goal
          </Link>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        <dl className="grid grid-cols-2 gap-x-6 gap-y-4">
          {stats.map((stat) => (
            <div key={stat.key}>
              <dt className="text-xs text-ink-muted">{stat.label}</dt>
              <dd className="mt-0.5 text-xl font-semibold text-ink tabular-nums">
                {formatNumber(stat.count)}
                {stat.goal ? <span className="text-sm font-medium text-ink-muted"> of {stat.goal}</span> : null}
              </dd>
              {stat.goal ? (
                <div
                  className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted"
                  role="progressbar"
                  aria-label={`${stat.label} goal`}
                  aria-valuemin={0}
                  aria-valuemax={stat.goal}
                  aria-valuenow={Math.min(stat.count, stat.goal)}
                >
                  <div
                    className="h-full rounded-full bg-primary"
                    style={{ width: `${Math.min(100, (stat.count / stat.goal) * 100)}%` }}
                  />
                </div>
              ) : (
                <div className="text-xs text-ink-muted tabular-nums">
                  {formatNumber(stat.previous)} by this day last week
                </div>
              )}
            </div>
          ))}
        </dl>
        {insights.length > 0 && (
          <ul className="space-y-2 border-t border-border pt-4 text-sm leading-relaxed text-ink-secondary">
            {insights.map((insight) => (
              <li key={insight}>{insight}</li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
