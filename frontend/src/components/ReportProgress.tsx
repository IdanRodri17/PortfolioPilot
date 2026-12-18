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
  memory_loader: "Reading what you told me before",
  data_ingestion: "Fetching prices",
  sentiment_agent: "Reading the news",
  risk_agent: "Checking the mix",
  macro_context_agent: "Checking the mix",
  synthesizer: "Writing the report",
  guardrail: "Checking the numbers",
  memory_extractor: "Wrapping up",
  memory_saver: "Saving",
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
  const label = (last && STEP_LABEL[last.node]) || "Starting";
  return (
    <p className="flex items-center gap-3 rounded-[4px] border border-line bg-card px-4 py-3 text-sm text-muted">
      <span className="relative flex h-2.5 w-2.5">
        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-ochre opacity-75" />
        <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-ochre" />
      </span>
      {phase === "saving" ? "Saving" : label}…
    </p>
  );
}
