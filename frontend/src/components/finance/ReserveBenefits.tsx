"use client";

/**
 * V47: "מילואים: ארנונה, משכנתא ודירה בהנחה" on /finance. Uses the reserve
 * days from the reserve centre and two facts (owns a home, registered for
 * arnona) to show the benefits reservists ask for outside the IDF grants:
 * arnona discount, eligibility-loan top-up, discounted-housing priority, and a
 * spouse-days line to check with HR. Every line is "probably" or "worth
 * checking". Self-contained so it doesn't grow finance/page.tsx.
 */

import { useEffect, useState } from "react";
import {
  getReserveBenefits,
  putReserveBenefits,
  type ArnonaStatus,
  type MemberReserveBenefits,
  type ReserveBenefitsView,
} from "@/lib/reserveBenefitsApi";

const SECTION = "rounded-[4px] border border-line bg-card p-5";
const H2 = "mb-3 text-xs font-semibold uppercase tracking-[0.12em] text-faint";
const INPUT = "w-full rounded-[3px] border border-line bg-inset px-2 py-1 text-sm text-ink";
const BTN_PRIMARY =
  "rounded-[3px] bg-forest px-3 py-1.5 text-sm text-white transition-opacity hover:opacity-90 disabled:opacity-50";

const ARNONA_HE: Record<ArnonaStatus, string> = {
  not_started: "עוד לא ביקשתי",
  requested: "ביקשתי",
  approved: "אושר",
  declined: "נדחה",
};
const tri = (v: boolean | null) => (v == null ? "" : v ? "yes" : "no");
const fromTri = (v: string) => (v === "" ? null : v === "yes");

function badge(e: boolean | null) {
  if (e === true) return <span className="text-xs text-forest">כנראה מגיע</span>;
  if (e === false) return <span className="text-xs text-faint">כנראה לא מגיע</span>;
  return <span className="text-xs text-label">כדאי לבדוק</span>;
}

function MemberBlock({ m, onSaved }: { m: MemberReserveBenefits; onSaved: () => void }) {
  const [owns, setOwns] = useState(tri(m.extra.owns_home));
  const [holder, setHolder] = useState(tri(m.extra.arnona_holder));
  const [status, setStatus] = useState<ArnonaStatus>(m.extra.arnona_status);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await putReserveBenefits(m.member_id, {
        owns_home: fromTri(owns),
        arnona_holder: fromTri(holder),
        arnona_status: status,
      });
      setMsg("נשמר");
      onSaved();
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-4">
      <p className="text-sm font-medium text-ink">{m.display_name}</p>
      {m.benefits.length === 0 ? (
        <p className="mt-1 text-sm text-muted">לפי מה שמילאת, לא מצאתי כאן הטבה שכדאי לבדוק.</p>
      ) : (
        <ul className="mt-2 space-y-3">
          {m.benefits.map((b) => (
            <li key={b.code} className="rounded-[3px] border border-line bg-inset p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm font-medium text-ink">{b.title_he}</p>
                {badge(b.eligible)}
              </div>
              <p className="mt-1 text-sm text-label">{b.body_he}</p>
              <p className="mt-1 text-sm text-label">{b.how_he}</p>
              {b.note_he && <p className="mt-1 text-xs text-faint">{b.note_he}</p>}
              <a
                href={b.source_url}
                target="_blank"
                rel="noopener noreferrer"
                className="mt-1 inline-block text-xs text-label underline underline-offset-2 hover:text-ink"
              >
                מקור
              </a>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
        <label className="text-xs text-label">
          יש לי דירה בבעלותי
          <select className={INPUT} value={owns} onChange={(e) => setOwns(e.target.value)}>
            <option value="">לא ידוע</option>
            <option value="yes">כן</option>
            <option value="no">לא</option>
          </select>
        </label>
        <label className="text-xs text-label">
          רשום/ה כמחזיק/ה בנכס בארנונה
          <select className={INPUT} value={holder} onChange={(e) => setHolder(e.target.value)}>
            <option value="">לא ידוע</option>
            <option value="yes">כן</option>
            <option value="no">לא</option>
          </select>
        </label>
        <label className="text-xs text-label">
          הנחה בארנונה
          <select className={INPUT} value={status} onChange={(e) => setStatus(e.target.value as ArnonaStatus)}>
            {Object.entries(ARNONA_HE).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="mt-2 flex items-center gap-3">
        <button className={BTN_PRIMARY} disabled={busy} onClick={save}>
          שמור
        </button>
        {msg && <span className="text-xs text-label">{msg}</span>}
      </div>
    </div>
  );
}

export default function ReserveBenefits({ reloadKey }: { reloadKey: unknown }) {
  const [data, setData] = useState<ReserveBenefitsView | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    getReserveBenefits()
      .then((x) => {
        if (!cancelled) {
          setData(x);
          setErr(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setErr(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey, tick]);

  if (err) {
    return (
      <section className={SECTION}>
        <h2 className={H2}>מילואים: ארנונה, משכנתא ודירה בהנחה</h2>
        <p className="text-sm text-muted">לא הצלחתי לטעון את הטבות המילואים: {err}</p>
      </section>
    );
  }
  if (!data) return null;
  const withDays = data.members.filter((m) => m.has_reserve_days);
  if (withDays.length === 0) return null; // nothing to say until reserve days are entered

  return (
    <section className={SECTION}>
      <h2 className={H2}>מילואים: ארנונה, משכנתא ודירה בהנחה</h2>
      <p className="text-sm text-muted">
        הטבות שמבקשים מחוץ למענקי צה״ל, לפי ימי המילואים שמילאת למעלה. אף אחת מהן לא מגיעה לבד.
      </p>
      {withDays.map((m) => (
        <MemberBlock key={m.member_id} m={m} onSaved={() => setTick((t) => t + 1)} />
      ))}
      <p className="mt-3 text-xs text-faint">
        מידע לבדיקה בלבד. את הזכאות קובעים העירייה, משרד הבינוי והשיכון והבנק, והתנאים יכולים להשתנות.
      </p>
    </section>
  );
}
