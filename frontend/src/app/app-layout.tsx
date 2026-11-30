import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Briefcase,
  CheckSquare,
  FileCheck2,
  LayoutDashboard,
  LogOut,
  Mail,
  Menu,
  Settings,
  Users,
  X,
} from 'lucide-react'
import { apiClient } from '../lib/api'
import { cn } from '../lib/cn'
import { formatDateTime } from '../lib/format'
import { queryKeys } from '../lib/query-keys'
import type { ReviewProposal } from '../types/career'
import type { SettingsData } from '../types/settings'
import type { JobStatus } from '../types/sync'
import { Badge, type BadgeVariant } from '../components/ui/badge'
import { useAuth } from './use-auth'

interface NavItem {
  name: string
  path: string
  icon: typeof LayoutDashboard
  end?: boolean
  badgeCount?: number
}

export function AppLayout() {
  const { auth, logout } = useAuth()
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false)

  const { data: syncStatus } = useQuery<JobStatus>({
    queryKey: queryKeys.syncStatus,
    queryFn: () => apiClient<JobStatus>('/api/sync/status'),
    refetchInterval: 10000,
  })

  const { data: settings } = useQuery<SettingsData>({
    queryKey: queryKeys.settings,
    queryFn: () => apiClient<SettingsData>('/api/settings'),
    staleTime: 30000,
  })

  const { data: proposals = [] } = useQuery<ReviewProposal[]>({
    queryKey: queryKeys.reviewProposals,
    queryFn: () => apiClient<ReviewProposal[]>('/api/career/review-proposals'),
    refetchInterval: 15000,
  })

  useEffect(() => {
    if (!mobileMenuOpen) return
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMobileMenuOpen(false)
      }
    }
    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [mobileMenuOpen])

  const pendingReviewsCount = proposals.length
  const isDemoMode = Boolean(settings?.is_demo_mode || auth?.is_demo_mode)
  const timeZone = settings?.timezone || auth?.timezone || 'UTC'

  const mailboxLabel = settings?.has_google_credentials
    ? settings.mailbox_email || 'Gmail connected'
    : isDemoMode
    ? 'Demo mode (fixtures)'
    : 'Offline fixtures (no Gmail)'

  const syncMeta: { variant: BadgeVariant; label: string; pulsing: boolean } =
    syncStatus?.sync_status === 'syncing'
      ? { variant: 'primary', label: 'Syncing…', pulsing: true }
      : syncStatus?.sync_status === 'error'
      ? { variant: 'danger', label: 'Sync error', pulsing: false }
      : syncStatus?.sync_status === 'disconnected'
      ? { variant: 'neutral', label: 'Disconnected', pulsing: false }
      : {
          variant: 'offer',
          label: syncStatus?.last_synced_at
            ? `Synced ${formatDateTime(syncStatus.last_synced_at, timeZone)}`
            : 'Sync idle',
          pulsing: false,
        }

  const navItems: NavItem[] = [
    { name: 'Overview', path: '/', icon: LayoutDashboard, end: true },
    { name: 'Opportunities', path: '/opportunities', icon: Briefcase },
    {
      name: 'Review Queue',
      path: '/review',
      icon: FileCheck2,
      badgeCount: pendingReviewsCount,
    },
    { name: 'Follow-ups', path: '/follow-ups', icon: CheckSquare },
    { name: 'Contacts', path: '/contacts', icon: Users },
    { name: 'Settings', path: '/settings', icon: Settings },
  ]

  const renderNavLinks = (onNavigate?: () => void) => (
    <nav aria-label="Primary" className="flex-1 space-y-1 p-3 overflow-y-auto">
      {navItems.map((item) => {
        const Icon = item.icon
        return (
          <NavLink
            key={item.path}
            to={item.path}
            end={item.end}
            onClick={onNavigate}
            className={({ isActive }) =>
              cn(
                'flex min-h-10 items-center justify-between gap-2 rounded-lg border px-3 py-2 text-sm font-medium transition-colors duration-150',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-1',
                isActive
                  ? 'border-border bg-surface text-primary'
                  : 'border-transparent text-ink-secondary hover:bg-surface/60 hover:text-ink'
              )
            }
          >
            <span className="flex min-w-0 items-center gap-2.5">
              <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
              <span className="truncate">{item.name}</span>
            </span>
            {typeof item.badgeCount === 'number' && item.badgeCount > 0 && (
              <span className="inline-flex min-w-5 items-center justify-center rounded-full bg-warning-tint border border-warning-border px-1.5 py-0.5 text-xs font-semibold text-warning tabular-nums">
                {item.badgeCount}
              </span>
            )}
          </NavLink>
        )
      })}
    </nav>
  )

  const renderSidebarFooter = (onNavigate?: () => void) => (
    <div className="border-t border-border p-3 space-y-2.5">
      <div className="rounded-lg border border-border bg-surface px-3 py-2.5 space-y-1.5">
        <div className="flex items-center justify-between gap-2 text-xs">
          <span className="flex items-center gap-1.5 font-medium text-ink">
            <span
              aria-hidden="true"
              className={cn(
                'h-2 w-2 rounded-full shrink-0',
                syncMeta.variant === 'danger'
                  ? 'bg-danger'
                  : syncMeta.variant === 'primary'
                  ? 'bg-primary'
                  : syncMeta.variant === 'neutral'
                  ? 'bg-ink-muted'
                  : 'bg-offer',
                syncMeta.pulsing && 'animate-pulse'
              )}
            />
            <span className="truncate">{syncMeta.label}</span>
          </span>
          <span className="text-ink-muted shrink-0 tabular-nums">{timeZone}</span>
        </div>
        <p className="truncate text-xs text-ink-muted" title={mailboxLabel}>
          {mailboxLabel}
        </p>
      </div>

      <button
        type="button"
        onClick={() => {
          onNavigate?.()
          void logout()
        }}
        className="flex min-h-10 w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium text-ink-secondary transition-colors duration-150 hover:bg-danger-tint hover:text-danger focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary cursor-pointer"
      >
        <LogOut className="h-4 w-4 shrink-0" aria-hidden="true" />
        <span>Sign out</span>
      </button>
    </div>
  )

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col lg:flex-row">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-primary focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-white focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-primary"
      >
        Skip to main content
      </a>

      {/* Mobile Header */}
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-border bg-rail/95 px-4 backdrop-blur-sm lg:hidden">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => setMobileMenuOpen(true)}
            aria-label="Open navigation menu"
            aria-expanded={mobileMenuOpen}
            aria-controls="mobile-nav-drawer"
            className="inline-flex h-10 w-10 items-center justify-center rounded-lg border border-border bg-surface text-ink hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary cursor-pointer"
          >
            <Menu className="h-5 w-5" aria-hidden="true" />
          </button>
          <Link
            to="/"
            className="flex items-center gap-2 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            <img src="/favicon.svg" alt="" width={24} height={24} className="h-6 w-6 rounded" />
            <span className="font-semibold tracking-tight text-ink">Relayn</span>
          </Link>
        </div>

        <div className="flex items-center gap-2">
          {isDemoMode && (
            <Badge variant="warning" dot>
              Demo
            </Badge>
          )}
          <Badge variant={syncMeta.variant} dot>
            {syncStatus?.sync_status === 'syncing'
              ? 'Syncing…'
              : syncStatus?.sync_status === 'error'
              ? 'Sync error'
              : 'Synced'}
          </Badge>
        </div>
      </header>

      {/* Mobile Slide-Over Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            aria-hidden="true"
            onClick={() => setMobileMenuOpen(false)}
            className="fixed inset-0 bg-zinc-950/35"
          />
          <aside
            id="mobile-nav-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Navigation menu"
            className="relative z-50 flex h-full w-72 max-w-[85vw] flex-col border-r border-border bg-rail overscroll-contain"
          >
            <div className="flex h-14 items-center justify-between border-b border-border px-4">
              <div className="flex items-center gap-2.5">
                <img src="/favicon.svg" alt="" width={24} height={24} className="h-6 w-6 rounded" />
                <span className="font-semibold tracking-tight text-ink">Relayn</span>
              </div>
              <button
                type="button"
                onClick={() => setMobileMenuOpen(false)}
                aria-label="Close navigation menu"
                className="inline-flex h-10 w-10 items-center justify-center rounded-lg text-ink-secondary hover:bg-surface hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary cursor-pointer"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </div>
            {renderNavLinks(() => setMobileMenuOpen(false))}
            {renderSidebarFooter(() => setMobileMenuOpen(false))}
          </aside>
        </div>
      )}

      {/* Desktop Sticky Sidebar */}
      <aside className="hidden lg:flex lg:w-64 lg:shrink-0 lg:flex-col lg:sticky lg:top-0 lg:h-screen border-r border-border bg-rail">
        <div className="flex h-14 items-center justify-between gap-2 border-b border-border px-4">
          <Link
            to="/"
            className="flex items-center gap-2.5 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            <img src="/favicon.svg" alt="" width={26} height={26} className="h-6.5 w-6.5 rounded-md" />
            <span className="text-base font-semibold tracking-tight text-ink">Relayn</span>
          </Link>
          {isDemoMode && (
            <Badge variant="warning" dot>
              Demo
            </Badge>
          )}
        </div>
        {renderNavLinks()}
        {renderSidebarFooter()}
      </aside>

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="hidden lg:flex h-14 items-center justify-between gap-4 border-b border-border bg-surface/85 px-8 backdrop-blur-sm">
          <div className="flex min-w-0 items-center gap-2 text-xs text-ink-secondary">
            <Mail className="h-3.5 w-3.5 shrink-0 text-ink-muted" aria-hidden="true" />
            <span className="truncate font-medium text-ink">{mailboxLabel}</span>
          </div>

          <div className="flex items-center gap-3 text-xs">
            {syncStatus?.sync_status === 'error' ? (
              <Link
                to="/settings"
                className="rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                <Badge variant="danger" dot>
                  Sync error — inspect Settings
                </Badge>
              </Link>
            ) : (
              <Badge variant={syncMeta.variant} dot>
                {syncMeta.label}
              </Badge>
            )}
          </div>
        </div>

        <main id="main-content" tabIndex={-1} className="flex-1 px-4 py-6 sm:px-6 lg:px-8 focus:outline-none">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
