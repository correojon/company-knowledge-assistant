import { useCallback, useEffect, useRef, useState } from "react"

import { listDocuments, type Document } from "@/api/documents"

/** Cadence while a document is pending or processing, or an upload is in flight (R12). */
export const ACTIVE_POLL_MS = 2000

/** Cadence otherwise, so changes made in another tab still appear (R12). */
export const IDLE_POLL_MS = 15000

export type DocumentsOptions = {
  /** Poll fast even if no listed document is active, e.g. while uploads are in flight. */
  active?: boolean
}

export type Documents = {
  /** The library, newest first; null until the first answer. */
  documents: Document[] | null
  /** Poll now (or right after the poll in flight), e.g. once an upload was accepted. */
  refresh: () => void
  /** Show this version of a listed document now, e.g. `pending` once a re-process is accepted. */
  update: (document: Document) => void
  /** Drop a document from the list now, e.g. once it was deleted. */
  remove: (id: number) => void
}

function isActive(documents: Document[]): boolean {
  return documents.some((d) => d.status === "pending" || d.status === "processing")
}

/**
 * Poll the document list until unmount, one request at a time: every 2 s while anything is
 * active, every 15 s otherwise. A failed request keeps the last list and tries again later.
 */
export function useDocuments({ active = false }: DocumentsOptions = {}): Documents {
  const [documents, setDocuments] = useState<Document[] | null>(null)

  const activeRef = useRef(active)
  const listedActive = useRef(false)
  const inFlight = useRef(false)
  const again = useRef(false)
  // Bumped by every local edit; a poll sent before an edit answers with older data.
  const edits = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const controller = useRef<AbortController | null>(null)
  // The scheduled poll calls itself through this ref.
  const pollRef = useRef<() => void>(() => {})

  useEffect(() => {
    activeRef.current = active
    // Going active while waiting out the idle cadence: switch to the fast one now.
    if (active && !inFlight.current && timer.current !== undefined) {
      clearTimeout(timer.current)
      timer.current = setTimeout(() => void pollRef.current(), ACTIVE_POLL_MS)
    }
  }, [active])

  const poll = useCallback(async () => {
    const signal = controller.current?.signal
    if (!signal || signal.aborted) return
    clearTimeout(timer.current)
    inFlight.current = true
    const sentAfter = edits.current
    try {
      const items = await listDocuments(signal)
      if (signal.aborted) return
      if (edits.current === sentAfter) {
        listedActive.current = isActive(items)
        setDocuments(items)
      } else {
        // Stale: it would undo the edit. Ask again instead.
        again.current = true
      }
    } catch {
      if (signal.aborted) return
    } finally {
      // A poll from an unmounted run must not clear the flag of the current one.
      if (controller.current?.signal === signal) inFlight.current = false
    }
    if (again.current) {
      again.current = false
      void pollRef.current()
      return
    }
    const fast = activeRef.current || listedActive.current
    timer.current = setTimeout(() => void pollRef.current(), fast ? ACTIVE_POLL_MS : IDLE_POLL_MS)
  }, [])

  useEffect(() => {
    pollRef.current = poll
  }, [poll])

  useEffect(() => {
    controller.current = new AbortController()
    void poll()
    return () => {
      controller.current?.abort()
      clearTimeout(timer.current)
    }
  }, [poll])

  const refresh = useCallback(() => {
    if (inFlight.current) {
      again.current = true
    } else {
      void pollRef.current()
    }
  }, [])

  const update = useCallback(
    (document: Document) => {
      edits.current += 1
      setDocuments((current) =>
        current === null ? current : current.map((d) => (d.id === document.id ? document : d)),
      )
      if (isActive([document])) listedActive.current = true
      refresh()
    },
    [refresh],
  )

  const remove = useCallback(
    (id: number) => {
      edits.current += 1
      setDocuments((current) => (current === null ? current : current.filter((d) => d.id !== id)))
      refresh()
    },
    [refresh],
  )

  return { documents, refresh, update, remove }
}
