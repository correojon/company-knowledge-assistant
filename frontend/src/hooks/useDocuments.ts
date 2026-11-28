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
    try {
      const items = await listDocuments(signal)
      if (signal.aborted) return
      listedActive.current = isActive(items)
      setDocuments(items)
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

  return { documents, refresh }
}
