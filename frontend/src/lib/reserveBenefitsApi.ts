/**
 * V47: reserve-duty benefits outside the IDF grants — types and fetch
 * wrappers for /api/finance/reserve-benefits.
 */

import { authHeaders } from "@/lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL;

export type ArnonaStatus = "not_started" | "requested" | "approved" | "declined";

export interface ReserveBenefit {
  code: "arnona" | "loan" | "housing" | "spouse_days";
  title_he: string;
  eligible: boolean | null;
  body_he: string;
  how_he: string;
  note_he: string | null;
  source_url: string;
}

export interface ReserveBenefitExtra {
  owns_home: boolean | null;
  arnona_holder: boolean | null;
  arnona_status: ArnonaStatus;
}

export interface MemberReserveBenefits {
  member_id: number;
  display_name: string;
  has_reserve_days: boolean;
  extra: ReserveBenefitExtra;
  benefits: ReserveBenefit[];
}

export interface ReserveBenefitsView {
  members: MemberReserveBenefits[];
  checked_on: string;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}/api/finance/reserve-benefits${path}`, {
    ...init,
    headers: { ...(await authHeaders()), ...(init.headers ?? {}) },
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

export const getReserveBenefits = () => call<ReserveBenefitsView>("");
export const putReserveBenefits = (memberId: number, body: ReserveBenefitExtra) =>
  call<ReserveBenefitExtra>(`/${memberId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
