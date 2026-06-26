"use client";

/**
 * /portfolio/import — bulk import (V26).
 *
 * Thin page chrome around <HoldingsImporter> (V27): the import logic now lives
 * in the shared component, reused here (save → /portfolio) and in onboarding
 * (save → advance the wizard). No behavior change for existing users.
 */

import Link from "next/link";
import { HoldingsImporter } from "@/components/HoldingsImporter";
import { useUserId } from "@/lib/useUserId";

export default function PortfolioImportPage() {
  const { userId } = useUserId();

  return (
    <main className="min-h-screen bg-backdrop text-ink">
      <div className="mx-auto max-w-2xl px-4 py-10 sm:px-6">
        <Link
          href="/portfolio"
          className="text-sm text-label transition-colors hover:text-ink"
        >
          ← Edit portfolio
        </Link>

        <h1 className="mt-3 font-serif text-3xl font-medium tracking-[-0.02em] sm:text-4xl">
          Import holdings
        </h1>
        <p className="mb-8 mt-1 text-sm text-muted">
          Paste a CSV from your broker, or just describe your holdings in plain
          words. Review everything before it&apos;s saved.
        </p>

        <HoldingsImporter userId={userId} />
      </div>
    </main>
  );
}
