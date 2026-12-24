import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, MailCheck } from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import { cn } from '../../lib/cn'
import { dayInZone, formatNumber, relativeDay, sanitizeExternalUrl, shiftDay } from '../../lib/format'
import { queryKeys, refreshCareerData } from '../../lib/query-keys'
import { STAGE_META } from '../../lib/stage-meta'
import type { FollowUpDirectoryItem } from '../../types/career'
import type { Nudge, NudgeState } from '../../types/planner'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Card } from '../../components/ui/card'
import { EmptyState } from '../../components/ui/empty-state'
import { Menu } from '../../components/ui/menu'
import { Skeleton } from '../../components/ui/skeleton'
import { AddContactDialog, LogContactDialog } from '../opportunities/opportunity-dialogs'
import { DraftDialog, type DraftTarget } from './draft-dialog'
import { TasksPanel } from './tasks-panel'

type Tab = NudgeState | 'tasks'

const TABS: Array<{ key: Tab; label: string; hint: string; empty: string }> = [
  {
    key: 'now',
    label: 'Write now',
    hint: 'People who are waiting for you, and conversations that have been quiet long enough.',
    empty: 'Nobody needs a message from you today.',
  },
  {
    key: 'later',
    label: 'Later',
    hint: 'Too early to write again. Each one moves to "Write now" on its date.',
    empty: 'No follow-ups are planned.',
  },
  {
    key: 'needs_contact',
    label: 'Need a contact',
    hint: 'You marked everyone here as the wrong person. Add the right one to go on.',
    empty: 'Every open conversation has someone to write to.',
  },
  {
    key: 'quiet',
    label: 'No answer',
    hint: 'You wrote three times or more without an answer. Spend your time elsewhere.',
    empty: 'Nothing here.',
  },
  { key: 'tasks', label: 'Tasks', hint: '', empty: '' },
]

const KIND_LABEL: Record<Nudge['kind'], string> = {
  reply: 'Reply',
  thank_you: 'Thank-you',
  follow_up: 'Follow-up',
  last_follow_up: 'Last follow-up',
}

