"use client";

/**
 * AppNav — one navigation for every signed-in page (V50, theme C).
 *
 * Phones get a fixed bottom tab bar (thumb reach, like a native app); wider
 * screens get a slim top bar with the same five places. The household tabs
 * live on /finance as ?tab=… so the big finance page keeps its one data load.
 */

import Link from "next/link";
import { Suspense } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { signOut, useSession } from "next-auth/react";

type Item = {
  key: string;
  href: string;
  label: string;
  icon: React.ReactNode;
};

const I = (d: React.ReactNode) => (
  <svg
    width="22"
    height="22"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth="1.9"
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    {d}
  </svg>
);

export const NAV_ITEMS: Item[] = [
  {
    key: "home",
    href: "/finance",
    label: "בית",
    icon: I(<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1Z" />),
  },
  {
    key: "savings",
    href: "/finance?tab=savings",
    label: "חסכונות",
    icon: I(
      <>
        <rect x="3" y="6" width="18" height="14" rx="2" />
        <path d="M3 10h18M7 6V4h10v2" />
      </>,
    ),
  },
  {
    key: "tax",
    href: "/finance?tab=tax",
    label: "מס",
    icon: I(
      <>
        <path d="M4 2v20l3-2 3 2 3-2 3 2 3-2 1 1V2l-1 1-3-2-3 2-3-2-3 2-3-2Z" />
        <path d="M8 8h8M8 12h8" />
      </>,
    ),
  },
  {
    key: "invest",
    href: "/invest",
    label: "השקעות",
    icon: I(
      <>
        <path d="M3 3v18h18" />
        <path d="m7 15 4-4 3 3 5-6" />
      </>,
    ),
  },
  {
    key: "more",
    href: "/more",
    label: "עוד",
    icon: I(
      <>
        <circle cx="5" cy="12" r="1" />
        <circle cx="12" cy="12" r="1" />
        <circle cx="19" cy="12" r="1" />
      </>,
    ),
  },
];

function activeKey(pathname: string, tab: string | null): string {
  if (pathname === "/finance" || pathname.startsWith("/finance/")) {
    if (tab === "savings") return "savings";
    if (tab === "tax") return "tax";
    if (tab === "data") return "more";
    return "home";
  }
  if (["/invest", "/portfolio", "/history", "/r/"].some((p) => pathname === p || pathname.startsWith(p + "/") || pathname.startsWith(p)))
    return "invest";
  return "more";
}

function Bars({ active }: { active: string | null }) {
  const { data: session } = useSession();
  return (
    <>
      {/* Wide screens: slim top bar */}
      <nav
        aria-label="ניווט ראשי"
        className="no-print mb-6 hidden items-center gap-1 rounded-2xl bg-card px-3 py-2 shadow-card ring-1 ring-line/60 md:flex"
      >
        <span className="me-3 font-serif text-lg font-semibold text-forest">PortfolioPilot</span>
        {NAV_ITEMS.map((it) => {
          const on = it.key === active;
          return (
            <Link
              key={it.key}
              href={it.href}
              aria-current={on ? "page" : undefined}
              className={`flex min-h-10 items-center gap-2 rounded-xl px-3 text-sm transition-colors ${
                on ? "bg-wash-pos font-semibold text-forest-deep" : "text-muted hover:bg-inset hover:text-ink"
              }`}
            >
              {it.icon}
              {it.label}
            </Link>
          );
        })}
        <span className="flex-1" />
        {session?.user?.email && <span className="text-sm text-faint">{session.user.email}</span>}
        <button
          onClick={() => signOut({ callbackUrl: "/login" })}
          className="min-h-10 rounded-xl px-3 text-sm text-muted transition-colors hover:bg-inset hover:text-terracotta"
        >
          יציאה
        </button>
      </nav>

      {/* Phones: bottom tab bar */}
      <nav
        aria-label="ניווט ראשי"
        className="pp-tabbar no-print fixed inset-x-0 bottom-0 z-40 grid grid-cols-5 border-t border-line bg-card/95 px-1.5 pt-2 backdrop-blur md:hidden"
        style={{ paddingBottom: "calc(0.5rem + env(safe-area-inset-bottom))" }}
      >
        {NAV_ITEMS.map((it) => {
          const on = it.key === active;
          return (
            <Link
              key={it.key}
              href={it.href}
              aria-current={on ? "page" : undefined}
              className={`flex min-h-11 flex-col items-center gap-0.5 text-[11px] ${
                on ? "font-semibold text-forest-deep" : "text-muted"
              }`}
            >
              <span
                className={`flex h-[30px] w-[52px] items-center justify-center rounded-[14px] transition-colors ${
                  on ? "bg-wash-pos text-forest" : ""
                }`}
              >
                {it.icon}
              </span>
              {it.label}
            </Link>
          );
        })}
      </nav>
    </>
  );
}

function AppNavInner() {
  const pathname = usePathname();
  const tab = useSearchParams().get("tab");
  return <Bars active={activeKey(pathname, tab)} />;
}

export function AppNav() {
  // useSearchParams needs a Suspense boundary on prerendered routes.
  return (
    <Suspense fallback={<Bars active={null} />}>
      <AppNavInner />
    </Suspense>
  );
}
