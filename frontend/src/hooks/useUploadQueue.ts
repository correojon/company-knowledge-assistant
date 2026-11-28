import { useCallback, useEffect, useRef, useState } from "react"

import { uploadDocument, type ApiError, type Document } from "@/api/documents"

/** How many uploads run at once (plan.md useUploadQueue). */
export const MAX_CONCURRENT_UPLOADS = 3

/** How long an accepted item stays in the queue before the table takes over. */
export const ACCEPTED_LINGER_MS = 1500

export type UploadItem =
  | { key: number; name: string; state: "waiting" }
  | { key: number; name: string; state: "uploading"; progress: number }
  | { key: number; name: string; state: "accepted"; document: Document }
  | { key: number; name: string; state: "rejected"; error: ApiError }
  | { key: number; name: string; state: "failed" }

export type UploadQueueOptions = {
  /** Called once per file the server accepted, e.g. to make the library poll fast. */
  onAccepted?: (document: Document) => void
}

export type UploadQueue = {
  items: UploadItem[]
  addFiles: (files: Iterable<File>) => void
  retry: (key: number) => void
  /** Removes a rejected or failed item; the others stay until the table takes over. */
  dismiss: (key: number) => void
}

/**
 * Per-file upload state: each file goes up in its own request (R13), at most three at a
 * time, in the order they were added. A network failure leaves the item to be retried.
 */
export function useUploadQueue({ onAccepted }: UploadQueueOptions = {}): UploadQueue {
  const [items, setItems] = useState<UploadItem[]>([])

  const nextKey = useRef(0)
  const files = useRef(new Map<number, File>())
  const waiting = useRef<number[]>([])
  const failed = useRef(new Set<number>())
  const active = useRef(0)
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>())
  const mounted = useRef(true)
  const onAcceptedRef = useRef(onAccepted)
  // A finished upload starts the next one through this ref, as pump cannot name itself.
  const pumpRef = useRef<() => void>(() => {})

  useEffect(() => {
    onAcceptedRef.current = onAccepted
  }, [onAccepted])

  useEffect(() => {
    mounted.current = true
    const pendingTimers = timers.current
    return () => {
      mounted.current = false
      pendingTimers.forEach(clearTimeout)
      pendingTimers.clear()
    }
  }, [])

  const update = useCallback((key: number, next: UploadItem | null) => {
    if (!mounted.current) return
    setItems((current) =>
      next === null
        ? current.filter((item) => item.key !== key)
        : current.map((item) => (item.key === key ? next : item)),
    )
  }, [])

  const pump = useCallback(() => {
    while (active.current < MAX_CONCURRENT_UPLOADS && waiting.current.length > 0) {
      const key = waiting.current.shift()!
      const file = files.current.get(key)!
      const name = file.name
      active.current += 1
      update(key, { key, name, state: "uploading", progress: 0 })

      uploadDocument(file, (fraction) =>
        update(key, { key, name, state: "uploading", progress: fraction }),
      )
        .then((result) => {
          if (result.ok) {
            files.current.delete(key)
            update(key, { key, name, state: "accepted", document: result.document })
            if (mounted.current) onAcceptedRef.current?.(result.document)
            const timer = setTimeout(() => {
              timers.current.delete(timer)
              update(key, null)
            }, ACCEPTED_LINGER_MS)
            timers.current.add(timer)
          } else {
            files.current.delete(key)
            update(key, { key, name, state: "rejected", error: result.error })
          }
        })
        .catch(() => {
          failed.current.add(key)
          update(key, { key, name, state: "failed" })
        })
        .finally(() => {
          active.current -= 1
          if (mounted.current) pumpRef.current()
        })
    }
  }, [update])

  useEffect(() => {
    pumpRef.current = pump
  }, [pump])

  const addFiles = useCallback(
    (added: Iterable<File>) => {
      const fresh: UploadItem[] = []
      for (const file of added) {
        const key = nextKey.current++
        files.current.set(key, file)
        waiting.current.push(key)
        fresh.push({ key, name: file.name, state: "waiting" })
      }
      if (fresh.length === 0) return
      setItems((current) => [...current, ...fresh])
      pump()
    },
    [pump],
  )

  const retry = useCallback(
    (key: number) => {
      const file = files.current.get(key)
      if (!file || !failed.current.delete(key)) return
      waiting.current.push(key)
      update(key, { key, name: file.name, state: "waiting" })
      pump()
    },
    [pump, update],
  )

  const dismiss = useCallback(
    (key: number) => {
      // Only finished items can go: a waiting or uploading file still has work in flight.
      if (failed.current.delete(key)) files.current.delete(key)
      setItems((current) =>
        current.filter(
          (item) => item.key !== key || (item.state !== "rejected" && item.state !== "failed"),
        ),
      )
    },
    [],
  )

  return { items, addFiles, retry, dismiss }
}
