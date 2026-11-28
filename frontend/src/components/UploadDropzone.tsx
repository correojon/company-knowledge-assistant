import { Upload } from "lucide-react"
import { useRef, useState, type DragEvent, type KeyboardEvent } from "react"

import { cn } from "@/lib/utils"

/**
 * Drag-and-drop area with a hidden multiple file picker behind it (FR-001). The area is a
 * button, so Enter or Space opens the picker. Every file is passed on: the server decides
 * what it accepts, so rejections carry its message (US2).
 */
export function UploadDropzone({ onFiles }: { onFiles: (files: File[]) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)

  function openPicker() {
    input.current?.click()
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault()
      openPicker()
    }
  }

  function onDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setDragging(true)
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setDragging(false)
    const dropped = Array.from(event.dataTransfer?.files ?? [])
    if (dropped.length > 0) onFiles(dropped)
  }

  return (
    <div
      role="button"
      tabIndex={0}
      aria-label="Upload documents: drop files here or press Enter to choose files"
      onClick={openPicker}
      onKeyDown={onKeyDown}
      onDragOver={onDragOver}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      className={cn(
        "flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed p-8 text-center text-sm text-muted-foreground outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50",
        dragging && "border-primary bg-muted/50",
      )}
    >
      <Upload aria-hidden="true" className="size-6" />
      <p>
        Drop files here, or <span className="font-medium text-foreground">choose files</span>
      </p>
      <p className="text-xs">PDF, Word (.docx), Markdown or plain text</p>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        aria-label="Choose files"
        onClick={(event) => event.stopPropagation()}
        onChange={(event) => {
          const chosen = Array.from(event.target.files ?? [])
          // Clear it so choosing the same file again still fires a change.
          event.target.value = ""
          if (chosen.length > 0) onFiles(chosen)
        }}
      />
    </div>
  )
}
