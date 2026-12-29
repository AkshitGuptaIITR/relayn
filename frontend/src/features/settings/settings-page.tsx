import { useEffect, useState, type FormEvent } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Bot, CalendarPlus, Database, Mail, RefreshCw, Trash2, Unlink } from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import { formatDateTime, formatNumber } from '../../lib/format'
import { queryKeys, refreshCareerData } from '../../lib/query-keys'
import type {
  LifecycleActionResponse,
  SettingsData,
  UpdateSettingsRequest,
} from '../../types/settings'
import type { JobStatus, SyncTriggerResponse } from '../../types/sync'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card'
import { ConfirmDialog } from '../../components/ui/confirm-dialog'
import { Input } from '../../components/ui/input'
import { Select } from '../../components/ui/select'
import { Skeleton } from '../../components/ui/skeleton'

const COMMON_TIMEZONES = [
  'UTC',
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Berlin',
  'Asia/Kolkata',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Australia/Sydney',
]

function formatOAuthError(code: string): string {
  switch (code) {
    case 'access_denied':
      return 'Google OAuth consent was denied. No mailbox tokens were saved.'
    case 'invalid_oauth_state':
      return 'OAuth state expired or was already used. Please try connecting again.'
    case 'token_exchange_failed':
      return 'Could not exchange Google authorization code for tokens. Verify your OAuth client credentials and redirect URI.'
    case 'profile_fetch_failed':
      return 'Connected with Google, but failed to fetch your Gmail profile address.'
    case 'gmail_permission_missing':
      return 'Gmail access was not granted. Connect again and leave the Gmail box ticked.'
    case 'missing_oauth_params':
      return 'Google callback was missing authorization parameters.'
    default:
      return `Google connection error: ${code}`
  }
}

