import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Copy } from 'lucide-react'
import { apiClient } from '../../lib/api'
import { Alert } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Dialog } from '../../components/ui/dialog'
import { Select } from '../../components/ui/select'
import { Skeleton } from '../../components/ui/skeleton'
import { Textarea } from '../../components/ui/textarea'

/** The day as text, either complete for the owner or without names for other people. */
export function ShareDialog({ onClose }: { onClose: () => void }) {
  const [mode, setMode] = useState<'private' | 'shared'>('private')
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const { data, error } = useQuery<{ markdown: string }>({
    queryKey: ['brief-export', mode],
    queryFn: () => apiClient(`/api/brief/export?private=${mode === 'private'}`),
    gcTime: 0,
  })

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(data?.markdown ?? '')
      setCopyState('copied')
    } catch {
      setCopyState('failed')
    }
  }

  return (
    <Dialog
      title="Copy today as text"
      description="Works in Notion, chat and anywhere else that reads Markdown."
      size="lg"
      onClose={onClose}
      footer={
        <Button disabled={!data} leftIcon={<Copy className="h-4 w-4" />} onClick={() => void copy()}>
          {copyState === 'copied' ? 'Copied' : 'Copy'}
        </Button>
      }
    >
      <div className="space-y-4">
        <Select
          label="Version"
          value={mode}
          onChange={(e) => {
            setMode(e.target.value as 'private' | 'shared')
            setCopyState('idle')
          }}
          options={[
            { value: 'private', label: 'For me: to-do list, schedule and names' },
            { value: 'shared', label: 'For others: numbers only, no companies or people' },
          ]}
        />
        {error && <Alert variant="danger">Could not prepare the text.</Alert>}
        {copyState === 'failed' && (
          <Alert variant="warning">The browser blocked copying. Select the text and copy it yourself.</Alert>
        )}
        {data ? (
          <Textarea aria-label="Text version" readOnly rows={16} value={data.markdown} className="font-mono text-xs" />
        ) : (
          !error && <Skeleton className="h-72 w-full" />
        )}
      </div>
    </Dialog>
  )
}
