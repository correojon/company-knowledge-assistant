import { useState } from "react"

import { DocumentDetail } from "@/components/DocumentDetail"
import { DocumentTable } from "@/components/DocumentTable"
import { UploadDropzone } from "@/components/UploadDropzone"
import { UploadQueue } from "@/components/UploadQueue"
import { useDocuments } from "@/hooks/useDocuments"
import { useUploadQueue } from "@/hooks/useUploadQueue"

/** The Documents section: upload files, watch the library process them, open one. */
export function DocumentsPage() {
  const { items, addFiles, retry, dismiss } = useUploadQueue({
    // An accepted upload is a new pending row: fetch it now, then poll fast (R12).
    onAccepted: () => refresh(),
  })
  const uploading = items.some((item) => item.state === "waiting" || item.state === "uploading")
  const { documents, refresh, update, remove } = useDocuments({ active: uploading })
  const [selectedId, setSelectedId] = useState<number | null>(null)

  // The open document as the latest poll has it; gone from the list means the detail closes.
  const selected = documents?.find((document) => document.id === selectedId) ?? null

  return (
    <section className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold tracking-tight">Documents</h1>
      <UploadDropzone onFiles={addFiles} />
      <UploadQueue items={items} onRetry={retry} onDismiss={dismiss} />
      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,28rem)]">
        <DocumentTable
          documents={documents}
          selectedId={selected?.id ?? null}
          onOpen={(document) => setSelectedId(document.id)}
        />
        {selected && (
          <DocumentDetail
            key={selected.id}
            document={selected}
            onClose={() => setSelectedId(null)}
            onReprocessed={update}
            onDeleted={(id) => {
              remove(id)
              setSelectedId(null)
            }}
          />
        )}
      </div>
    </section>
  )
}
