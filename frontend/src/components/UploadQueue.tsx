import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import type { UploadItem } from "@/hooks/useUploadQueue"

type ItemActions = { onRetry: (key: number) => void; onDismiss: (key: number) => void }

function DismissButton({ item, onDismiss }: { item: UploadItem; onDismiss: (key: number) => void }) {
  return (
    <Button
      size="sm"
      variant="ghost"
      aria-label={`Dismiss ${item.name}`}
      onClick={() => onDismiss(item.key)}
    >
      Dismiss
    </Button>
  )
}

// Names and messages are rendered as React text children, so they are never parsed as HTML.
function ItemStatus({ item, onRetry, onDismiss }: { item: UploadItem } & ItemActions) {
  switch (item.state) {
    case "waiting":
      return <span className="text-muted-foreground">waiting</span>
    case "uploading": {
      const percent = Math.round(item.progress * 100)
      return (
        <div className="flex w-48 items-center gap-2">
          <Progress value={percent} aria-label={`Uploading ${item.name}`} className="flex-1" />
          <span className="text-muted-foreground tabular-nums">uploading {percent}%</span>
        </div>
      )
    }
    case "accepted":
      return <span className="text-muted-foreground">{item.document.status}</span>
    case "rejected":
      return (
        <span className="flex items-center gap-2">
          <span className="text-destructive">{item.error.message}</span>
          <DismissButton item={item} onDismiss={onDismiss} />
        </span>
      )
    case "failed":
      return (
        <span className="flex items-center gap-2 text-destructive">
          Upload failed —
          <Button size="sm" variant="outline" onClick={() => onRetry(item.key)}>
            Retry
          </Button>
          <DismissButton item={item} onDismiss={onDismiss} />
        </span>
      )
  }
}

/**
 * One row per file being uploaded, with its progress, or its rejection message or retry,
 * which stay until dismissed (US2-6).
 */
export function UploadQueue({ items, onRetry, onDismiss }: { items: UploadItem[] } & ItemActions) {
  return (
    <ul aria-label="Uploads" className="flex flex-col divide-y text-sm">
      {items.map((item) => (
        <li key={item.key} className="flex items-center justify-between gap-4 py-2">
          <span className="truncate font-medium">{item.name}</span>
          <ItemStatus item={item} onRetry={onRetry} onDismiss={onDismiss} />
        </li>
      ))}
    </ul>
  )
}
