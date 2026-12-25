"use client";

/**
 * V55: the home screen's navigation. The same five places as AppNav, as a rail
 * beside the page on wide screens and a floating bar on phones.
 */

import Link from "next/link";
import { signOut, useSession } from "next-auth/react";
import { NAV_ITEMS } from "@/components/AppNav";
import { Icon, Logo } from "./icons";
import type { IconName } from "./icons";
import s from "./home.module.css";

export function HomeNav() {
  const email = useSession().data?.user?.email;
  return (
    <nav className={s.rail} aria-label="ניווט ראשי">
      <Logo />
      {NAV_ITEMS.map((it) => (
        <Link key={it.key} href={it.href} className={s.place} aria-current={it.key === "home" ? "page" : undefined}>
          <Icon name={it.key as IconName} />
          {it.label}
        </Link>
      ))}
      {/* Phones have it on the "עוד" page. */}
      <button
        type="button"
        className={s.leave}
        title={email ?? undefined}
        onClick={() => signOut({ callbackUrl: "/login" })}
      >
        <Icon name="out" />
        יציאה
      </button>
    </nav>
  );
}
