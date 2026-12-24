import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  Calendar,
  Check,
  Edit3,
  ExternalLink,
  GitMerge,
  Mail,
  MapPin,
  Plus,
  RefreshCw,
  Send,
  Video,
  X,
} from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import { useSettings } from '../../lib/use-settings'
import {
  buildGmailThreadUrl,
  dayInZone,
  formatDate,
  formatDateTime,
  formatNumber,
  sanitizeExternalUrl,
} from '../../lib/format'
import { queryKeys, refreshCareerData } from '../../lib/query-keys'
import {
  ALL_STATUS_OPTIONS,
  OUTCOME_META,
  ROUND_CATEGORY_META,
  SOURCE_LABELS,
  SOURCE_OPTIONS,
  STAGE_META,
  TYPE_LABELS,
} from '../../lib/stage-meta'
import type {
  Milestone,
  OpportunityDetail,
  OpportunityStatus,
  OpportunityType,
  UpdateOpportunityPayload,
} from '../../types/career'
import type { OpportunitySource } from '../../types/planner'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card'
import { Input } from '../../components/ui/input'
import { Select } from '../../components/ui/select'
import { Skeleton } from '../../components/ui/skeleton'
import { DraftDialog } from '../followups/draft-dialog'
import {
  AddContactDialog,
  AddMilestoneDialog,
  LogContactDialog,
  MergeDialog,
  OutcomeDialog,
} from './opportunity-dialogs'

interface Props {
  opportunityId: string
}

type OpenDialog = 'draft' | 'log' | 'merge' | 'milestone' | 'contact' | Milestone

