"use client";

// V50: the "More" tab of the bottom bar on phones. Everything that isn't
// home, savings, tax or investing lives here.
import Link from "next/link";
import { signOut, useSession } from "next-auth/react";

import { AppNav } from "@/components/AppNav";

const LINKS: { href: string; title: string; sub: string }[] = [
  { href: "/finance?tab=data", title: "הוספת נתונים ובני הבית", sub: "ייבוא מהמסלקה ומהר הביטוח, חשבון ידני, הזמנת בן או בת זוג" },
  { href: "/settings", title: "הגדרות", sub: "שפה, מה לשלוח ומתי, טלגרם ואימייל" },
  { href: "/history", title: "היסטוריית דוחות", sub: "כל הדוחות שנשלחו" },
  { href: "/memory", title: "מה אני יודע עליכם", sub: "העדפות שנלמדו מהשיחות" },
];

export default function MorePage() {
  const { data: session } = useSession();
  return (
    <main dir="rtl" className="min-h-screen bg-backdrop text-ink">
      <div className="mx-auto max-w-3xl space-y-4 px-4 pt-6 sm:px-6 sm:pt-8">
        <AppNav />
        <h1 className="font-serif text-2xl font-semibold">עוד</h1>
        <ul className="overflow-hidden rounded-3xl bg-card shadow-card ring-1 ring-line/60">
          {LINKS.map((l, i) => (
            <li key={l.href} className={i > 0 ? "border-t border-line" : ""}>
              <Link href={l.href} className="flex items-center gap-3 px-5 py-4 hover:bg-inset">
                <div className="min-w-0 flex-1">
                  <div className="text-[15px] font-semibold">{l.title}</div>
                  <div className="mt-0.5 text-sm text-muted">{l.sub}</div>
                </div>
                <span className="text-faint" aria-hidden>
                  ‹
                </span>
              </Link>
            </li>
          ))}
        </ul>
        <div className="flex items-center justify-between rounded-3xl bg-card px-5 py-4 shadow-card ring-1 ring-line/60">
          <span className="truncate text-sm text-muted">{session?.user?.email ?? ""}</span>
          <button
            type="button"
            onClick={() => signOut({ callbackUrl: "/login" })}
            className="min-h-10 rounded-2xl border border-line px-4 text-sm font-medium text-terracotta hover:border-terracotta"
          >
            יציאה
          </button>
        </div>
      </div>
    </main>
  );
}
