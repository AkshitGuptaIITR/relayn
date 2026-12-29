import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Edit3, ExternalLink, FileCheck2, Mail, RefreshCw, X } from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import { useSettings } from '../../lib/use-settings'
import { cn } from '../../lib/cn'
import { buildGmailThreadUrl, formatDateTime, formatNumber, formatPercent } from '../../lib/format'
import { queryKeys } from '../../lib/query-keys'
import { ALL_STATUS_OPTIONS, STAGE_META } from '../../lib/stage-meta'
import type {
  OpportunityStatus,
  ResolveReviewProposalPayload,
  ReviewProposal,
} from '../../types/career'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/card'
import { EmptyState } from '../../components/ui/empty-state'
import { Input } from '../../components/ui/input'
import { Select } from '../../components/ui/select'
import { Skeleton } from '../../components/ui/skeleton'

type ReviewTab = 'pending' | 'resolved'

export function ReviewQueuePage() {
  const queryClient = useQueryClient()
  const { auth } = useAuth()
  const settings = useSettings()
  const timeZone = auth?.timezone || 'UTC'

  const [activeTab, setActiveTab] = useState<ReviewTab>('pending')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editRole, setEditRole] = useState('')
  const [editStage, setEditStage] = useState<OpportunityStatus>('applied')
  const [actionError, setActionError] = useState<string | null>(null)
  const [resolvingKey, setResolvingKey] = useState<string | null>(null)

  const {
    data: proposals = [],
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<ReviewProposal[]>({
    queryKey: activeTab === 'pending' ? queryKeys.reviewProposals : ['review-proposals', 'resolved'],
    queryFn: () => apiClient<ReviewProposal[]>(`/api/career/review-proposals?status=${activeTab}`),
    refetchInterval: activeTab === 'pending' ? 10000 : false,
  })

  const resolveMutation = useMutation({
    mutationFn: ({
      proposalId,
      action,
      payload,
    }: {
      proposalId: string
      opportunityId?: string | null
      action: 'accepted' | 'edited' | 'dismissed'
      payload?: ResolveReviewProposalPayload
    }) =>
      apiClient(`/api/career/review-proposals/${proposalId}/resolve?action=${action}`, {
        method: 'POST',
        body: payload ? JSON.stringify(payload) : undefined,
      }),
    onMutate: ({ proposalId, action }) => {
      setActionError(null)
      setResolvingKey(`${proposalId}:${action}`)
    },
    onSuccess: (_data, vars) => {
      setEditingId(null)
      void queryClient.invalidateQueries({ queryKey: queryKeys.reviewProposals })
      void queryClient.invalidateQueries({ queryKey: ['review-proposals', 'resolved'] })
      void queryClient.invalidateQueries({ queryKey: queryKeys.opportunities })
      void queryClient.invalidateQueries({ queryKey: queryKeys.analyticsFunnel })
      if (vars.opportunityId) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.opportunity(vars.opportunityId) })
      }
    },
    onError: (err) => {
      setActionError(err instanceof Error ? err.message : 'Unable to resolve review proposal.')
    },
    onSettled: () => {
      setResolvingKey(null)
    },
  })

  const startEdit = (proposal: ReviewProposal) => {
    // Start from the record as it is now: the proposal can be older than the latest email
    const proposed = proposal.proposed_changes
    const proposedStage =
      typeof proposed.stage === 'string' && proposed.stage in STAGE_META
        ? (proposed.stage as OpportunityStatus)
        : null
    setEditRole(
      proposal.current_role_title ||
        (typeof proposed.role_title === 'string' && proposed.role_title) ||
        ''
    )
    setEditStage(proposal.current_status || proposedStage || 'applied')
    setActionError(null)
    setEditingId(proposal.id)
  }

  const handleEditSubmit = (e: FormEvent, proposal: ReviewProposal) => {
    e.preventDefault()
    if (!editRole.trim()) {
      setActionError('Role title cannot be empty.')
      return
    }
    resolveMutation.mutate({
      proposalId: proposal.id,
      opportunityId: proposal.opportunity_id,
      action: 'edited',
      payload: {
        role_title: editRole.trim(),
        stage: editStage,
      },
    })
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">
            Human Review Queue
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Accept confirms the application as it is now. Edit corrects it. Dismiss leaves it alone.
          </p>
        </div>

        <div role="tablist" aria-label="Review proposal status" className="inline-flex rounded-lg border border-border bg-rail p-1 self-start sm:self-auto">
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
            {activeTab === 'pending' && (
              <span className="text-ink-muted tabular-nums">{formatNumber(proposals.length)}</span>
            )}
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
            <span>Resolved</span>
          </button>
        </div>
      </div>

      {actionError && (
        <Alert variant="danger" onDismiss={() => setActionError(null)}>
          {actionError}
        </Alert>
      )}

      {isLoading && (
        <div className="space-y-4" role="status" aria-live="polite" aria-label="Loading review queue">
          <Skeleton className="h-48 w-full" />
          <Skeleton className="h-48 w-full" />
        </div>
      )}

      {isError && (
        <Alert
          variant="danger"
          title="Could not load review proposals"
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
          {error instanceof Error ? error.message : 'Unable to load human review items.'}
        </Alert>
      )}

      {!isLoading && !isError && proposals.length === 0 && (
        <EmptyState
          icon={<FileCheck2 className="h-5 w-5" />}
          title={activeTab === 'pending' ? 'All caught up' : 'No resolved review history yet'}
          description={
            activeTab === 'pending'
              ? 'There are no low-confidence extractions or conflicting matches waiting for confirmation.'
              : 'Accepted, edited, and dismissed proposals are preserved here for auditability.'
          }
        />
      )}

      {!isLoading && !isError && proposals.length > 0 && (
        <div className="space-y-4">
          {proposals.map((proposal) => {
            const changes = proposal.proposed_changes || {}
            const gmailUrl = buildGmailThreadUrl(proposal.gmail_thread_id, settings?.mailbox_email)
            const confidence =
              typeof changes.confidence === 'number' ? changes.confidence : null
            const proposedStageKey =
              typeof changes.stage === 'string' && changes.stage in STAGE_META
                ? (changes.stage as OpportunityStatus)
                : null
            const currentStageMeta = proposal.current_status
              ? STAGE_META[proposal.current_status]
              : null
            const proposedStageMeta = proposedStageKey ? STAGE_META[proposedStageKey] : null

            const isEditingThis = editingId === proposal.id
            const isAccepting = resolvingKey === `${proposal.id}:accepted`
            const isEditingSaving = resolvingKey === `${proposal.id}:edited`
            const isDismissing = resolvingKey === `${proposal.id}:dismissed`
            const anyBusy = isAccepting || isEditingSaving || isDismissing

            return (
              <Card key={proposal.id}>
                <CardHeader className="flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      {proposal.opportunity_id ? (
                        <Link
                          to={`/opportunities/${proposal.opportunity_id}`}
                          className="text-base font-semibold text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                        >
                          {proposal.current_company_name ||
                            (typeof changes.company_name === 'string' && changes.company_name) ||
                            'Linked Opportunity'}
                        </Link>
                      ) : (
                        <CardTitle>
                          {(typeof changes.company_name === 'string' && changes.company_name) ||
                            'Proposed Opportunity'}
                        </CardTitle>
                      )}
                      <Badge variant="warning">
                        {proposal.proposal_type.replace(/_/g, ' ')}
                      </Badge>
                      {confidence !== null && (
                        <Badge variant="neutral">
                          {formatPercent(confidence)} confidence
                        </Badge>
                      )}
                      {proposal.status !== 'pending' && (
                        <Badge variant={proposal.status === 'dismissed' ? 'neutral' : 'offer'}>
                          {proposal.status}
                        </Badge>
                      )}
                    </div>
                    <p className="text-xs text-ink-muted tabular-nums">
                      Flagged {formatDateTime(proposal.created_at, timeZone)}
                      {proposal.resolved_at
                        ? ` · Resolved ${formatDateTime(proposal.resolved_at, timeZone)}`
                        : ''}
                    </p>
                  </div>

                  {proposal.status === 'pending' && !isEditingThis && (
                    <div className="flex flex-wrap items-center gap-2 shrink-0">
                      <Button
                        variant="primary"
                        size="sm"
                        isLoading={isAccepting}
                        disabled={anyBusy}
                        leftIcon={<Check className="h-3.5 w-3.5" />}
                        onClick={() =>
                          resolveMutation.mutate({
                            proposalId: proposal.id,
                            opportunityId: proposal.opportunity_id,
                            action: 'accepted',
                          })
                        }
                      >
                        Accept
                      </Button>
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={anyBusy}
                        leftIcon={<Edit3 className="h-3.5 w-3.5" />}
                        onClick={() => startEdit(proposal)}
                      >
                        Edit
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        isLoading={isDismissing}
                        disabled={anyBusy}
                        leftIcon={<X className="h-3.5 w-3.5" />}
                        onClick={() =>
                          resolveMutation.mutate({
                            proposalId: proposal.id,
                            opportunityId: proposal.opportunity_id,
                            action: 'dismissed',
                          })
                        }
                      >
                        Dismiss
                      </Button>
                    </div>
                  )}
                </CardHeader>

                <CardContent className="space-y-4">
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
                    {/* Left: Source Email Evidence */}
                    <div className="rounded-xl border border-border bg-subtle p-4 space-y-2 lg:col-span-6">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                          Source Email Evidence
                        </span>
                        {gmailUrl && (
                          <a
                            href={gmailUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
                          >
                            <Mail className="h-3 w-3" aria-hidden="true" />
                            <span>Open in Gmail</span>
                            <ExternalLink className="h-3 w-3" aria-hidden="true" />
                          </a>
                        )}
                      </div>
                      <div className="text-sm font-medium text-ink">
                        {proposal.email_subject || 'Email subject unavailable'}
                      </div>
                      {proposal.email_sender && (
                        <div className="text-xs text-ink-muted truncate">
                          From: {proposal.email_sender}
                        </div>
                      )}
                      {(proposal.email_evidence || proposal.email_snippet) && (
                        <blockquote className="rounded-lg border border-border bg-surface px-3 py-2 text-xs text-ink-secondary leading-relaxed">
                          {proposal.email_evidence || proposal.email_snippet}
                        </blockquote>
                      )}
                    </div>

                    {/* Right: Current vs Proposed Diff */}
                    <div className="rounded-xl border border-border bg-subtle p-4 space-y-3 lg:col-span-6">
                      <div className="text-xs font-semibold uppercase tracking-wider text-ink-secondary">
                        Now vs. When Flagged
                      </div>

                      <dl className="grid grid-cols-2 gap-3 text-xs">
                        <div>
                          <dt className="text-ink-muted">Role now</dt>
                          <dd className="mt-0.5 font-medium text-ink">
                            {proposal.current_role_title || 'Unassigned'}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-ink-muted">Role when flagged</dt>
                          <dd className="mt-0.5 font-medium text-primary">
                            {(typeof changes.role_title === 'string' && changes.role_title) ||
                              'Not specified'}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-ink-muted">Stage now</dt>
                          <dd className="mt-1">
                            {currentStageMeta ? (
                              <Badge variant={currentStageMeta.variant} dot>
                                {currentStageMeta.label}
                              </Badge>
                            ) : (
                              <span className="text-ink-muted">None</span>
                            )}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-ink-muted">Stage in this email</dt>
                          <dd className="mt-1">
                            {proposedStageMeta ? (
                              <Badge variant={proposedStageMeta.variant} dot>
                                {proposedStageMeta.label}
                              </Badge>
                            ) : (
                              <span className="text-ink-muted">
                                {typeof changes.stage === 'string'
                                  ? changes.stage
                                  : 'Not specified'}
                              </span>
                            )}
                          </dd>
                        </div>
                      </dl>

                      {typeof changes.reason === 'string' && changes.reason && (
                        <div className="border-t border-border pt-2.5 text-xs text-ink-secondary leading-relaxed">
                          <span className="font-medium text-ink">Reason: </span>
                          {changes.reason}
                        </div>
                      )}
                    </div>
                  </div>

                  {isEditingThis && (
                    <form
                      onSubmit={(e) => handleEditSubmit(e, proposal)}
                      className="rounded-xl border border-primary-border bg-primary-tint/40 p-4 space-y-4"
                    >
                      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                        <Input
                          label="Confirmed Role Title"
                          value={editRole}
                          onChange={(e) => setEditRole(e.target.value)}
                          required
                        />
                        <Select
                          label="Confirmed Stage"
                          value={editStage}
                          onChange={(e) => setEditStage(e.target.value as OpportunityStatus)}
                          options={ALL_STATUS_OPTIONS}
                        />
                      </div>

                      <div className="flex flex-wrap items-center justify-end gap-2">
                        <Button
                          variant="secondary"
                          size="sm"
                          disabled={isEditingSaving}
                          onClick={() => setEditingId(null)}
                        >
                          Cancel
                        </Button>
                        <Button
                          type="submit"
                          variant="primary"
                          size="sm"
                          isLoading={isEditingSaving}
                          loadingText="Saving…"
                        >
                          Save & Accept
                        </Button>
                      </div>
                    </form>
                  )}
                </CardContent>
              </Card>
            )
          })}
        </div>
      )}
    </div>
  )
}
