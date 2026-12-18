/**
 * V42: proactive nudges + money calendar — types and fetch wrappers for
 * /api/finance/nudges. Its own module so this feature doesn't grow
 * financeApi.ts, which other in-flight branches also edit.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export interface Nudge {
  key: string;
  member_id: number | null;
  kind: string;
  title_he: string;
  body_he: string;
  due_date: string | null;
  days_left: number | null;
  priority: 1 | 2 | 3;
  source_url: string | null;
  hidden?: { reason: "snoozed"; until: string } | { reason: "dismissed"; since: string };
}

export interface CalendarEvent {
  code: string;
  date: string;
  title_he: string;
  body_he: string;
  source_url: string;
  remind: boolean;
  kind: string;
}

export interface NudgesView {
  open: Nudge[];
  hidden: Nudge[];
  calendar: CalendarEvent[];
  weekly_cap: number;
  checked_on: string;
  today: string;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/nudges${path}`, {
    ...init,
    headers: {
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(await authHeaders()),
      ...(init.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keep the status text */
    }
    throw new Error(detail);
  }
  return res.json();
}

export const getNudges = () => call<NudgesView>("");

export const snoozeNudge = (key: string, days: number) =>
  call<{ key: string; snoozed_until: string }>("/snooze", {
    method: "POST",
    body: JSON.stringify({ key, days }),
  });

export const dismissNudge = (key: string) =>
  call<{ key: string }>("/dismiss", { method: "POST", body: JSON.stringify({ key }) });

export const restoreNudge = (key: string) =>
  call<{ key: string }>("/restore", { method: "POST", body: JSON.stringify({ key }) });

export const setWeeklyCap = (weekly_cap: number) =>
  call<{ weekly_cap: number }>("/settings", { method: "PUT", body: JSON.stringify({ weekly_cap }) });
