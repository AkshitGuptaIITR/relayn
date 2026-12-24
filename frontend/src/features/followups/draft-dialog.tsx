import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, ExternalLink, Sparkles } from 'lucide-react'
import { apiClient } from '../../lib/api'
import { refreshCareerData } from '../../lib/query-keys'
import { useSettings } from '../../lib/use-settings'
import type { Draft, NudgeKind } from '../../types/planner'
import { Alert } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Dialog } from '../../components/ui/dialog'
import { Input } from '../../components/ui/input'
import { Select } from '../../components/ui/select'
import { Skeleton } from '../../components/ui/skeleton'
import { Textarea } from '../../components/ui/textarea'

const KIND_OPTIONS: Array<{ value: NudgeKind; label: string }> = [
  { value: 'reply', label: 'Answer their message' },
  { value: 'thank_you', label: 'Thank-you after an interview' },
  { value: 'follow_up', label: 'Follow-up' },
  { value: 'last_follow_up', label: 'Last follow-up' },
]

export interface DraftTarget {
  opportunityId: string
  title: string
}

/** Write, edit and copy a follow-up. Sending always happens in Gmail. */
export function DraftDialog({ target, onClose }: { target: DraftTarget; onClose: () => void }) {
  const queryClient = useQueryClient()
  const settings = useSettings()
  const [request, setRequest] = useState<{ kind?: NudgeKind; use_ai: boolean }>({ use_ai: false })
  const [edits, setEdits] = useState<{ subject?: string; body?: string }>({})
  const [copied, setCopied] = useState(false)
  const [copyError, setCopyError] = useState(false)

  const { data: draft, isFetching, error } = useQuery<Draft>({
    queryKey: ['draft', target.opportunityId, request],
    queryFn: () =>
      apiClient<Draft>(`/api/nudges/${target.opportunityId}/draft`, {
        method: 'POST',
        body: JSON.stringify(request),
      }),
    staleTime: Infinity,
    gcTime: 0,
  })

  const sentMutation = useMutation({
    mutationFn: () => apiClient(`/api/nudges/${target.opportunityId}/sent`, { method: 'POST' }),
    onSuccess: async () => {
      await refreshCareerData(queryClient)
      onClose()
    },
  })

  const subject = edits.subject ?? draft?.subject ?? ''
  const body = edits.body ?? draft?.body ?? ''
  const hasPlaceholder = /\[[^\]]+\]/.test(body)
  const canUseAi = settings?.ai_provider === 'gemini' && settings.has_gemini_api_key
  // An existing conversation is answered in its thread; a new email opens filled in
  const isReply = Boolean(draft?.thread_url)

  const composeUrl = () => {
    if (!draft?.compose_url) return null
    const url = new URL(draft.compose_url)
    url.searchParams.set('su', subject)
    url.searchParams.set('body', body)
    return url.toString()
  }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(body)
      setCopied(true)
      setCopyError(false)
      window.setTimeout(() => setCopied(false), 2500)
    } catch {
      setCopyError(true)
    }
  }

  const change = (next: { kind?: NudgeKind; use_ai: boolean }) => {
    setEdits({})
    setRequest(next)
  }

  return (
    <Dialog
      title={target.title}
      size="lg"
      onClose={onClose}
      description={
        draft?.to ? (
          <>
            To <span className="font-medium text-ink">{draft.to}</span>
          </>
        ) : isReply ? (
          'Reply in the Gmail conversation'
        ) : undefined
      }
      footer={
        <>
          <Button
            variant="ghost"
            size="sm"
            isLoading={sentMutation.isPending}
            leftIcon={<Check className="h-3.5 w-3.5" />}
            onClick={() => sentMutation.mutate()}
          >
            I sent it
          </Button>
          <Button
            variant="secondary"
            size="sm"
            disabled={!draft}
            leftIcon={<Copy className="h-3.5 w-3.5" />}
            onClick={() => void copy()}
          >
            {copied ? 'Copied' : 'Copy text'}
          </Button>
          {isReply ? (
            <Button
              size="sm"
              rightIcon={<ExternalLink className="h-3.5 w-3.5" />}
              onClick={() => {
                void copy()
                window.open(draft!.thread_url!, '_blank', 'noopener')
              }}
            >
              Copy and open in Gmail
            </Button>
          ) : (
            <Button
              size="sm"
              disabled={!draft?.compose_url}
              rightIcon={<ExternalLink className="h-3.5 w-3.5" />}
              onClick={() => {
                const url = composeUrl()
                if (url) window.open(url, '_blank', 'noopener')
              }}
            >
              Open in Gmail
            </Button>
          )}
        </>
      }
    >
      {error ? (
        <Alert variant="danger">{error instanceof Error ? error.message : 'Could not write a draft.'}</Alert>
      ) : (
        <div className="space-y-4">
          {draft && !draft.to && !isReply && (
            <Alert variant="warning">
              There is nobody to write to yet. Open the opportunity and add the right contact.
            </Alert>
          )}
          {draft?.notice && <Alert variant="info">{draft.notice}</Alert>}
          {copyError && (
            <Alert variant="warning">The browser blocked copying. Select the text and copy it yourself.</Alert>
          )}
          {sentMutation.isError && <Alert variant="danger">{sentMutation.error.message}</Alert>}

          <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
            <div className="flex-1">
              <Select
                label="Type"
                value={request.kind ?? draft?.kind ?? 'follow_up'}
                onChange={(e) => change({ ...request, kind: e.target.value as NudgeKind })}
                options={KIND_OPTIONS}
              />
            </div>
            {canUseAi && (
              <Button
                variant="secondary"
                isLoading={isFetching && request.use_ai}
                loadingText="Writing…"
                leftIcon={<Sparkles className="h-4 w-4" />}
                onClick={() => change({ ...request, use_ai: !request.use_ai })}
              >
                {request.use_ai ? 'Use the standard text' : 'Write with AI'}
              </Button>
            )}
          </div>

          {isFetching || !draft ? (
            <div className="space-y-3" role="status" aria-label="Writing the draft">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-56 w-full" />
            </div>
          ) : (
            <>
              {!isReply && (
                <Input
                  label="Subject"
                  value={subject}
                  onChange={(e) => setEdits({ ...edits, subject: e.target.value })}
                />
              )}
              <Textarea
                label="Message"
                rows={12}
                value={body}
                onChange={(e) => setEdits({ ...edits, body: e.target.value })}
                hint={
                  hasPlaceholder
                    ? 'Replace the parts in [brackets] before you send it.'
                    : 'Relayn never sends email. You send it from Gmail.'
                }
              />
            </>
          )}
        </div>
      )}
    </Dialog>
  )
}