export function OpportunityDetailView({ opportunityId }: Props) {
  const queryClient = useQueryClient()
  const { auth } = useAuth()
  const settings = useSettings()
  const timeZone = auth?.timezone || 'UTC'

  const [isEditing, setIsEditing] = useState(false)
  const [editStatus, setEditStatus] = useState<OpportunityStatus>('applied')
  const [editType, setEditType] = useState<OpportunityType>('application')
  const [editRole, setEditRole] = useState('')
  const [editLocation, setEditLocation] = useState('')
  const [editSalary, setEditSalary] = useState('')
  const [editNotes, setEditNotes] = useState('')
  const [editSource, setEditSource] = useState<OpportunitySource>('other')
  const [dialog, setDialog] = useState<OpenDialog | null>(null)

  const [actionError, setActionError] = useState<string | null>(null)
  const [actionSuccess, setActionSuccess] = useState<string | null>(null)
  const [resolvingTaskKey, setResolvingTaskKey] = useState<string | null>(null)

  const {
    data: opp,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<OpportunityDetail>({
    queryKey: queryKeys.opportunity(opportunityId),
    queryFn: () => apiClient<OpportunityDetail>(`/api/career/opportunities/${opportunityId}`),
  })

  const startEditing = () => {
    if (!opp) return
    setEditStatus(opp.status)
    setEditType(opp.opportunity_type)
    setEditRole(opp.role_title)
    setEditLocation(opp.location ?? '')
    setEditSalary(opp.salary_text ?? '')
    setEditNotes(opp.notes ?? '')
    setEditSource(opp.source ?? 'other')
    setActionError(null)
    setActionSuccess(null)
    setIsEditing(true)
  }

  const updateOpportunityMutation = useMutation({
    mutationFn: (payload: UpdateOpportunityPayload) =>
      apiClient<OpportunityDetail>(`/api/career/opportunities/${opportunityId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(queryKeys.opportunity(opportunityId), updated)
      void refreshCareerData(queryClient)
      setIsEditing(false)
      setActionError(null)
      setActionSuccess('Opportunity updated and logged to timeline.')
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : 'Unable to save changes.')
    },
  })

  const resolveTaskMutation = useMutation({
    mutationFn: ({
      taskId,
      action,
    }: {
      taskId: string
      action: 'completed' | 'dismissed'
    }) =>
      apiClient(`/api/career/follow-ups/${taskId}/resolve?action=${action}`, { method: 'POST' }),
    onMutate: ({ taskId, action }) => {
      setActionError(null)
      setResolvingTaskKey(`${taskId}:${action}`)
    },
    onSuccess: () => {
      void refreshCareerData(queryClient)
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : 'Unable to update follow-up task.')
    },
    onSettled: () => {
      setResolvingTaskKey(null)
    },
  })

  const muteMutation = useMutation({
    mutationFn: (muted: boolean) =>
      apiClient(`/api/nudges/${opportunityId}/mute`, { method: 'POST', body: JSON.stringify({ muted }) }),
    onSuccess: () => refreshCareerData(queryClient),
    onError: (err) => setActionError(err.message),
  })

  const excludeContactMutation = useMutation({
    mutationFn: ({ contactId, isExcluded }: { contactId: string; isExcluded: boolean }) =>
      apiClient(`/api/career/opportunities/${opportunityId}/contacts/${contactId}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_excluded: isExcluded }),
      }),
    onSuccess: () => refreshCareerData(queryClient),
    onError: (err) => setActionError(err.message),
  })

  const handleSaveEdit = (e: FormEvent) => {
    e.preventDefault()
    if (!opp) return
    if (!editRole.trim()) {
      setActionError('Role title cannot be empty.')
      return
    }
    updateOpportunityMutation.mutate({
      status: editStatus,
      opportunity_type: editType,
      role_title: editRole.trim(),
      location: editLocation,
      salary_text: editSalary,
      notes: editNotes,
      source: editSource,
      expected_version: opp.record_version,
    })
  }

  if (isLoading) {
    return (
      <div
        className="mx-auto max-w-5xl space-y-6"
        role="status"
        aria-live="polite"
        aria-label="Loading opportunity details"
      >
        <Skeleton className="h-8 w-44" />
        <Skeleton className="h-32 w-full" />
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <Skeleton className="h-72 w-full lg:col-span-7" />
          <Skeleton className="h-72 w-full lg:col-span-5" />
        </div>
      </div>
    )
  }

  if (isError || !opp) {
    return (
      <div className="mx-auto max-w-3xl space-y-4 py-6">
        <Link
          to="/opportunities"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>Back to pipeline</span>
        </Link>
        <Alert
          variant="danger"
          title="Could not load opportunity details"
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
          {error instanceof Error ? error.message : 'Opportunity record could not be loaded.'}
        </Alert>
      </div>
    )
  }

  const stageMeta = STAGE_META[opp.status] ?? { label: opp.status, variant: 'neutral' as const }
  const isOpen = !['rejected', 'withdrawn'].includes(opp.status)
  const isSnoozed = Boolean(opp.snoozed_until && opp.snoozed_until > new Date().toISOString().slice(0, 10))
  const interviewRounds = opp.milestones.filter((m) => m.milestone_type === 'interview')
  const assessmentsAndDeadlines = opp.milestones.filter((m) => m.milestone_type !== 'interview')

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Top Breadcrumb & Actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          to="/opportunities"
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg px-2 py-1 text-sm font-medium text-ink-secondary transition-colors hover:bg-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>Back to pipeline</span>
        </Link>

        <div className="flex flex-wrap items-center gap-2">
          <Badge variant={opp.provenance === 'manual' ? 'primary' : 'neutral'}>
            {opp.provenance === 'manual'
              ? 'Edited by hand'
              : opp.provenance === 'confirmed'
              ? 'Confirmed'
              : 'Auto-extracted'}
          </Badge>
          <Badge variant={stageMeta.variant} dot>
            {stageMeta.label}
          </Badge>
          {!isEditing && (
            <Button
              variant="secondary"
              size="sm"
              leftIcon={<Edit3 className="h-3.5 w-3.5" />}
              onClick={startEditing}
            >
              Edit
            </Button>
          )}
          <Button
            variant="secondary"
            size="sm"
            leftIcon={<GitMerge className="h-3.5 w-3.5" />}
            onClick={() => setDialog('merge')}
          >
            Merge
          </Button>
          <Button variant="secondary" size="sm" onClick={() => setDialog('log')}>
            Log contact
          </Button>
          {isOpen && (
            <Button size="sm" leftIcon={<Send className="h-3.5 w-3.5" />} onClick={() => setDialog('draft')}>
              Draft an email
            </Button>
          )}
        </div>
      </div>

      {actionError && (
        <Alert variant="danger" onDismiss={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}
      {actionSuccess && (
        <Alert variant="success" onDismiss={() => setActionSuccess(null)}>
          {actionSuccess}
        </Alert>
      )}

      {isOpen && (opp.nudges_muted || isSnoozed) && (
        <Alert
          variant="info"
          action={
            opp.nudges_muted ? (
              <Button
                variant="secondary"
                size="sm"
                isLoading={muteMutation.isPending}
                onClick={() => muteMutation.mutate(false)}
              >
                Turn on
              </Button>
            ) : undefined
          }
        >
          {opp.nudges_muted
            ? 'Follow-up reminders are off for this opportunity.'
            : `Follow-up reminders are paused until ${formatDate(opp.snoozed_until, timeZone)}.`}
        </Alert>
      )}

      {/* Main Summary Card */}
      <Card>
        <CardContent className="space-y-4">
          <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
            <div className="min-w-0 space-y-1">
              <div className="flex flex-wrap items-center gap-2 text-sm text-ink-secondary">
                <span className="font-semibold text-primary">{opp.company_name}</span>
                {opp.company_domain && (
                  <>
                    <span aria-hidden="true">·</span>
                    <span className="text-ink-muted">{opp.company_domain}</span>
                  </>
                )}
                <span aria-hidden="true">·</span>
                <span>{TYPE_LABELS[opp.opportunity_type] ?? opp.opportunity_type}</span>
                {opp.source && opp.source !== 'other' && (
                  <>
                    <span aria-hidden="true">·</span>
                    <span>{SOURCE_LABELS[opp.source]}</span>
                  </>
                )}
              </div>

              <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">
                {opp.role_title}
              </h1>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {opp.salary_text && (
                <Badge variant="offer" dot>
                  {opp.salary_text}
                </Badge>
              )}
              {opp.location && (
                <span className="inline-flex items-center gap-1 rounded-full border border-border bg-subtle px-3 py-1 text-xs font-medium text-ink-secondary">
                  <MapPin className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
                  <span>{opp.location}</span>
                </span>
              )}
            </div>
          </div>

          {opp.notes && !isEditing && (
            <div className="rounded-lg border border-border bg-subtle px-4 py-3 text-sm text-ink-secondary leading-relaxed">
              <span className="font-medium text-ink">Notes: </span>
              {opp.notes}
            </div>
          )}

          {isEditing && (
            <form onSubmit={handleSaveEdit} className="space-y-4 border-t border-border pt-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Input
                  label="Role Title"
                  value={editRole}
                  onChange={(e) => setEditRole(e.target.value)}
                  required
                />
                <Select
                  label="Current Stage"
                  value={editStatus}
                  onChange={(e) => setEditStatus(e.target.value as OpportunityStatus)}
                  options={ALL_STATUS_OPTIONS}
                />
                <Select
                  label="Opportunity Type"
                  value={editType}
                  onChange={(e) => setEditType(e.target.value as OpportunityType)}
                  options={[
                    { value: 'application', label: 'Application' },
                    { value: 'lead', label: 'Lead' },
                  ]}
                />
                <Select
                  label="How it started"
                  value={editSource}
                  onChange={(e) => setEditSource(e.target.value as OpportunitySource)}
                  options={SOURCE_OPTIONS}
                />
                <Input
                  label="Location"
                  value={editLocation}
                  onChange={(e) => setEditLocation(e.target.value)}
                  placeholder="e.g. Seattle / Remote…"
                />
                <Input
                  label="Compensation"
                  value={editSalary}
                  onChange={(e) => setEditSalary(e.target.value)}
                  placeholder="e.g. $210,000 base…"
                />
              </div>

              <div className="space-y-1.5">
                <label htmlFor="opp-notes" className="block text-sm font-medium text-ink">
                  Personal Notes
                </label>
                <textarea
                  id="opp-notes"
                  rows={3}
                  value={editNotes}
                  onChange={(e) => setEditNotes(e.target.value)}
                  placeholder="Interview focus, recruiter preferences, compensation notes…"
                  className="block w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                />
              </div>

              <div className="flex flex-wrap items-center justify-end gap-2">
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setIsEditing(false)}
                  disabled={updateOpportunityMutation.isPending}
                >
                  Cancel
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  isLoading={updateOpportunityMutation.isPending}
                  loadingText="Saving…"
                >
                  Save changes
                </Button>
              </div>
            </form>
          )}
        </CardContent>
      </Card>

      {/* Main Content Grid */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Left Column: Interview Rounds, Deadlines & Source Emails */}
        <div className="space-y-6 lg:col-span-7">
          <Card>
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <div>
                <CardTitle>Interview Rounds & Deadlines</CardTitle>
                <CardDescription>
                  Structured software engineering loops, prep guidance, and links.
                </CardDescription>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <Badge variant={interviewRounds.length > 0 ? 'interview' : 'neutral'} dot>
                  {formatNumber(interviewRounds.length)} round{interviewRounds.length === 1 ? '' : 's'}
                </Badge>
                <Button
                  variant="secondary"
                  size="sm"
                  leftIcon={<Plus className="h-3.5 w-3.5" />}
                  onClick={() => setDialog('milestone')}
                >
                  Add
                </Button>
              </div>
            </CardHeader>
            <CardContent className="space-y-4">
              {interviewRounds.length === 0 ? (
                <p className="py-4 text-center text-sm text-ink-muted">
                  No interview rounds scheduled yet.
                </p>
              ) : (
                <div className="space-y-3">
                  {interviewRounds.map((round, index) => {
                    const today = dayInZone(new Date(), timeZone)
                    const hasStarted = round.scheduled_at
                      ? new Date(round.scheduled_at) <= new Date()
                      : round.scheduled_date
                      ? round.scheduled_date <= today
                      : round.status === 'completed'
                    // Without a time, the interview can still be ahead for the whole day
                    const canJoin = round.scheduled_at || !round.scheduled_date
                      ? !hasStarted
                      : round.scheduled_date >= today
                    const catMeta = round.round_category
                      ? ROUND_CATEGORY_META[round.round_category]
                      : null
                    const safeMeetingUrl = sanitizeExternalUrl(round.meeting_url)
                    const scheduleLabel = round.scheduled_at
                      ? formatDateTime(round.scheduled_at, timeZone)
                      : round.scheduled_date
                      ? formatDate(round.scheduled_date, timeZone)
                      : null

                    return (
                      <div
                        key={round.id}
                        className="rounded-xl border border-border bg-subtle p-4 space-y-3"
                      >
                        <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                          <div className="space-y-1.5">
                            <div className="flex items-center gap-2">
                              <span className="inline-flex h-6 w-6 items-center justify-center rounded-md border border-border bg-surface text-xs font-semibold text-ink tabular-nums">
                                {round.round_number || index + 1}
                              </span>
                              <h3 className="text-sm font-semibold text-ink">{round.title}</h3>
                            </div>
                            <div className="flex flex-wrap items-center gap-2">
                              {catMeta && (
                                <Badge variant={catMeta.variant}>{catMeta.label}</Badge>
                              )}
                              {round.is_from_calendar && <Badge variant="neutral">On your calendar</Badge>}
                              {round.status === 'cancelled' && !round.outcome && (
                                <Badge variant="neutral">Cancelled</Badge>
                              )}
                              {round.outcome && (
                                <Badge variant={OUTCOME_META[round.outcome].variant}>
                                  {OUTCOME_META[round.outcome].label}
                                </Badge>
                              )}
                              {round.is_time_uncertain && (
                                <Badge variant="warning">Time pending</Badge>
                              )}
                            </div>
                          </div>

                          {scheduleLabel && (
                            <div className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-secondary tabular-nums shrink-0">
                              <Calendar className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
                              <span>{scheduleLabel}</span>
                            </div>
                          )}
                        </div>

                        {round.prep_notes && (
                          <div className="rounded-lg border border-border bg-surface px-3 py-2.5 text-xs text-ink-secondary leading-relaxed">
                            <span className="font-semibold text-ink">Prep focus: </span>
                            {round.prep_notes}
                          </div>
                        )}

                        {round.outcome_notes && (
                          <div className="whitespace-pre-line rounded-lg border border-border bg-surface px-3 py-2.5 text-xs text-ink-secondary leading-relaxed">
                            <span className="font-semibold text-ink">Your notes: </span>
                            {round.outcome_notes}
                          </div>
                        )}

                        {hasStarted && round.status !== 'cancelled' && (
                          <Button variant="secondary" size="sm" onClick={() => setDialog(round)}>
                            {round.outcome ? 'Edit notes' : 'How did it go?'}
                          </Button>
                        )}

                        {safeMeetingUrl && canJoin && round.status === 'pending' && (
                          <div>
                            <a
                              href={safeMeetingUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-interview-border bg-interview-tint px-3 py-1.5 text-xs font-medium text-interview transition-colors hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-interview"
                            >
                              <Video className="h-3.5 w-3.5" aria-hidden="true" />
                              <span>Join interview call</span>
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                            </a>
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>
              )}

              {assessmentsAndDeadlines.length > 0 && (
                <div className="space-y-2 border-t border-border pt-4">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                    Assessments & Deadlines
                  </h3>
                  <ul className="divide-y divide-border rounded-lg border border-border bg-surface">
                    {assessmentsAndDeadlines.map((a) => {
                      const deadlineLabel = a.scheduled_at
                        ? formatDateTime(a.scheduled_at, timeZone)
                        : formatDate(a.scheduled_date, timeZone)
                      return (
                        <li
                          key={a.id}
                          className="flex items-center justify-between gap-3 px-3.5 py-2.5 text-sm"
                        >
                          <span className="text-ink">{a.title}</span>
                          <span className="flex shrink-0 items-center gap-2 text-xs font-medium tabular-nums">
                            <span className={a.outcome ? 'text-ink-muted' : 'text-warning'}>{deadlineLabel}</span>
                            {a.outcome && (
                              <Badge variant={OUTCOME_META[a.outcome].variant}>
                                {OUTCOME_META[a.outcome].label}
                              </Badge>
                            )}
                          </span>
                        </li>
                      )
                    })}
                  </ul>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Source Email Evidence & Open in Gmail */}
          <Card>
            <CardHeader>
              <CardTitle>Source Email Evidence</CardTitle>
              <CardDescription>
                Original messages linked to this opportunity with direct Gmail thread links.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-0">
              {opp.source_emails.length === 0 ? (
                <div className="px-5 py-8 text-center text-sm text-ink-muted">
                  No source email records linked yet.
                </div>
              ) : (
                <ul className="divide-y divide-border">
                  {opp.source_emails.map((email) => {
                    const gmailUrl = buildGmailThreadUrl(email.gmail_thread_id, settings?.mailbox_email)
                    return (
                      <li key={email.id} className="p-5 space-y-2.5">
                        <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge variant={email.direction === 'outbound' ? 'primary' : 'neutral'}>
                                {email.direction === 'outbound' ? 'Sent' : 'Received'}
                              </Badge>
                              <span className="text-xs text-ink-muted tabular-nums">
                                {formatDateTime(email.sent_at, timeZone)}
                              </span>
                            </div>
                            <h3 className="mt-1.5 text-sm font-semibold text-ink">
                              {email.subject || '(No subject)'}
                            </h3>
                            <p className="text-xs text-ink-muted truncate">{email.sender}</p>
                          </div>

                          {gmailUrl && (
                            <a
                              href={gmailUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                            >
                              <Mail className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
                              <span>Open in Gmail</span>
                              <ExternalLink className="h-3 w-3 text-ink-muted" aria-hidden="true" />
                            </a>
                          )}
                        </div>

                        {(email.classification_evidence || email.snippet) && (
                          <blockquote className="rounded-lg border border-border bg-subtle px-3.5 py-2.5 text-xs text-ink-secondary leading-relaxed">
                            {email.classification_evidence || email.snippet}
                          </blockquote>
                        )}
                      </li>
                    )
                  })}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Right Column: Follow-up Tasks, Contacts & Chronological Timeline */}
        <div className="space-y-6 lg:col-span-5">
          {/* Actionable Follow-up Tasks */}
          <Card>
            <CardHeader>
              <CardTitle>Follow-up Tasks</CardTitle>
              <CardDescription>Complete or dismiss suggested next actions.</CardDescription>
            </CardHeader>
            <CardContent className="p-0">
              {opp.follow_ups.length === 0 ? (
                <div className="px-5 py-8 text-center text-sm text-ink-muted">
                  No follow-up tasks for this opportunity.
                </div>
              ) : (
                <ul className="divide-y divide-border">
                  {opp.follow_ups.map((task) => {
                    const isResolved = task.status !== 'pending'
                    const isCompleting = resolvingTaskKey === `${task.id}:completed`
                    const isDismissing = resolvingTaskKey === `${task.id}:dismissed`

                    return (
                      <li key={task.id} className="p-4 space-y-2.5">
                        <div className="space-y-1">
                          <div
                            className={`text-sm font-medium ${
                              isResolved ? 'line-through text-ink-muted' : 'text-ink'
                            }`}
                          >
                            {task.title}
                          </div>
                          {task.description && (
                            <p
                              className={`text-xs leading-relaxed ${
                                isResolved ? 'text-ink-muted' : 'text-ink-secondary'
                              }`}
                            >
                              {task.description}
                            </p>
                          )}
                          <div className="flex items-center gap-2 text-xs text-ink-muted tabular-nums">
                            <span>Due {formatDate(task.due_date, timeZone)}</span>
                            {isResolved && (
                              <Badge variant="neutral">
                                {task.status === 'completed' ? 'Completed' : 'Dismissed'}
                              </Badge>
                            )}
                          </div>
                        </div>

                        {task.status === 'pending' && (
                          <div className="flex flex-wrap items-center gap-2">
                            <Button
                              variant="secondary"
                              size="sm"
                              isLoading={isCompleting}
                              disabled={isDismissing}
                              leftIcon={<Check className="h-3.5 w-3.5" />}
                              onClick={() =>
                                resolveTaskMutation.mutate({ taskId: task.id, action: 'completed' })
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
                                resolveTaskMutation.mutate({ taskId: task.id, action: 'dismissed' })
                              }
                            >
                              Dismiss
                            </Button>
                          </div>
                        )}
                      </li>
                    )
                  })}
                </ul>
              )}
            </CardContent>
          </Card>

          {/* Contacts */}
          <Card>
            <CardHeader className="flex-row items-start justify-between">
              <div>
                <CardTitle>Contacts</CardTitle>
                <CardDescription>Follow-ups go to the person who wrote last.</CardDescription>
              </div>
              <Button
                variant="secondary"
                size="sm"
                leftIcon={<Plus className="h-3.5 w-3.5" />}
                onClick={() => setDialog('contact')}
              >
                Add
              </Button>
            </CardHeader>
            <CardContent className="p-0">
              {opp.contacts.length === 0 ? (
                <div className="px-5 py-6 text-center text-sm text-ink-muted">
                  No contacts extracted yet.
                </div>
              ) : (
                <ul className="divide-y divide-border">
                  {opp.contacts.map((contact) => {
                    const safeLinkedin = sanitizeExternalUrl(contact.linkedin_url)
                    return (
                      <li key={contact.id} className="flex items-start justify-between gap-3 p-4">
                        <div className="min-w-0 space-y-1">
                          <div
                            className={`text-sm font-medium ${
                              contact.is_excluded ? 'text-ink-muted line-through' : 'text-ink'
                            }`}
                          >
                            {contact.name}
                          </div>
                          <a
                            href={`mailto:${contact.email}`}
                            className="block truncate text-xs text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                          >
                            {contact.email}
                          </a>
                          {safeLinkedin && (
                            <a
                              href={safeLinkedin}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 text-xs text-ink-secondary hover:text-ink"
                            >
                              <span>LinkedIn</span>
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                            </a>
                          )}
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1.5">
                          {contact.role && <Badge variant="neutral">{contact.role.replace(/_/g, ' ')}</Badge>}
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={excludeContactMutation.isPending}
                            onClick={() =>
                              excludeContactMutation.mutate({
                                contactId: contact.id,
                                isExcluded: !contact.is_excluded,
                              })
                            }
                          >
                            {contact.is_excluded ? 'Use again' : 'Wrong person'}
                          </Button>
                        </div>
                      </li>
                    )
                  })}
                </ul>
              )}
            </CardContent>
          </Card>

          {/* Chronological Timeline */}
          <Card>
            <CardHeader>
              <CardTitle>Activity Timeline</CardTitle>
              <CardDescription>Immutable chronological history for this candidacy.</CardDescription>
            </CardHeader>
            <CardContent>
              {opp.events.length === 0 ? (
                <p className="py-4 text-center text-sm text-ink-muted">
                  No activity events recorded yet.
                </p>
              ) : (
                <ol className="space-y-4 border-l border-border pl-4">
                  {opp.events.map((event) => {
                    const gmailUrl = buildGmailThreadUrl(event.gmail_thread_id, settings?.mailbox_email)
                    return (
                      <li key={event.id} className="relative space-y-1">
                        <span
                          aria-hidden="true"
                          className={`absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full border border-surface ${
                            event.provenance === 'manual' ? 'bg-primary' : 'bg-ink-secondary'
                          }`}
                        />
                        <div className="flex items-baseline justify-between gap-2 text-xs">
                          <span className="font-semibold capitalize text-ink">
                            {event.event_type.replace(/_/g, ' ')}
                          </span>
                          <span className="shrink-0 text-ink-muted tabular-nums">
                            {formatDate(event.occurred_at, timeZone)}
                          </span>
                        </div>
                        <p className="text-xs text-ink-secondary leading-relaxed">{event.summary}</p>
                        {gmailUrl && (
                          <a
                            href={gmailUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
                          >
                            <span>View thread</span>
                            <ExternalLink className="h-3 w-3" aria-hidden="true" />
                          </a>
                        )}
                      </li>
                    )
                  })}
                </ol>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      {dialog === 'draft' && (
        <DraftDialog target={{ opportunityId, title: `Email to ${opp.company_name}` }} onClose={() => setDialog(null)} />
      )}
      {dialog === 'log' && <LogContactDialog opportunityId={opportunityId} onClose={() => setDialog(null)} />}
      {dialog === 'merge' && (
        <MergeDialog opportunityId={opportunityId} companyName={opp.company_name} onClose={() => setDialog(null)} />
      )}
      {dialog === 'milestone' && <AddMilestoneDialog opportunityId={opportunityId} onClose={() => setDialog(null)} />}
      {dialog === 'contact' && <AddContactDialog opportunityId={opportunityId} onClose={() => setDialog(null)} />}
      {dialog && typeof dialog === 'object' && (
        <OutcomeDialog
          milestoneId={dialog.id}
          title={dialog.title}
          outcome={dialog.outcome}
          notes={dialog.outcome_notes}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  )
}
