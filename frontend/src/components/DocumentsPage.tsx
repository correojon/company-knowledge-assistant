import { DocumentTable } from "@/components/DocumentTable"
import { UploadDropzone } from "@/components/UploadDropzone"
import { UploadQueue } from "@/components/UploadQueue"
import { useDocuments } from "@/hooks/useDocuments"
import { useUploadQueue } from "@/hooks/useUploadQueue"

/** The Documents section: upload files and watch the library process them. */
export function DocumentsPage() {
  const { items, addFiles, retry, dismiss } = useUploadQueue({
    // An accepted upload is a new pending row: fetch it now, then poll fast (R12).
    onAccepted: () => refresh(),
  })
  const uploading = items.some((item) => item.state === "waiting" || item.state === "uploading")
  const { documents, refresh } = useDocuments({ active: uploading })

  return (
    <section className="flex flex-col gap-6">
      <h1 className="text-2xl font-semibold tracking-tight">Documents</h1>
      <UploadDropzone onFiles={addFiles} />
      <UploadQueue items={items} onRetry={retry} onDismiss={dismiss} />
      <DocumentTable documents={documents} />
    </section>
  )
}
