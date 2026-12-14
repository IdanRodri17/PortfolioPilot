"use client";

/**
 * V40: "כסף שנשכח" on /finance.
 *
 * Shows what the backend found in the imported clearing-house data (accounts
 * with no deposits, several accounts of the same kind, fees above the usual)
 * and the yearly check of the free official searches (הר הכסף). Everything is
 * an estimate from the last file, to check with the fund company.
 */

import { useCallback, useEffect, useState } from "react";
import {
  deleteCheck,
  getForgottenScan,
  saveCheck,
} from "@/lib/forgottenApi";
import type { CheckSource, ForgottenScan, MemberCheckStatus } from "@/lib/forgottenApi";

const SECTION = "rounded-3xl bg-card p-5 shadow-card ring-1 ring-line/60";
const H2 = "mb-3 font-serif text-base font-semibold text-ink";
const BTN =
  "rounded-xl border border-line bg-inset min-h-10 px-4 py-2 text-sm font-medium text-ink transition-colors hover:border-forest disabled:opacity-50";
const BTN_PRIMARY =
  "rounded-xl bg-forest min-h-10 px-4 py-2 text-sm font-medium text-on-accent transition-opacity hover:opacity-90 disabled:opacity-50";
const INPUT = "rounded-xl border border-line bg-inset min-h-10 px-3 py-2 text-base sm:text-sm text-ink";

const nis = (n: number | null | undefined) =>
  n == null ? "—" : `₪${Math.round(n).toLocaleString("he-IL")}`;
const d = (s: string | null | undefined) => (s ? new Date(s).toLocaleDateString("he-IL") : "—");

const SOURCE_LABELS: Record<CheckSource, string> = {
  gov: "הר הכסף (משרד האוצר)",
  boi: "הר הכסף 2 (בנק ישראל)",
};