export function FollowUpsPage() {
  const queryClient = useQueryClient()
  const { auth } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const [draftFor, setDraftFor] = useState<DraftTarget | null>(null)
  const [contactFor, setContactFor] = useState<string | null>(null)
  const [logFor, setLogFor] = useState<string | null>(null)

  const today = dayInZone(new Date(), auth?.timezone || 'UTC')
  const tab = TABS.find((t) => t.key === searchParams.get('tab')) ?? TABS[0]

  const { data: nudges, error } = useQuery<Nudge[]>({
    queryKey: queryKeys.nudges,
    queryFn: () => apiClient<Nudge[]>('/api/nudges'),
    refetchInterval: 60_000,
  })
  const { data: tasks = [] } = useQuery<FollowUpDirectoryItem[]>({
    queryKey: queryKeys.followUps,
    queryFn: () => apiClient<FollowUpDirectoryItem[]>('/api/career/follow-ups'),
  })

  const update = useMutation<unknown, Error, { id: string; path: 'sent' | 'snooze' | 'mute'; body?: object }>({
    mutationFn: ({ id, path, body }) =>
      apiClient(`/api/nudges/${id}/${path}`, { method: 'POST', body: body && JSON.stringify(body) }),
    onSuccess: () => refreshCareerData(queryClient),
  })

  const countOf = (key: Tab) =>
    key === 'tasks'
      ? tasks.filter((t) => t.status === 'pending').length
      : (nudges ?? []).filter((n) => n.state === key).length
  const shown = (nudges ?? []).filter((n) => n.state === tab.key)
  if (tab.key === 'later') shown.sort((a, b) => a.due_on.localeCompare(b.due_on))

  const selectTab = (key: Tab) => {
    const next = new URLSearchParams(searchParams)
    if (key === 'now') next.delete('tab')
    else next.set('tab', key)
    setSearchParams(next, { replace: true })
  }

  const titleOf = (nudge: Nudge) =>
    nudge.contact ? `${nudge.contact.name} at ${nudge.company_name}` : nudge.company_name

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">Follow-ups</h1>
        <p className="mt-1 text-sm text-ink-muted">
          Who to write to, when, and a draft to start from. You send every email yourself.
        </p>
      </div>

      <div role="tablist" aria-label="Follow-ups" className="flex gap-1 overflow-x-auto rounded-lg border border-border bg-rail p-1">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={t.key === tab.key}
            onClick={() => selectTab(t.key)}
            className={cn(
              'inline-flex min-h-9 shrink-0 items-center gap-2 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
              t.key === tab.key
                ? 'border-border bg-surface text-ink'
                : 'border-transparent text-ink-secondary hover:text-ink'
            )}
          >
            {t.label}
            <span className="text-ink-muted tabular-nums">{formatNumber(countOf(t.key))}</span>
          </button>
        ))}
      </div>

      {tab.key === 'tasks' ? (
        <TasksPanel />
      ) : (
        <>
          <p className="text-sm text-ink-muted">{tab.hint}</p>
          {(error || update.error) && <Alert variant="danger">{(error ?? update.error)?.message}</Alert>}
          {!nudges && !error && <Skeleton className="h-64 w-full" />}
          {nudges && shown.length === 0 && (
            <EmptyState icon={<MailCheck className="h-5 w-5" />} title="Nothing to do here" description={tab.empty} />
          )}
          {shown.length > 0 && (
            <Card>
              <ul className="divide-y divide-border">
                {shown.map((nudge) => {
                  const stage = STAGE_META[nudge.status]
                  const thread = sanitizeExternalUrl(nudge.thread_url)
                  const id = nudge.opportunity_id
                  return (
                    <li
                      key={id}
                      className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-start sm:justify-between"
                    >
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <Link
                            to={`/opportunities/${id}`}
                            className="rounded text-sm font-semibold text-ink hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                          >
                            {titleOf(nudge)}
                          </Link>
                          <Badge variant={stage?.variant ?? 'neutral'}>{stage?.label ?? nudge.status}</Badge>
                          {nudge.state !== 'quiet' && (
                            <Badge variant={nudge.kind === 'reply' ? 'warning' : 'neutral'}>
                              {KIND_LABEL[nudge.kind]}
                            </Badge>
                          )}
                        </div>
                        <p className="text-xs text-ink-muted">{nudge.role_title}</p>
                        <p className="text-sm text-ink-secondary">{nudge.reason}</p>
                        {nudge.state === 'later' && (
                          <p className="text-xs font-medium text-ink tabular-nums">
                            Write: {relativeDay(nudge.due_on, today)}
                          </p>
                        )}
                      </div>
                      <div className="flex shrink-0 items-center gap-1">
                        {nudge.state === 'needs_contact' ? (
                          <Button variant="secondary" size="sm" onClick={() => setContactFor(id)}>
                            Add a contact
                          </Button>
                        ) : (
                          <>
                            {nudge.state === 'now' && (
                              <Button
                                variant="ghost"
                                size="sm"
                                leftIcon={<Check className="h-3.5 w-3.5" />}
                                disabled={update.isPending}
                                onClick={() => update.mutate({ id, path: 'sent' })}
                              >
                                Sent
                              </Button>
                            )}
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() =>
                                setDraftFor({
                                  opportunityId: id,
                                  title: `${KIND_LABEL[nudge.kind]}: ${titleOf(nudge)}`,
                                })
                              }
                            >
                              Draft
                            </Button>
                          </>
                        )}
                        <Menu
                          label={`More options for ${nudge.company_name}`}
                          items={[
                            ...(thread
                              ? [{ label: 'Open in Gmail', onSelect: () => window.open(thread, '_blank', 'noopener') }]
                              : []),
                            { label: 'Log LinkedIn or a call', onSelect: () => setLogFor(id) },
                            ...(nudge.state === 'now'
                              ? [
                                  {
                                    label: 'Remind me in 3 days',
                                    onSelect: () =>
                                      update.mutate({ id, path: 'snooze', body: { until: shiftDay(today, 3) } }),
                                  },
                                  {
                                    label: 'Remind me in a week',
                                    onSelect: () =>
                                      update.mutate({ id, path: 'snooze', body: { until: shiftDay(today, 7) } }),
                                  },
                                ]
                              : []),
                            {
                              label: 'Stop reminders',
                              onSelect: () => update.mutate({ id, path: 'mute', body: { muted: true } }),
                            },
                          ]}
                        />
                      </div>
                    </li>
                  )
                })}
              </ul>
            </Card>
          )}
        </>
      )}

      {draftFor && <DraftDialog target={draftFor} onClose={() => setDraftFor(null)} />}
      {contactFor && <AddContactDialog opportunityId={contactFor} onClose={() => setContactFor(null)} />}
      {logFor && <LogContactDialog opportunityId={logFor} onClose={() => setLogFor(null)} />}
    </div>
  )
}
