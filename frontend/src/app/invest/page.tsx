"use client";

/**
 * Investments page (was the dashboard until V41).
 *
 * Holdings on the left, the latest report on the right. While a report runs a
 * single progress line shows; once it's done, the proposed memories wait in a
 * small panel under the report instead of a blocking modal.
 *
 * user_id comes from the signed-in session (useUserId).
 */

import Link from "next/link";
import { useReportStream } from "@/lib/useReportStream";
import { ReportProgress } from "@/components/ReportProgress";
import { FinalReportView } from "@/components/FinalReportView";
import { PortfolioOverview } from "@/components/PortfolioOverview";
import { MemoryReviewPanel } from "@/components/MemoryReviewPanel";
import { AppNav } from "@/components/AppNav";

import { useUserId } from "@/lib/useUserId";

export default function InvestPage() {
  const { userId } = useUserId();
  const {
    phase,
    statuses,
    report,
    reportId,
    diff,
    adviceReview,
    streamedNarrative,
    narrativeStreaming,
    error,
    review,
    resume,
    start,
  } = useReportStream();

  const busy = phase === "streaming" || phase === "saving";

  return (
    <main className="min-h-screen bg-backdrop text-ink">
      <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6 sm:py-10">
        <AppNav />
        <header className="no-print mb-8 flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <h1 className="font-serif text-2xl font-medium tracking-[-0.01em]">השקעות</h1>
            <p className="mt-1 text-sm text-muted">
              התיק שלכם והדוח האחרון עליו.{" "}
              <Link href="/portfolio" className="text-forest hover:text-forest-deep">
                עריכת התיק
              </Link>
            </p>
          </div>
          <button
            onClick={() => userId && start(userId)}
            disabled={busy}
            className="min-h-[40px] shrink-0 rounded-lg bg-forest px-5 py-2 font-semibold text-on-accent transition-colors hover:bg-forest-deep disabled:opacity-50"
          >
            {busy ? "מנתח…" : "דוח חדש"}
          </button>
        </header>

        <div className="space-y-6">
          <div className="grid items-start gap-6 lg:grid-cols-[18rem_1fr]">
            <aside className="no-print">
              {userId ? (
                <PortfolioOverview userId={userId} />
              ) : (
                <p className="rounded-3xl bg-card shadow-card ring-1 ring-line/60 p-5 text-sm text-faint">
                  טוען…
                </p>
              )}
            </aside>

            <div className="no-print flex min-w-0 flex-col gap-4">
              <ReportProgress statuses={statuses} phase={phase} />

              {error && (
                <p className="rounded-2xl border border-neg-line bg-wash-neg px-4 py-3 text-sm text-terracotta">
                  {error.message}
                </p>
              )}

              {!report && phase !== "streaming" && (
                <p className="rounded-2xl border border-dashed border-line px-4 py-10 text-center text-sm text-faint">
                  לחצו על “דוח חדש” כדי לראות כאן ניתוח של התיק.
                </p>
              )}
            </div>
          </div>

          {report && (
            <FinalReportView
              report={report}
              diff={diff}
              adviceReview={adviceReview}
              reportId={reportId}
              streamingNarrative={streamedNarrative}
              narrativeStreaming={narrativeStreaming}
            />
          )}

          {(phase === "awaiting_review" || phase === "saving") && review && (
            <MemoryReviewPanel
              proposedMemories={review.proposedMemories}
              saving={phase === "saving"}
              onApprove={(indices) => resume(review.threadId, indices)}
            />
          )}
        </div>
      </div>
    </main>
  );
}
