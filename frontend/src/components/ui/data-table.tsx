import { useState, type ReactNode } from 'react'
import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react'
import { cn } from '../../lib/cn'

export interface DataTableColumn<T> {
  key: string
  header: string
  align?: 'left' | 'right'
  className?: string
  sortValue?: (row: T) => string | number
  render: (row: T) => ReactNode
}

export interface DataTableProps<T> {
  rows: T[]
  columns: DataTableColumn<T>[]
  getRowKey: (row: T) => string
  emptyState?: ReactNode
  caption?: string
  initialSortKey?: string
  initialSortDirection?: 'asc' | 'desc'
  className?: string
}

export function DataTable<T>({
  rows,
  columns,
  getRowKey,
  emptyState,
  caption,
  initialSortKey,
  initialSortDirection = 'desc',
  className,
}: DataTableProps<T>) {
  const [sortKey, setSortKey] = useState<string | null>(initialSortKey ?? null)
  const [sortDirection, setSortDirection] = useState<'asc' | 'desc'>(initialSortDirection)

  if (rows.length === 0 && emptyState) {
    return <>{emptyState}</>
  }

  const activeSortColumn = columns.find((c) => c.key === sortKey && c.sortValue)
  const sortedRows = activeSortColumn?.sortValue
    ? [...rows].sort((a, b) => {
        const av = activeSortColumn.sortValue!(a)
        const bv = activeSortColumn.sortValue!(b)
        const cmp =
          typeof av === 'number' && typeof bv === 'number'
            ? av - bv
            : String(av).localeCompare(String(bv))
        return sortDirection === 'asc' ? cmp : -cmp
      })
    : rows

  const toggleSort = (key: string) => {
    if (sortKey === key) {
      setSortDirection((prev) => (prev === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortKey(key)
      setSortDirection('asc')
    }
  }

  return (
    <div className={cn('overflow-hidden rounded-xl border border-border bg-surface', className)}>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-sm">
          {caption && <caption className="sr-only">{caption}</caption>}
          <thead className="border-b border-border bg-subtle text-xs font-medium text-ink-secondary">
            <tr>
              {columns.map((col) => {
                const isSorted = sortKey === col.key
                const ariaSort = col.sortValue
                  ? isSorted
                    ? sortDirection === 'asc'
                      ? 'ascending'
                      : 'descending'
                    : 'none'
                  : undefined

                return (
                  <th
                    key={col.key}
                    scope="col"
                    aria-sort={ariaSort}
                    className={cn(
                      'px-4 py-3 font-medium whitespace-nowrap',
                      col.align === 'right' && 'text-right',
                      col.className
                    )}
                  >
                    {col.sortValue ? (
                      <button
                        type="button"
                        onClick={() => toggleSort(col.key)}
                        className={cn(
                          'inline-flex items-center gap-1.5 rounded font-medium text-ink-secondary hover:text-ink transition-colors',
                          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-1 cursor-pointer',
                          col.align === 'right' && 'flex-row-reverse'
                        )}
                      >
                        <span>{col.header}</span>
                        {isSorted ? (
                          sortDirection === 'asc' ? (
                            <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
                          ) : (
                            <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
                          )
                        ) : (
                          <ArrowUpDown className="h-3.5 w-3.5 opacity-60" aria-hidden="true" />
                        )}
                      </button>
                    ) : (
                      col.header
                    )}
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {sortedRows.map((row) => (
              <tr key={getRowKey(row)} className="transition-colors hover:bg-subtle">
                {columns.map((col) => (
                  <td
                    key={col.key}
                    className={cn(
                      'px-4 py-3.5 align-middle text-ink',
                      col.align === 'right' && 'text-right tabular-nums',
                      col.className
                    )}
                  >
                    {col.render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
