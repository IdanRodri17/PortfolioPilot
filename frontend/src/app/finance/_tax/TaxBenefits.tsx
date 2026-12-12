"use client";

/**
 * V40: tax credit points engine, December tax checklist and reserve duty
 * centre, shown on /finance. Fetches /api/finance/tax on its own so it stays
 * out of the main page's state. Every number comes from the backend.
 */

import { useCallback, useEffect, useState } from "react";
import { getTax } from "@/lib/taxApi";
import type { TaxResponse } from "@/lib/taxApi";
import { CreditPoints } from "./CreditPoints";
import { DecemberChecklist } from "./DecemberChecklist";
import { ReserveCentre } from "./ReserveCentre";
import { TaxProfileForm } from "./TaxProfileForm";
import { dmy, H2, nis, SECTION } from "./ui";

type Tab = "points" | "december" | "reserve" | "profile";
const TABS: [Tab, string][] = [
  ["points", "נקודות זיכוי"],
  ["december", "צ'קליסט סוף שנה"],
  ["reserve", "מרכז מילואים"],
  ["profile", "פרופיל מס"],
];

export function TaxBenefits({ reloadKey }: { reloadKey: unknown }) {
  const [data, setData] = useState<TaxResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [memberId, setMemberId] = useState<number | null>(null);
  const [tab, setTab] = useState<Tab>(() => (new Date().getMonth() >= 10 ? "december" : "points"));

  const load = useCallback(async () => {
    try {
      setData(await getTax());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    getTax()
      .then((d) => {
        if (!cancelled) setData(d);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  const run = useCallback(
    async (fn: () => Promise<unknown>, ok?: string) => {
      try {
        await fn();
        if (ok) setNotice(ok);
        setError(null);
        await load();
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
    },
    [load],
  );

  const m = data?.members.find((x) => x.member_id === memberId) ?? data?.members[0];

  return (
    <section className={SECTION}>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className={H2 + " mb-0"}>הטבות מס ומילואים</h2>
        {data && data.household_refund_missing_ils > 0 && (
          <span className="text-sm text-terracotta">
            בבית אולי חסר בשנים שנסגרו: {nis(data.household_refund_missing_ils)}
          </span>
        )}
      </div>
      {error && <p className="mb-3 rounded-[3px] bg-wash-neg px-3 py-2 text-sm text-terracotta">{error}</p>}
      {notice && <p className="mb-3 rounded-[3px] bg-wash-pos px-3 py-2 text-sm text-forest">{notice}</p>}
      {!data || !m ? (
        <p className="text-sm text-muted">טוען…</p>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap gap-2">
            {data.members.length > 1 &&
              data.members.map((x) => (
                <button
                  key={x.member_id}
                  onClick={() => setMemberId(x.member_id)}
                  className={`rounded-full border px-3 py-1 text-xs ${
                    x.member_id === m.member_id ? "border-forest text-forest" : "border-line text-muted"
                  }`}
                >
                  {x.display_name}
                </button>
              ))}
            <span className="mx-1" />
            {TABS.map(([k, label]) => (
              <button
                key={k}
                onClick={() => setTab(k)}
                className={`rounded-[3px] px-3 py-1 text-sm ${
                  tab === k ? "bg-forest text-white" : "border border-line text-ink"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {tab === "points" && <CreditPoints key={m.member_id} m={m} data={data} run={run} />}
          {tab === "december" && <DecemberChecklist key={m.member_id} m={m} data={data} run={run} />}
          {tab === "reserve" && <ReserveCentre key={m.member_id} m={m} data={data} run={run} />}
          {tab === "profile" && <TaxProfileForm key={m.member_id} m={m} run={run} />}

          <p className="mt-4 text-xs text-faint">
            {data.disclaimer_he} הכללים נבדקו ב-{dmy(data.rules.checked_on)}.
          </p>
        </>
      )}
    </section>
  );
}
