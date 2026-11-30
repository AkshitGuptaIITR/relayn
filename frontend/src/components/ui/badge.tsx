import type { HTMLAttributes } from 'react'
import { cn } from '../../lib/cn'

export type BadgeVariant = 'neutral' | 'primary' | 'interview' | 'offer' | 'warning' | 'danger'

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant
  dot?: boolean
}

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  neutral: 'bg-stage-neutral-bg text-stage-neutral-ink border-border',
  primary: 'bg-primary-tint text-primary border-primary-border',
  interview: 'bg-interview-tint text-interview border-interview-border',
  offer: 'bg-offer-tint text-offer border-offer-border',
  warning: 'bg-warning-tint text-warning border-warning-border',
  danger: 'bg-danger-tint text-danger border-danger-border',
}

const DOT_CLASSES: Record<BadgeVariant, string> = {
  neutral: 'bg-ink-muted',
  primary: 'bg-primary',
  interview: 'bg-interview',
  offer: 'bg-offer',
  warning: 'bg-warning',
  danger: 'bg-danger',
}

export function Badge({
  variant = 'neutral',
  dot = false,
  className,
  children,
  ...props
}: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium leading-5 tabular-nums whitespace-nowrap',
        VARIANT_CLASSES[variant],
        className
      )}
      {...props}
    >
      {dot && (
        <span
          className={cn('h-1.5 w-1.5 rounded-full shrink-0', DOT_CLASSES[variant])}
          aria-hidden="true"
        />
      )}
      {children}
    </span>
  )
}
