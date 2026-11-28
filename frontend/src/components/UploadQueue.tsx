import { Button } from "@/components/ui/button"
import { Progress } from "@/components/ui/progress"
import type { UploadItem } from "@/hooks/useUploadQueue"

function ItemStatus({ item, onRetry }: { item: UploadItem; onRetry: (key: number) => void }) {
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
      return <span className="text-destructive">{item.error.message}</span>
    case "failed":
      return (
        <span className="flex items-center gap-2 text-destructive">
          upload failed —
          <Button size="sm" variant="outline" onClick={() => onRetry(item.key)}>
            Retry
          </Button>
        </span>
      )
  }
}

/** One row per file being uploaded, with its progress, rejection message or retry. */
export function UploadQueue({
  items,
  onRetry,
}: {
  items: UploadItem[]
  onRetry: (key: number) => void
}) {
  return (
    <ul aria-label="Uploads" className="flex flex-col divide-y text-sm">
      {items.map((item) => (
        <li key={item.key} className="flex items-center justify-between gap-4 py-2">
          <span className="truncate font-medium">{item.name}</span>
          <ItemStatus item={item} onRetry={onRetry} />
        </li>
      ))}
    </ul>
  )
}
