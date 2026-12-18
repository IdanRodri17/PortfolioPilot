"use client";

/**
 * ReportProgress — one quiet line while a report runs (V41).
 *
 * Replaces the per-agent pipeline view: the user wants to know that it's
 * working and roughly where, not watch the graph fan out. Renders nothing
 * when no report is running.
 */

import type { StatusEventData } from "@/lib/types";
import type { StreamPhase } from "@/lib/useReportStream";

const STEP_LABEL: Record<string, string> = {
  memory_loader: "קורא מה שסיפרתם לי בעבר",
  data_ingestion: "מביא מחירים",
  sentiment_agent: "קורא חדשות",
  risk_agent: "בודק את הפיזור",
  macro_context_agent: "בודק את הפיזור",
  synthesizer: "כותב את הדוח",
  guardrail: "בודק את המספרים",
  memory_extractor: "מסיים",
  memory_saver: "שומר",
};

export function ReportProgress({
  statuses,
  phase,
}: {
  statuses: StatusEventData[];
  phase: StreamPhase;
}) {
  if (phase !== "streaming" && phase !== "saving") return null;
  const last = [...statuses].reverse().find((s) => s.phase === "start");
  const label = (last && STEP_LABEL[last.node]) || "מתחיל";
  return (
    <p className="flex items-center gap-3 rounded-3xl bg-card shadow-card ring-1 ring-line/60 px-4 py-3 text-sm text-muted">
      <span className="relative flex h-2.5 w-2.5">
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-ochre opacity-75" />
        <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-ochre" />
      </span>
      {phase === "saving" ? "שומר" : label}…
    </p>
  );
}
