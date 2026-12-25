"use client";

/** V55: the same money by kind, as a ring. A row shows its share and what in it is available. */

import { useState } from "react";
import type { NetWorthPart, NetWorthResponse } from "@/lib/financeApi";
import { cx, fullDate, nis, shareText } from "./format";
import { Icon } from "./icons";
import type { IconName } from "./icons";
import { LIQUID, PART_LABELS } from "./tankModel";
import type { Load } from "./useLoad";
import s from "./home.module.css";

const KINDS: { key: string; name: string; icon: IconName; color: string; parts: NetWorthPart[] }[] = [
  { key: "pension", name: "פנסיה", icon: "pension", color: "var(--k-pension)", parts: ["pension", "managers_insurance"] },
  {
    key: "hishtalmut",
    name: "השתלמות",
    icon: "hishtalmut",
    color: "var(--k-hishtalmut)",
    parts: ["hishtalmut_liquid", "hishtalmut_locked"],
  },
  { key: "invest", name: "השקעות", icon: "invest", color: "var(--k-invest)", parts: ["portfolio"] },
  { key: "gemel", name: "גמל", icon: "gemel", color: "var(--k-gemel)", parts: ["gemel_invest", "gemel"] },
  { key: "other", name: "אחר", icon: "other", color: "var(--k-other)", parts: ["other"] },
];

export function Kinds({ load }: { load: Load<NetWorthResponse> }) {
  // The tank already says that it's empty, or that the amounts didn't load.
  if (load.failed && !load.data) return null;
  if (load.data && load.data.networth.total_ils <= 0) return null;
  return (
    <section className={cx(s.card, s.kinds)} aria-busy={!load.data}>
      <div className={s.cardTop}>
        <Icon name="donut" />
        <h2>לפי סוג</h2>
      </div>
      {load.data ? <Ring data={load.data} /> : <span className={cx(s.wait, s.waitRing)} />}
    </section>
  );
}

function Ring({ data }: { data: NetWorthResponse }) {
  const [hover, setHover] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const nw = data.networth;
  const kinds = KINDS.map((k) => {
    const parts = k.parts.map((part) => ({ part, ils: nw.parts[part] ?? 0 })).filter((x) => x.ils > 0);
    return { ...k, parts, ils: parts.reduce((sum, x) => sum + x.ils, 0) };
  }).filter((k) => k.ils > 0);
  const most = Math.max(...kinds.map((k) => k.ils));
  const key = hover ?? picked;
  const hot = kinds.find((k) => k.key === key);
  // The ring's length is 100. Round ends only when even the smallest slice has room for them.
  const round = kinds.length > 1 && kinds.every((k) => k.ils / nw.total_ils > 0.06);
  const gap = kinds.length === 1 ? 0 : round ? 5.2 : 1;
  const stale = nw.portfolios.find((p) => p.as_of && !p.live)?.as_of;

  return (
    <>
      <div className={s.ring}>
        <svg viewBox="0 0 38 38" aria-hidden="true">
          <circle className={s.ringTrack} cx="19" cy="19" r="15.9155" strokeWidth="4" />
          {kinds.map((k, i) => {
            const before = kinds.slice(0, i).reduce((sum, x) => sum + x.ils, 0);
            const share = (k.ils / nw.total_ils) * 100;
            return (
              <circle
                key={k.key}
                cx="19"
                cy="19"
                r="15.9155"
                stroke={k.color}
                strokeWidth={hot?.key === k.key ? 5 : 4}
                strokeLinecap={round ? "round" : "butt"}
                strokeDasharray={`${Math.max(0.4, share - gap).toFixed(2)} 100`}
                strokeDashoffset={(-((before / nw.total_ils) * 100 + gap / 2)).toFixed(2)}
                opacity={hot && hot.key !== k.key ? 0.35 : 1}
              />
            );
          })}
        </svg>
        <div className={s.ringMid}>
          <b className={s.fig}>{hot ? shareText(hot.ils / nw.total_ils) : nis(nw.total_ils)}</b>
          <span>{hot ? hot.name : "סך הכול"}</span>
        </div>
      </div>
      <ul>
        {kinds.map((k) => {
          const free = k.parts.filter((x) => LIQUID.includes(x.part)).reduce((sum, x) => sum + x.ils, 0);
          return (
            <li key={k.key}>
              <button
                type="button"
                className={s.kind}
                style={{ "--kind": k.color } as React.CSSProperties}
                aria-expanded={picked === k.key}
                onClick={() => setPicked(picked === k.key ? null : k.key)}
                onPointerEnter={(e) => e.pointerType === "mouse" && setHover(k.key)}
                onPointerLeave={() => setHover(null)}
              >
                <span className={s.kindIcon}>
                  <Icon name={k.icon} />
                </span>
                <span>
                  <span className={s.kindLine}>
                    <b>{k.name}</b>
                    <b className={s.fig}>{nis(k.ils)}</b>
                  </span>
                  <span className={s.bar}>
                    <i style={{ width: `${(k.ils / most) * 100}%` }} />
                  </span>
                </span>
              </button>
              {picked === k.key && (
                <p className={s.kindMore}>
                  {free === k.ils ? "הכול זמין." : free === 0 ? "הכול נעול." : `זמין ${nis(free)}, נעול ${nis(k.ils - free)}.`}
                  {k.parts.length > 1 && ` ${k.parts.map((x) => `${PART_LABELS[x.part]}: ${nis(x.ils)}`).join(", ")}.`}
                </p>
              )}
            </li>
          );
        })}
      </ul>
      <p className={s.small}>
        {nw.portfolio_missing_fx
          ? "בלי תיק ההשקעות: אין כרגע שער דולר. "
          : stale && `שווי התיק לפי הדוח האחרון מ־${fullDate(stale)}. `}
        {nw.portfolios.some((p) => p.owners.length > 1) && "תיק משותף נספר פעם אחת. "}
        {!data.change && "השינוי החודשי יופיע אחרי חודש של נתונים."}
      </p>
    </>
  );
}
