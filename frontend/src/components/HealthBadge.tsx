import { cn } from "cn"

import type { HealthReport } from "@/api/client"
import { useHealth, type BackendHealth } from "@/hooks/useHealth"

const LABELS: Record<BackendHealth["status"], string> = {
  checking: "Backend: checking…",
  healthy: "Backend: healthy",
  unreachable: "Backend: unreachable",
}

const DOT_COLORS: Record<BackendHealth["status"], string> = {
  checking: "bg-muted-foreground",
  healthy: "bg-emerald-500",
  unreachable: "bg-destructive",
}

function llmLabel({ provider, model, status, reason }: HealthReport["llm"]) {
  const detail = status === "unavailable" && reason ? ` (${reason})` : ""
  return `LLM: ${provider} · ${model} — ${status}${detail}`
}

/**
 * Live backend status, refreshed by polling ``GET /api/health``.
 *
 * The language model status is secondary: it shows only while the backend is
 * healthy, and an unavailable model never changes the backend status.
 */
export function HealthBadge() {
  const health = useHealth()
  const llm = health.status === "healthy" ? health.report.llm : null

  return (
    <div role="status" aria-live="polite" className="flex flex-col gap-1 text-sm">
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className={cn("size-2 rounded-full", DOT_COLORS[health.status])}
        />
        <span>{LABELS[health.status]}</span>
      </div>
      {llm && (
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span
            aria-hidden="true"
            className={cn(
              "size-2 rounded-full",
              llm.status === "available" ? "bg-emerald-500" : "bg-amber-500",
            )}
          />
          <span>{llmLabel(llm)}</span>
        </div>
      )}
    </div>
  )
}
