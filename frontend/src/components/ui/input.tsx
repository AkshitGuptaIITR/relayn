import { forwardRef, useId, type InputHTMLAttributes, type ReactNode } from 'react'
import { cn } from '../../lib/cn'

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string
  hint?: string
  error?: string
  leftSlot?: ReactNode
  rightSlot?: ReactNode
}

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, hint, error, leftSlot, rightSlot, id, className, ...props },
  ref
) {
  const generatedId = useId()
  const inputId = id ?? generatedId
  const errorId = `${inputId}-error`
  const hintId = `${inputId}-hint`
  const describedBy = [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(' ') || undefined

  return (
    <div className="space-y-1.5">
      {label && (
        <label htmlFor={inputId} className="block text-sm font-medium text-ink">
          {label}
        </label>
      )}
      <div className="relative flex items-center">
        {leftSlot && (
          <span
            className="pointer-events-none absolute left-3 inline-flex items-center text-ink-muted"
            aria-hidden="true"
          >
            {leftSlot}
          </span>
        )}
        <input
          ref={ref}
          id={inputId}
          aria-invalid={Boolean(error) || undefined}
          aria-describedby={describedBy}
          className={cn(
            'block w-full min-h-10 rounded-lg border bg-surface px-3 py-2 text-sm text-ink transition-colors duration-150',
            'placeholder:text-ink-muted',
            'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-1 focus-visible:border-primary',
            'disabled:cursor-not-allowed disabled:bg-muted disabled:opacity-70',
            error ? 'border-danger focus-visible:ring-danger' : 'border-border hover:border-border-strong',
            leftSlot ? 'pl-10' : '',
            rightSlot ? 'pr-10' : '',
            className
          )}
          {...props}
        />
        {rightSlot && (
          <span className="absolute right-2 inline-flex items-center">{rightSlot}</span>
        )}
      </div>
      {hint && !error && (
        <p id={hintId} className="text-xs text-ink-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} role="alert" className="text-xs font-medium text-danger">
          {error}
        </p>
      )}
    </div>
  )
})
