"use client";

/**
 * V55: all of the household's money as a tank. What can be used is water, what
 * is still locked is ice, and the water line is to scale. The buttons on top
 * move it to the months in which a study fund opens.
 */

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import type { Household, NetWorthResponse } from "@/lib/financeApi";
import { DotNumber, useCount } from "./DotNumber";
import { cx, dayMonth, DOT, fullDate, nis, shareText, signedNis } from "./format";
import { Ice } from "./Ice";
import { Icon } from "./icons";
import { availableAt, buildTank, shareAt, tankSpots } from "./tankModel";
import type { Spots, Tile } from "./tankModel";
import type { Load } from "./useLoad";
import s from "./home.module.css";

type Vars = React.CSSProperties & Record<`--${string}`, string | number>;

export function Tank({
  load,
  h,
  memberName,
}: {
  load: Load<NetWorthResponse>;
  h: Household | null;
  memberName: Map<number, string>;
}) {
  if (load.data && h) {
    return load.data.networth.total_ils > 0 ? (
      <FullTank data={load.data} h={h} memberName={memberName} />
    ) : (
      <EmptyTank missingRate={load.data.networth.portfolio_missing_fx} />
    );
  }
  return (
    <section className={s.tank} aria-busy={!load.failed}>
      <Ice />
      <div className={s.tankTop}>
        <h2>כל הכסף של הבית</h2>
        {load.failed ? (
          <div className={s.tankSay}>
            <p>לא הצלחתי לטעון את הסכומים.</p>
            <button type="button" className={s.btn} onClick={load.reload}>
              לנסות שוב
            </button>
          </div>
        ) : (
          <p className={s.tankSum}>
            <span className={cx(s.wait, s.waitSum)} />
          </p>
        )}
      </div>
    </section>
  );
}

function EmptyTank({ missingRate }: { missingRate: boolean }) {
  return (
    <section className={s.tank} style={{ "--p-height": "250px", "--w-height": "300px" } as Vars}>
      <Ice />
      <div className={s.tankTop}>
        <h2>כל הכסף של הבית</h2>
        <div className={s.tankSay}>
          <p>
            {missingRate
              ? "התיק לא נכלל כי שער הדולר לא זמין כרגע, וחוץ ממנו עוד אין כאן נתונים."
              : "עוד אין כאן נתונים. אפשר להתחיל מקובץ המסלקה הפנסיונית או מתיק ההשקעות."}
          </p>
          <Link className={s.btn} href="/finance?tab=data">
            להעלות קובץ
          </Link>
          <Link className={cx(s.btn, s.btnSoft)} href="/portfolio">
            להוסיף תיק השקעות
          </Link>
        </div>
      </div>
    </section>
  );
}

