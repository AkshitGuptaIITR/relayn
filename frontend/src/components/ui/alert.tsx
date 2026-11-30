import type { HTMLAttributes, ReactNode } from 'react'
import { AlertCircle, CheckCircle2, Info, AlertTriangle, X } from 'lucide-react'
import { cn } from '../../lib/cn'

export type AlertVariant = 'info' | 'success' | 'warning' | 'danger'

export interface AlertProps extends HTMLAttributes<HTMLDivElement> {
  variant?: AlertVariant
  title?: string
  onDismiss?: () => void
  action?: ReactNode
}

const VARIANT_CLASSES: Record<AlertVariant, string> = {
  info: 'bg-primary-tint border-primary-border text-primary',
  success: 'bg-offer-tint border-offer-border text-offer',
  warning: 'bg-warning-tint border-warning-border text-warning',
  danger: 'bg-danger-tint border-danger-border text-danger',
}

const ICONS = {
  info: Info,
  success: CheckCircle2,
  warning: AlertTriangle,
  danger: AlertCircle,
} as const

export function Alert({
  variant = 'info',
  title,
  onDismiss,
  action,
  className,
  children,
  ...props
}: AlertProps) {
  const Icon = ICONS[variant]
  const isAssertive = variant === 'danger' || variant === 'warning'

  return (
    <div
      role={isAssertive ? 'alert' : 'status'}
      aria-live={isAssertive ? 'assertive' : 'polite'}
      className={cn(
        'flex items-start gap-3 rounded-xl border px-4 py-3 text-sm',
        VARIANT_CLASSES[variant],
        className
      )}
      {...props}
    >
      <Icon className="h-4 w-4 shrink-0 mt-0.5" aria-hidden="true" />
      <div className="min-w-0 flex-1 space-y-1">
        {title && <div className="font-semibold">{title}</div>}
        <div className="leading-relaxed">{children}</div>
      </div>
      {action && <div className="shrink-0">{action}</div>}
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss notification"
          className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md transition-colors hover:bg-black/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-current cursor-pointer"
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      )}
    </div>
  )
}
