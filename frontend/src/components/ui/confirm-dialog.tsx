import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Button } from './button'
import { Input } from './input'

export interface ConfirmDialogProps {
  open: boolean
  title: string
  description: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  variant?: 'primary' | 'danger'
  requiredConfirmText?: string
  isPending?: boolean
  onConfirm: () => void
  onCancel: () => void
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  variant = 'danger',
  requiredConfirmText,
  isPending = false,
  onConfirm,
  onCancel,
}: ConfirmDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const [typedText, setTypedText] = useState('')
  const titleId = useId()
  const descId = useId()

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return

    if (open) {
      if (!dialog.open) {
        dialog.showModal()
      }
    } else if (dialog.open) {
      dialog.close()
    }
  }, [open])

  const handleClose = () => {
    setTypedText('')
    onCancel()
  }

  const canConfirm = !requiredConfirmText || typedText.trim() === requiredConfirmText

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      aria-describedby={descId}
      onCancel={(e) => {
        e.preventDefault()
        if (!isPending) handleClose()
      }}
      onClick={(e) => {
        if (e.target === dialogRef.current && !isPending) {
          handleClose()
        }
      }}
      className="m-auto w-full max-w-md rounded-xl border border-border bg-surface p-0 text-ink shadow-lg backdrop:bg-zinc-950/40 overscroll-contain"
    >
      <div className="space-y-4 p-6">
        <div className="space-y-1.5">
          <h2 id={titleId} className="text-base font-semibold text-ink text-balance">
            {title}
          </h2>
          <div id={descId} className="text-sm text-ink-secondary leading-relaxed text-pretty">
            {description}
          </div>
        </div>

        {requiredConfirmText && (
          <Input
            label={`Type ${requiredConfirmText} to confirm`}
            value={typedText}
            onChange={(e) => setTypedText(e.target.value)}
            placeholder={requiredConfirmText}
            autoComplete="off"
            spellCheck={false}
          />
        )}

        <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
          <Button variant="secondary" onClick={handleClose} disabled={isPending}>
            {cancelLabel}
          </Button>
          <Button
            variant={variant}
            isLoading={isPending}
            disabled={!canConfirm}
            onClick={onConfirm}
          >
            {confirmLabel}
          </Button>
        </div>
      </div>
    </dialog>
  )
}