export default function ForgottenMoney({
  reloadKey,
  memberName,
}: {
  reloadKey: unknown;
  memberName: Map<number, string>;
}) {
  const [data, setData] = useState<ForgottenScan | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await getForgottenScan());
      setErr(null);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    getForgottenScan()
      .then((x) => {
        if (!cancelled) setData(x);
      })
      .catch((e) => {
        if (!cancelled) setErr(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  if (!data) return err ? <p className="text-sm text-terracotta">{err}</p> : null;
  const s = data.summary;

  return (
    <section className={SECTION}>
      <h2 className={H2}>כסף שנשכח</h2>
      {err && <p className="mb-3 rounded-xl bg-wash-neg px-3 py-2 text-sm text-terracotta">{err}</p>}
      {notice && <p className="mb-3 rounded-xl bg-wash-pos px-3 py-2 text-sm text-forest">{notice}</p>}

      {data.findings.length === 0 ? (
        <p className="text-sm text-muted">
          בקבצים שיובאו לא מצאתי חשבונות בלי הפקדות, חשבונות כפולים או דמי ניהול גבוהים.
        </p>
      ) : (
        <>
          <div className="mb-4 grid grid-cols-2 gap-4 sm:grid-cols-3">
            <Stat label="חשבונות בלי הפקדות" value={`${s.inactive_count} (${nis(s.inactive_balance_ils)})`} />
            <Stat label="סוגי קופות לאיחוד" value={String(s.merge_groups)} />
            <Stat label="דמי ניהול מעל המקובל, בשנה" value={s.yearly_fee_excess_ils ? `כ-${nis(s.yearly_fee_excess_ils)}` : "—"} />
          </div>
          <ul className="space-y-3 text-sm">
            {data.findings.map((f, i) => (
              <li key={`${f.code}-${f.account_ids.join("-")}-${i}`} className="flex gap-2">
                <span className={f.level === "warn" ? "text-terracotta" : "text-ochre"}>●</span>
                <span>
                  <span className="font-medium text-ink">{f.title_he}</span>
                  <span className="mr-2 text-xs text-faint">({memberName.get(f.member_id) ?? ""})</span>
                  <span className="mt-0.5 block leading-relaxed text-muted">{f.body_he}</span>
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="mt-3 text-xs text-faint">
        הערכה לפי קובץ המסלקה האחרון. &quot;בלי הפקדות&quot; = לא נכנס כסף מעל{" "}
        {Math.round(data.assumptions.inactive_after_days / 30)} חודשים. התחזיות מניחות תשואה של{" "}
        {data.assumptions.projection_return_pct}% בשנה. לפני שמאחדים או עוברים קופה, כדאי לבדוק עם
        החברה. זה מידע, לא ייעוץ.
      </p>

      <div className="mt-6 border-t border-line pt-4">
        <h3 className="mb-2 text-sm font-medium text-ink">בדיקה שנתית בהר הכסף</h3>
        <p className="mb-3 text-sm text-muted">
          פעם בשנה כדאי לבדוק לכל בן משפחה אם יש כסף שנשכח. ב
          <a className="underline hover:text-ink" href={data.links.gov} target="_blank" rel="noopener noreferrer">
            חיפוש החסכונות של משרד האוצר
          </a>{" "}
          (פנסיה, גמל, השתלמות, ביטוח חיים) צריך מספר זהות ותאריך הנפקה, וב
          <a className="underline hover:text-ink" href={data.links.boi} target="_blank" rel="noopener noreferrer">
            הר הכסף 2 של בנק ישראל
          </a>{" "}
          (פיקדונות וחשבונות בנק רדומים) נכנסים עם ההזדהות הממשלתית. שניהם בחינם. אין צורך לשלם לאף
          חברה על חיפוש כזה.
        </p>
        <div className="space-y-3">
          {data.checks.map((c) => (
            <CheckRow
              key={c.member_id}
              c={c}
              today={data.today}
              onSaved={async (msg) => {
                setNotice(msg);
                await load();
              }}
              onError={setErr}
            />
          ))}
        </div>
      </div>
    </section>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs text-faint">{label}</div>
      <div className="mt-1 font-serif text-lg text-ink">{value}</div>
    </div>
  );
}

function CheckRow({
  c,
  today,
  onSaved,
  onError,
}: {
  c: MemberCheckStatus;
  today: string;
  onSaved: (msg: string) => Promise<void>;
  onError: (msg: string | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [date, setDate] = useState(today);
  const [sources, setSources] = useState<CheckSource[]>(["gov", "boi"]);
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const toggle = (src: CheckSource) =>
    setSources((cur) => (cur.includes(src) ? cur.filter((x) => x !== src) : [...cur, src]));

  async function save() {
    if (sources.length === 0) {
      onError("צריך לסמן לפחות אתר אחד שבדקתם.");
      return;
    }
    setBusy(true);
    try {
      const year = Number(date.slice(0, 4));
      await saveCheck(c.member_id, year, {
        checked_on: date,
        sources,
        found_amount_ils: amount ? Number(amount) : null,
        note: note || null,
      });
      setOpen(false);
      setAmount("");
      setNote("");
      onError(null);
      await onSaved(`הבדיקה של ${c.display_name} נשמרה`);
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function remove(year: number) {
    setBusy(true);
    try {
      await deleteCheck(c.member_id, year);
      onError(null);
      await onSaved("הבדיקה נמחקה");
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-xl border border-line bg-inset/40 p-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <span className="font-medium text-ink">{c.display_name}</span>
          <span className={`mr-2 ${c.due ? "text-terracotta" : "text-forest"}`}>
            {c.due
              ? c.last_checked_on
                ? `הבדיקה האחרונה ב-${d(c.last_checked_on)}, הגיע הזמן לבדוק שוב`
                : "עוד לא נבדק"
              : `נבדק ב-${d(c.last_checked_on)}`}
          </span>
        </div>
        <button className={BTN} onClick={() => setOpen((x) => !x)} disabled={busy}>
          {open ? "ביטול" : "רשמתי בדיקה"}
        </button>
      </div>
      {open && (
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          <label className="flex items-center gap-2">
            <span className="text-xs text-faint">תאריך</span>
            <input type="date" className={INPUT} value={date} max={today} onChange={(e) => setDate(e.target.value)} />
          </label>
          <div className="flex flex-wrap items-center gap-3">
            {(Object.keys(SOURCE_LABELS) as CheckSource[]).map((src) => (
              <label key={src} className="flex items-center gap-1">
                <input type="checkbox" checked={sources.includes(src)} onChange={() => toggle(src)} />
                <span>{SOURCE_LABELS[src]}</span>
              </label>
            ))}
          </div>
          <label className="flex items-center gap-2">
            <span className="text-xs text-faint">כמה נמצא (₪, לא חובה)</span>
            <input
              type="number"
              min={0}
              className={INPUT + " w-28"}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </label>
          <input
            className={INPUT}
            placeholder="מה נמצא, למשל: קופת גמל ישנה בהפניקס"
            maxLength={500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <div className="sm:col-span-2">
            <button className={BTN_PRIMARY} onClick={save} disabled={busy}>
              {busy ? "שומר…" : "שמירה"}
            </button>
          </div>
        </div>
      )}
      {c.history.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-muted">
          {c.history.map((x) => (
            <li key={x.year} className="flex flex-wrap items-center gap-2">
              <span>
                {x.year}: {d(x.checked_on)} · {x.sources.map((s) => SOURCE_LABELS[s]).join(", ")}
                {x.found_amount_ils ? ` · נמצא ${nis(x.found_amount_ils)}` : ""}
                {x.note ? ` · ${x.note}` : ""}
              </span>
              <button className="text-faint underline hover:text-terracotta" onClick={() => remove(x.year)} disabled={busy}>
                מחיקה
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