export function SettingsPage() {
  const queryClient = useQueryClient()
  const { refreshAuth } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()

  const [banner, setBanner] = useState<{ variant: 'success' | 'danger' | 'info'; message: string } | null>(
    () => {
      const connected = searchParams.get('connected')
      const oauthError = searchParams.get('error')
      if (connected === 'true') {
        return {
          variant: 'success',
          message: 'Gmail account connected successfully with read-only access.',
        }
      }
      if (oauthError) {
        return {
          variant: 'danger',
          message: formatOAuthError(oauthError),
        }
      }
      return null
    }
  )
  const [disconnectOpen, setDisconnectOpen] = useState(false)
  const [purgeOpen, setPurgeOpen] = useState(false)

  const [draftTimezone, setDraftTimezone] = useState<string | null>(null)
  const [draftDemoMode, setDraftDemoMode] = useState<boolean | null>(null)
  const [draftName, setDraftName] = useState<string | null>(null)
  const [draftOutreachGoal, setDraftOutreachGoal] = useState<string | null>(null)
  const [draftApplicationGoal, setDraftApplicationGoal] = useState<string | null>(null)

  const {
    data: settings,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<SettingsData>({
    queryKey: queryKeys.settings,
    queryFn: () => apiClient<SettingsData>('/api/settings'),
  })

  const { data: syncStatus } = useQuery<JobStatus>({
    queryKey: queryKeys.syncStatus,
    queryFn: () => apiClient<JobStatus>('/api/sync/status'),
    refetchInterval: 8000,
  })

  // Strip one-time OAuth redirect params after capturing initial banner
  useEffect(() => {
    const connected = searchParams.get('connected')
    const oauthError = searchParams.get('error')
    if (!connected && !oauthError) return

    if (connected === 'true') {
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings })
      void queryClient.invalidateQueries({ queryKey: queryKeys.syncStatus })
    }

    const next = new URLSearchParams(searchParams)
    next.delete('connected')
    next.delete('error')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams, queryClient])

  const selectedTimezone = draftTimezone ?? settings?.timezone ?? 'UTC'
  const selectedDemoMode = draftDemoMode ?? settings?.is_demo_mode ?? false

  const selectedName = draftName ?? settings?.owner_name ?? ''
  const selectedOutreachGoal = draftOutreachGoal ?? String(settings?.weekly_outreach_goal ?? '')
  const selectedApplicationGoal = draftApplicationGoal ?? String(settings?.weekly_application_goal ?? '')

  const updatePrefsMutation = useMutation({
    mutationFn: (payload: UpdateSettingsRequest) =>
      apiClient<SettingsData>('/api/settings', {
        method: 'PATCH',
        body: JSON.stringify(payload),
      }),
    onSuccess: async (updated) => {
      queryClient.setQueryData(queryKeys.settings, updated)
      setDraftTimezone(null)
      setDraftDemoMode(null)
      setDraftName(null)
      setDraftOutreachGoal(null)
      setDraftApplicationGoal(null)
      await refreshAuth()
      void refreshCareerData(queryClient)
      setBanner({ variant: 'success', message: 'Workspace preferences saved.' })
    },
    onError: (err) => {
      setBanner({
        variant: 'danger',
        message: err instanceof Error ? err.message : 'Unable to save preferences.',
      })
    },
  })

  const connectGoogleMutation = useMutation({
    mutationFn: () => apiClient<{ authorization_url: string }>('/api/auth/google/connect'),
    onSuccess: (data) => {
      window.location.href = data.authorization_url
    },
    onError: (err) => {
      setBanner({
        variant: 'danger',
        message: err instanceof Error ? err.message : 'Could not initiate Google OAuth.',
      })
    },
  })

  const disconnectMutation = useMutation({
    mutationFn: () => apiClient<LifecycleActionResponse>('/api/settings/disconnect', { method: 'POST' }),
    onSuccess: (data) => {
      setDisconnectOpen(false)
      setBanner({ variant: 'info', message: data.message })
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings })
      void queryClient.invalidateQueries({ queryKey: queryKeys.syncStatus })
    },
    onError: (err) => {
      setDisconnectOpen(false)
      setBanner({
        variant: 'danger',
        message: err instanceof Error ? err.message : 'Could not disconnect mailbox.',
      })
    },
  })

  const syncNowMutation = useMutation<SyncTriggerResponse, Error>({
    mutationFn: () => apiClient<SyncTriggerResponse>('/api/sync/trigger', { method: 'POST' }),
    onSuccess: (data) => {
      setBanner({ variant: 'success', message: data.message })
      void refreshCareerData(queryClient)
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings })
    },
    onError: (err) => {
      setBanner({ variant: 'danger', message: err.message || 'Sync trigger failed.' })
    },
  })

  const retryFailedMutation = useMutation<{ message: string; retried: number }, Error>({
    mutationFn: () => apiClient('/api/sync/retry-failed', { method: 'POST' }),
    onSuccess: (data) => {
      setBanner({ variant: 'info', message: data.message })
      void queryClient.invalidateQueries({ queryKey: queryKeys.syncStatus })
    },
    onError: (err) => {
      setBanner({ variant: 'danger', message: err.message || 'Unable to re-queue failed jobs.' })
    },
  })

  const purgeMutation = useMutation({
    mutationFn: () => apiClient<LifecycleActionResponse>('/api/settings/purge', { method: 'POST' }),
    onSuccess: (data) => {
      setPurgeOpen(false)
      setBanner({ variant: 'info', message: data.message })
      void queryClient.invalidateQueries({ queryKey: queryKeys.settings })
      void queryClient.invalidateQueries({ queryKey: queryKeys.syncStatus })
      void queryClient.invalidateQueries({ queryKey: queryKeys.opportunities })
      void queryClient.invalidateQueries({ queryKey: queryKeys.reviewProposals })
      void queryClient.invalidateQueries({ queryKey: queryKeys.followUps })
      void queryClient.invalidateQueries({ queryKey: queryKeys.contacts })
      void queryClient.invalidateQueries({ queryKey: queryKeys.analyticsFunnel })
    },
    onError: (err) => {
      setPurgeOpen(false)
      setBanner({
        variant: 'danger',
        message: err instanceof Error ? err.message : 'Data purge failed.',
      })
    },
  })

  const handleSavePrefs = (e: FormEvent) => {
    e.preventDefault()
    updatePrefsMutation.mutate({
      timezone: selectedTimezone,
      is_demo_mode: selectedDemoMode,
      owner_name: selectedName.trim() || null,
      weekly_outreach_goal: Number(selectedOutreachGoal) || null,
      weekly_application_goal: Number(selectedApplicationGoal) || null,
    })
  }

  const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone
  const timezoneChoices = Array.from(
    new Set([
      ...(settings?.timezone ? [settings.timezone] : []),
      ...(browserTz ? [browserTz] : []),
      ...COMMON_TIMEZONES,
    ])
  )

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">
          Settings & Mailbox Lifecycle
        </h1>
        <p className="mt-1 text-sm text-ink-muted">
          Manage your Gmail connection, display preferences, background worker health, and local data.
        </p>
      </div>

      {banner && (
        <Alert variant={banner.variant} onDismiss={() => setBanner(null)}>
          {banner.message}
        </Alert>
      )}

      {isLoading && (
        <div className="space-y-4" role="status" aria-live="polite" aria-label="Loading settings">
          <Skeleton className="h-44 w-full" />
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      )}

      {isError && (
        <Alert
          variant="danger"
          title="Could not load settings"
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
          {error instanceof Error ? error.message : 'Unable to fetch installation settings.'}
        </Alert>
      )}

      {!isLoading && !isError && settings && (
        <>
          {/* 1. Gmail Integration */}
          <Card>
            <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
              <div className="flex items-start gap-3">
                <div
                  className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-primary-tint text-primary"
                  aria-hidden="true"
                >
                  <Mail className="h-5 w-5" />
                </div>
                <div>
                  <CardTitle>Google account</CardTitle>
                  <CardDescription>
                    Read-only access. Relayn cannot send, change or delete anything.
                  </CardDescription>
                </div>
              </div>

              <Badge
                variant={
                  settings.has_google_credentials
                    ? 'offer'
                    : settings.is_demo_mode
                    ? 'warning'
                    : 'neutral'
                }
                dot
              >
                {settings.has_google_credentials
                  ? 'Live Gmail Connected'
                  : settings.is_demo_mode
                  ? 'Demo Mode'
                  : 'Offline Fixtures'}
              </Badge>
            </CardHeader>

            <CardContent className="space-y-4">
              <dl className="grid grid-cols-1 gap-3 rounded-xl border border-border bg-subtle p-4 text-sm sm:grid-cols-3">
                <div>
                  <dt className="text-xs text-ink-muted">Mailbox Identity</dt>
                  <dd className="mt-0.5 truncate font-medium text-ink">
                    {settings.mailbox_email || 'Synthetic local fixtures'}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-ink-muted">Sync State</dt>
                  <dd className="mt-0.5 font-medium capitalize text-ink">{settings.sync_status}</dd>
                </div>
                <div>
                  <dt className="text-xs text-ink-muted">Calendar</dt>
                  <dd className="mt-0.5 font-medium text-ink">
                    {!settings.has_calendar_access
                      ? 'Not connected'
                      : settings.calendar_error
                      ? 'Sync error'
                      : settings.calendar_synced_at
                      ? `Synced ${formatDateTime(settings.calendar_synced_at, settings.timezone)}`
                      : 'Connected, first sync pending'}
                  </dd>
                </div>
              </dl>

              {!settings.google_oauth_configured && !settings.has_google_credentials && (
                <Alert variant="info" title="Google OAuth not configured in .env">
                  Add <code>GOOGLE_CLIENT_ID</code> and <code>GOOGLE_CLIENT_SECRET</code> to your
                  root <code>.env</code> file and restart the backend to connect a real Gmail inbox.
                </Alert>
              )}

              {settings.calendar_error && <Alert variant="warning">{settings.calendar_error}</Alert>}
              {settings.has_google_credentials && !settings.has_calendar_access && (
                <Alert
                  variant="info"
                  title="Add your calendar"
                  action={
                    <Button
                      variant="secondary"
                      size="sm"
                      isLoading={connectGoogleMutation.isPending}
                      leftIcon={<CalendarPlus className="h-4 w-4" />}
                      onClick={() => connectGoogleMutation.mutate()}
                    >
                      Add calendar
                    </Button>
                  }
                >
                  Booked interviews then appear by themselves, with the right time and meeting link. Google asks for
                  permission again, and only events about your job search are stored.
                </Alert>
              )}

              <div className="flex flex-wrap items-center gap-3">
                {!settings.has_google_credentials ? (
                  <Button
                    variant="primary"
                    isLoading={connectGoogleMutation.isPending}
                    disabled={!settings.google_oauth_configured}
                    leftIcon={<Mail className="h-4 w-4" />}
                    onClick={() => connectGoogleMutation.mutate()}
                  >
                    Connect Real Gmail Account
                  </Button>
                ) : (
                  <Button
                    variant="secondary"
                    leftIcon={<Unlink className="h-4 w-4" />}
                    onClick={() => setDisconnectOpen(true)}
                  >
                    Disconnect Mailbox
                  </Button>
                )}
              </div>
            </CardContent>
          </Card>

          {/* 2. Workspace Preferences */}
          <Card>
            <CardHeader>
              <CardTitle>Workspace Preferences</CardTitle>
              <CardDescription>
                Your name, weekly goals and time zone.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleSavePrefs} className="space-y-4">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Input
                    label="Your name"
                    value={selectedName}
                    onChange={(e) => setDraftName(e.target.value)}
                    maxLength={128}
                    autoComplete="name"
                    hint="Signs your drafts. Empty means the name on your sent emails."
                  />
                  <div className="grid grid-cols-2 gap-3">
                    <Input
                      label="Cold emails a week"
                      type="number"
                      min={0}
                      max={500}
                      value={selectedOutreachGoal}
                      onChange={(e) => setDraftOutreachGoal(e.target.value)}
                      hint="Goal, optional"
                    />
                    <Input
                      label="Applications a week"
                      type="number"
                      min={0}
                      max={500}
                      value={selectedApplicationGoal}
                      onChange={(e) => setDraftApplicationGoal(e.target.value)}
                      hint="Goal, optional"
                    />
                  </div>
                  <Select
                    label="Display Time Zone"
                    value={selectedTimezone}
                    onChange={(e) => setDraftTimezone(e.target.value)}
                    options={timezoneChoices.map((tz) => ({ value: tz, label: tz }))}
                    hint="Used to render interview schedules and email timestamps."
                  />

                  <div className="space-y-1.5">
                    <span className="block text-sm font-medium text-ink">Ingestion Mode</span>
                    <label
                      htmlFor="demo-mode-toggle"
                      className="flex min-h-10 items-center gap-2.5 rounded-lg border border-border bg-subtle px-3 py-2 text-sm text-ink cursor-pointer"
                    >
                      <input
                        id="demo-mode-toggle"
                        type="checkbox"
                        checked={selectedDemoMode}
                        onChange={(e) => setDraftDemoMode(e.target.checked)}
                        className="h-4 w-4 rounded border-border-strong accent-primary cursor-pointer"
                      />
                      <span>Label workspace as Demo Mode</span>
                    </label>
                    <p className="text-xs text-ink-muted">
                      Master password and secrets stay environment-controlled in <code>.env</code>.
                    </p>
                  </div>
                </div>

                <div className="flex justify-end">
                  <Button
                    type="submit"
                    variant="primary"
                    size="sm"
                    isLoading={updatePrefsMutation.isPending}
                    loadingText="Saving…"
                  >
                    Save preferences
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>

          {/* 3. Background Worker & Sync Diagnostics */}
          <Card>
            <CardHeader className="flex-row items-start justify-between gap-4 space-y-0">
              <div className="flex items-start gap-3">
                <div
                  className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-muted text-ink-secondary"
                  aria-hidden="true"
                >
                  <Database className="h-5 w-5" />
                </div>
                <div>
                  <CardTitle>Worker & Queue Diagnostics</CardTitle>
                  <CardDescription>
                    Background ingestion counters, history cursor, and failed job recovery.
                  </CardDescription>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {(syncStatus?.failed_jobs ?? 0) > 0 && (
                  <Button
                    variant="secondary"
                    size="sm"
                    isLoading={retryFailedMutation.isPending}
                    onClick={() => retryFailedMutation.mutate()}
                  >
                    Retry failed ({formatNumber(syncStatus?.failed_jobs ?? 0)})
                  </Button>
                )}
                <Button
                  variant="secondary"
                  size="sm"
                  isLoading={syncNowMutation.isPending || syncStatus?.sync_status === 'syncing'}
                  loadingText="Syncing…"
                  leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
                  onClick={() => syncNowMutation.mutate()}
                >
                  Sync now
                </Button>
              </div>
            </CardHeader>

            <CardContent className="space-y-4">
              {syncStatus?.sync_error && (
                <Alert variant="danger" title="Latest sync error">
                  {syncStatus.sync_error}
                </Alert>
              )}

              <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                <div className="rounded-lg border border-border bg-subtle p-3">
                  <dt className="text-xs text-ink-muted">Messages</dt>
                  <dd className="mt-1 text-lg font-semibold text-ink tabular-nums">
                    {formatNumber(syncStatus?.total_messages ?? 0)}
                  </dd>
                </div>
                <div className="rounded-lg border border-border bg-subtle p-3">
                  <dt className="text-xs text-ink-muted">Queued</dt>
                  <dd className="mt-1 text-lg font-semibold text-warning tabular-nums">
                    {formatNumber(syncStatus?.queued_jobs ?? 0)}
                  </dd>
                </div>
                <div className="rounded-lg border border-border bg-subtle p-3">
                  <dt className="text-xs text-ink-muted">Running</dt>
                  <dd className="mt-1 text-lg font-semibold text-primary tabular-nums">
                    {formatNumber(syncStatus?.running_jobs ?? 0)}
                  </dd>
                </div>
                <div className="rounded-lg border border-border bg-subtle p-3">
                  <dt className="text-xs text-ink-muted">Completed</dt>
                  <dd className="mt-1 text-lg font-semibold text-offer tabular-nums">
                    {formatNumber(syncStatus?.completed_jobs ?? 0)}
                  </dd>
                </div>
                <div className="rounded-lg border border-border bg-subtle p-3">
                  <dt className="text-xs text-ink-muted">Failed</dt>
                  <dd
                    className={`mt-1 text-lg font-semibold tabular-nums ${
                      (syncStatus?.failed_jobs ?? 0) > 0 ? 'text-danger' : 'text-ink'
                    }`}
                  >
                    {formatNumber(syncStatus?.failed_jobs ?? 0)}
                  </dd>
                </div>
              </dl>

              <p className="text-xs text-ink-muted tabular-nums">
                Last successful sync:{' '}
                {syncStatus?.last_synced_at
                  ? formatDateTime(syncStatus.last_synced_at, settings.timezone)
                  : 'Never'}
                {syncStatus?.last_history_id ? ` · Cursor #${syncStatus.last_history_id}` : ''}
              </p>
            </CardContent>
          </Card>

          {/* 4. AI Extraction Engine */}
          <Card>
            <CardHeader className="flex-row items-start gap-3 space-y-0">
              <div
                className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-primary-tint text-primary"
                aria-hidden="true"
              >
                <Bot className="h-5 w-5" />
              </div>
              <div>
                <CardTitle>AI Extraction Engine</CardTitle>
                <CardDescription>
                  Active extraction provider, model configuration, and data boundary.
                </CardDescription>
              </div>
            </CardHeader>

            <CardContent className="space-y-3">
              <dl className="grid grid-cols-1 gap-3 rounded-xl border border-border bg-subtle p-4 text-sm sm:grid-cols-3">
                <div>
                  <dt className="text-xs text-ink-muted">Orchestrator</dt>
                  <dd className="mt-0.5 font-mono text-xs font-medium text-ink">
                    {settings.mail_reader === 'claude' ? 'local MCP server' : settings.ai_framework}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-ink-muted">Configured Provider</dt>
                  <dd className="mt-0.5 font-medium capitalize text-ink">
                    {settings.mail_reader === 'claude' ? 'Claude' : settings.ai_provider}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-ink-muted">Active Model</dt>
                  <dd className="mt-0.5 font-mono text-xs text-ink">
                    {settings.mail_reader === 'claude' ? 'Claude app' : settings.ai_model}
                  </dd>
                </div>
              </dl>

              <p className="text-xs text-ink-muted leading-relaxed">
                {settings.mail_reader === 'claude'
                  ? 'Claude reads your Gmail through its own connection and saves job emails here. Relayn does not fetch Gmail, and no email is sent to Gemini to be read.'
                  : settings.ai_provider === 'gemini'
                  ? 'When Gemini extraction is enabled, sanitized plain-text email subjects and bodies are sent to the configured Gemini API for structured classification.'
                  : 'Running in deterministic local fixture mode. No email contents are transmitted to external LLM providers.'}
              </p>
            </CardContent>
          </Card>

          {/* 5. Danger Zone */}
          <Card className="border-danger-border">
            <CardHeader className="flex-row items-start gap-3 space-y-0">
              <div
                className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-danger-tint text-danger"
                aria-hidden="true"
              >
                <Trash2 className="h-5 w-5" />
              </div>
              <div>
                <CardTitle>Danger Zone: Purge Career Data</CardTitle>
                <CardDescription>
                  Permanently remove all imported emails, opportunities, rounds, contacts, and tasks.
                </CardDescription>
              </div>
            </CardHeader>

            <CardContent className="space-y-4">
              <Alert variant="danger">
                Purging removes all extracted career records and imported messages from your local
                PostgreSQL database while preserving your master password and workspace preferences.
              </Alert>

              <Button
                variant="danger"
                leftIcon={<Trash2 className="h-4 w-4" />}
                onClick={() => setPurgeOpen(true)}
              >
                Purge All Career Data
              </Button>
            </CardContent>
          </Card>

          {/* Disconnect Confirmation */}
          <ConfirmDialog
            open={disconnectOpen}
            title="Disconnect Gmail mailbox?"
            description="Your OAuth tokens will be removed and automatic syncing will stop. Imported opportunities, interview notes, and timeline events will stay saved."
            confirmLabel="Disconnect mailbox"
            variant="danger"
            isPending={disconnectMutation.isPending}
            onConfirm={() => disconnectMutation.mutate()}
            onCancel={() => setDisconnectOpen(false)}
          />

          {/* Purge Confirmation */}
          <ConfirmDialog
            open={purgeOpen}
            title="Permanently purge all career data?"
            description="This deletes every opportunity, interview round, contact, follow-up, review proposal, and imported email message, and fences off active worker jobs. This cannot be undone."
            confirmLabel="Yes, purge everything"
            variant="danger"
            requiredConfirmText="PURGE"
            isPending={purgeMutation.isPending}
            onConfirm={() => purgeMutation.mutate()}
            onCancel={() => setPurgeOpen(false)}
          />
        </>
      )}
    </div>
  )
}
