"use client";

/**
 * AppNav — one header for every signed-in page (V41).
 *
 * Household money is home; the investment report, history and settings hang
 * off it. Replaces the per-page "← Dashboard" links.
 */

import Link from "next/link";
import { usePathname } from "next/navigation";
import { signOut, useSession } from "next-auth/react";

const LINKS = [
  { href: "/finance", label: "Household" },
  { href: "/invest", label: "Investments" },
  { href: "/history", label: "History" },
  { href: "/settings", label: "Settings" },
] as const;

export function AppNav() {
  const pathname = usePathname();
  const { data: session } = useSession();
  return (
    <nav className="no-print mb-6 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-b border-line pb-3 text-sm">
      <span className="font-serif text-base font-medium text-ink">PortfolioPilot</span>
      {LINKS.map((l) => {
        const active = pathname === l.href || pathname.startsWith(l.href + "/");
        return (
          <Link
            key={l.href}
            href={l.href}
            className={active ? "font-medium text-forest" : "text-label transition-colors hover:text-ink"}
          >
            {l.label}
          </Link>
        );
      })}
      <span className="flex-1" />
      {session?.user?.email && <span className="text-faint">{session.user.email}</span>}
      <button
        onClick={() => signOut({ callbackUrl: "/login" })}
        className="text-label transition-colors hover:text-terracotta"
      >
        Sign out
      </button>
    </nav>
  );
}