function FullTank({ data, h, memberName }: { data: NetWorthResponse; h: Household; memberName: Map<number, string> }) {
  const nw = data.networth;
  const model = useMemo(() => buildTank(nw, h.accounts, memberName, h.today), [nw, h, memberName]);
  const [picked, setPicked] = useState(0);
  const stop = Math.min(picked, model.stops.length - 1);

  const free = availableAt(model, stop, nw.liquid_ils);
  const share = shareAt(model, stop, nw.liquid_ils);
  const locked = Math.max(0, nw.total_ils - free);
  const shown = useCount(free);

  // Beside a long list the tank stretches; the water line follows, to scale.
  const box = useRef<HTMLElement>(null);
  const [tall, setTall] = useState(0);
  useEffect(() => {
    if (!box.current) return;
    const watch = new ResizeObserver(([e]) => setTall(Math.round(e.borderBoxSize[0].blockSize)));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);

  const { phone, wide } = tankSpots(model, stop, nw.liquid_ils, tall);
  const either = (is: (x: Spots) => boolean) => cx(is(phone) && "phone", is(wide) && "wide") || undefined;

  const wet = model.tiles.filter((t) => t.opens <= stop);
  const icy = model.tiles.filter((t) => t.opens > stop);
  const label = model.stops[stop].label;
  const when = stop === 0 ? label : `${/^\d/.test(label) ? "ב־" : "ב"}${label}`;

  return (
    <section
      ref={box}
      className={s.tank}
      aria-label="כל הכסף של הבית: מה זמין ומה נעול"
      data-deep={either((x) => x.deep)}
      data-shallow={either((x) => x.shallow)}
      data-high={either((x) => x.high)}
      style={{ ...spotVars("p", phone), ...spotVars("w", wide) } as Vars}
    >
      <Ice />
      {share > 0 && <Sea />}
      <div className={s.tankTop}>
        <h2>כל הכסף של הבית</h2>
        <p className={cx(s.fig, s.tankSum)}>{nis(nw.total_ils)}</p>
        {nw.portfolio_missing_fx ? (
          // Without it the change from last month would look like a loss.
          <p className={cx(s.chip, s.chipWarn)}>בלי תיק ההשקעות: אין כרגע שער דולר</p>
        ) : (
          data.change && (
            <p className={s.chip} title={`מאז ${fullDate(data.change.since)}`}>
              <span>
                <b className={s.fig}>{signedNis(data.change.change_ils)}</b> מאז {dayMonth(data.change.since)}
              </span>
            </p>
          )
        )}
        {locked >= 1 && (
          <p className={s.locked}>
            <Icon name="lock" />
            <span>
              נעול <b className={s.fig}>{nis(locked)}</b>
            </span>
          </p>
        )}
      </div>
      {model.stops.length > 1 && (
        <div className={cx(s.seg, s.stops)} role="group" aria-label="מתי">
          {model.stops.map((x, i) => (
            <button key={x.key} type="button" aria-pressed={i === stop} onClick={() => setPicked(i)}>
              {x.label}
            </button>
          ))}
        </div>
      )}
      <div className={s.free}>
        <p>
          זמין {when}
          {DOT}
          <b>{shareText(share)}</b>
          {stop > 0 && " מהכסף של היום"}
        </p>
        <DotNumber text={nis(shown)} label={nis(free)} />
      </div>
      {/* One list, so a tile that turns to water moves and isn't made anew. */}
      {model.tiles.map((t) => {
        const isWet = t.opens <= stop;
        const beside = isWet ? wet : icy;
        return (
          <TankTile
            key={t.key}
            t={t}
            at={beside.indexOf(t)}
            of={beside.length}
            wet={isWet}
            stop={stop}
            onStop={setPicked}
          />
        );
      })}
    </section>
  );
}

const spotVars = (k: "p" | "w", x: Spots): Vars => ({
  [`--${k}-height`]: `${Math.round(x.height)}px`,
  [`--${k}-water`]: `${Math.round(x.line)}px`,
  [`--${k}-number`]: `${Math.round(x.num)}px`,
  [`--${k}-float`]: `${Math.round(x.ice)}px`,
});

function TankTile({
  t,
  at,
  of,
  wet,
  stop,
  onStop,
}: {
  t: Tile;
  at: number;
  of: number;
  wet: boolean;
  stop: number;
  onStop: (stop: number) => void;
}) {
  const row = Math.floor(at / 3);
  const inRow = Math.min(3, of - row * 3);
  const look = {
    className: cx(s.tile, wet ? s.wet : s.icy),
    // On wide screens a short row sits at the far end, away from the number.
    style: { "--col": at % 3, "--col-wide": (at % 3) + 3 - inRow, "--row": row } as Vars,
    title: t.full,
  };
  const inside = (
    <>
      <TileLine text={t.name} />
      <TileLine text={nis(t.ils)} className={s.fig} />
      <TileLine text={t.note} className={s.tileNote} />
    </>
  );
  // A study fund with a date moves the water to that date and back.
  if (t.opens > 0 && t.opens !== Infinity) {
    return (
      <button type="button" {...look} onClick={() => onStop(stop >= t.opens ? t.opens - 1 : t.opens)}>
        {inside}
      </button>
    );
  }
  return (
    <Link {...look} href={t.part === "portfolio" ? "/invest" : "/finance?tab=savings"}>
      {inside}
    </Link>
  );
}

/** A narrow tile makes a long line smaller before it cuts it. */
function TileLine({ text, className }: { text: string; className?: string }) {
  return (
    <span className={className} style={{ "--chars": text.length } as Vars}>
      {text}
    </span>
  );
}

// left %, size px, how far into the loop, loop length in seconds
const BUBBLES = [
  [8, 7, 0, 9],
  [15, 4, 3, 7],
  [24, 10, 5, 11],
  [37, 5, 1, 8],
  [49, 8, 6, 10],
  [58, 4, 2, 7],
  [66, 6, 4, 9],
  [77, 11, 7, 12],
  [86, 5, 2.5, 8],
  [94, 7, 5.5, 10],
];

function Sea() {
  return (
    <div className={s.sea} aria-hidden="true">
      <svg className={cx(s.wave, s.waveBack)} viewBox="0 0 1200 28" preserveAspectRatio="none">
        <path d="M0 14Q75 0 150 14T300 14T450 14T600 14T750 14T900 14T1050 14T1200 14V28H0Z" />
      </svg>
      <svg className={s.wave} viewBox="0 0 1200 20" preserveAspectRatio="none">
        <path d="M0 10Q100 0 200 10T400 10T600 10T800 10T1000 10T1200 10V20H0Z" />
      </svg>
      <svg className={cx(s.wave, s.waveFoam)} viewBox="0 0 1200 20" preserveAspectRatio="none">
        <path vectorEffect="non-scaling-stroke" d="M0 10Q100 0 200 10T400 10T600 10T800 10T1000 10T1200 10" />
      </svg>
      {BUBBLES.map(([left, size, into, loop]) => (
        <i
          key={left}
          className={s.bubble}
          style={{
            left: `${left}%`,
            width: size,
            height: size,
            animationDelay: `-${into}s`,
            animationDuration: `${loop}s`,
          }}
        />
      ))}
    </div>
  );
}
