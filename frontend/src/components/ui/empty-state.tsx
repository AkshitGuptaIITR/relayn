import type { ReactNode } from 'react'
import { cn } from '../../lib/cn'

export interface EmptyStateProps {
  icon?: ReactNode
  title: string
  description: string
  action?: ReactNode
  className?: string
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        'flex flex-col items-center justify-center rounded-xl border border-dashed border-border-strong bg-surface px-6 py-12 text-center',
        className
      )}
    >
      {icon && (
        <div
          className="mb-3 inline-flex h-11 w-11 items-center justify-center rounded-lg bg-muted text-ink-secondary"
          aria-hidden="true"
        >
          {icon}
        </div>
      )}
      <h2 className="text-base font-semibold text-ink text-balance">{title}</h2>
      <p className="mt-1.5 max-w-md text-sm text-ink-muted leading-relaxed text-pretty">
        {description}
      </p>
      {action && <div className="mt-5 flex flex-wrap items-center justify-center gap-3">{action}</div>}
    </div>
  )
}
