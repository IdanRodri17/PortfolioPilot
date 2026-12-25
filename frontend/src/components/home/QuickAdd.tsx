"use client";

/**
 * V55: one line to record a buy or a sale. It shows what it understood and what
 * the position will be; only the button (or Enter) saves, and the toast undoes.
 */

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { getPortfolioOrNull, upsertPortfolio, validateTicker } from "@/lib/api";
import { formatMoney } from "@/lib/money";
import type { PortfolioResponse } from "@/lib/types";
import { useUserId } from "@/lib/useUserId";
import { cx, ltr } from "./format";
import { Icon } from "./icons";
import type { Say } from "./Toast";
import { applyTrade, nativeCurrency, parseTrade, planTrade, positionOf, withPosition } from "./trade";
import type { Look, Plan, Position } from "./trade";
import s from "./home.module.css";

const units = (n: number) =>
  n === 1 ? "יחידה אחת" : `${n.toLocaleString("en-US", { maximumFractionDigits: 8 })} יחידות`;
const same = (a: Position, b: Position) => a.qty === b.qty && a.cost === b.cost && a.date === b.date;

export function QuickAdd({ say }: { say: Say }) {
  const { userId } = useUserId();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // For the preview only; saving reads the portfolio again first.
  const [held, setHeld] = useState<{ portfolio: PortfolioResponse | null } | null>(null);
  const [round, setRound] = useState(0);
  const [looks, setLooks] = useState<Record<string, Look>>({});

  const trade = useMemo(() => parseTrade(text), [text]);
  const symbol = trade?.symbol;
  const look = symbol ? looks[symbol] : undefined;
  const plan: Plan | null = !trade ? null : held ? planTrade(trade, look, held.portfolio) : { state: "wait" };

  useEffect(() => {
    if (!symbol || look) return;
    const timer = setTimeout(() => {
      const know = (x: Look) => setLooks((all) => ({ ...all, [symbol]: x }));
      validateTicker(symbol).then(
        (r) => know(r.found ? { state: "found", name: r.name ?? null, price: r.price ?? null } : { state: "none" }),
        () => know({ state: "unknown" }),
      );
    }, 400);
    return () => clearTimeout(timer);
  }, [symbol, look]);

  // Once the box is open and the login is known, whichever comes last.
  useEffect(() => {
    if (!open || !userId || held) return;
    let late = false;
    getPortfolioOrNull(userId).then(
      (portfolio) => {
        if (!late) setHeld({ portfolio });
      },
      () => {
        if (!late) setError("לא הצלחתי לקרוא את התיק. כדאי לנסות שוב.");
      },
    );
    return () => {
      late = true;
    };
  }, [open, userId, held, round]);

  function show() {
    setOpen(true);
    setRound((n) => n + 1); // reads the portfolio again if that didn't work before
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    if (!userId || plan?.state !== "ready") {
      show();
      return;
    }
    const t = plan.trade;
    const stop = (why: string) => {
      setError(why);
      setOpen(true); // Safari: pressing the button took the focus out of the box
    };
    setBusy(true);
    setError(null);
    try {
      const fresh = await getPortfolioOrNull(userId);
      setHeld({ portfolio: fresh });
      const before = positionOf(fresh, t.symbol);
      const result = applyTrade(before, t);
      if ("problem" in result || !same(before, plan.before)) {
        stop("התיק השתנה בינתיים. אלה המספרים החדשים, אפשר לשמור שוב.");
        return;
      }
      const portfolio = await upsertPortfolio({ user_id: userId, ...withPosition(fresh, t.symbol, result.after) });
      setHeld({ portfolio });
      setText("");
      setOpen(false);
      say(
        `${t.buy ? "נוספו לתיק" : "ירדו מהתיק"}: ${units(t.qty)} של ${t.symbol}. הסכום כאן יתעדכן בדוח הבא.`,
        () => undo(userId, t.symbol, before, result.after),
      );
    } catch {
      stop("השמירה לא הצליחה. כדאי לבדוק את התיק ולנסות שוב.");
    } finally {
      setBusy(false);
    }
  }

  async function undo(user: string, sym: string, before: Position, after: Position) {
    try {
      const fresh = await getPortfolioOrNull(user);
      if (!same(positionOf(fresh, sym), after)) {
        say("התיק השתנה מאז, אז לא החזרתי. אפשר לתקן במסך התיק.");
        return;
      }
      const portfolio = await upsertPortfolio({ user_id: user, ...withPosition(fresh, sym, before) });
      setHeld({ portfolio });
      say(`בוטל. ${sym} חזר למה שהיה.`);
    } catch {
      say("הביטול לא הצליח. אפשר לתקן במסך התיק.");
    }
  }

  return (
    <div
      className={s.add}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") setOpen(false);
      }}
    >
      <form onSubmit={save}>
        <label>
          <span className="sr-only">מה קניתם או מכרתם</span>
          <input
            type="text"
            autoComplete="off"
            enterKeyHint="done"
            placeholder="קניתם או מכרתם? כתבו כאן"
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              if (error) show();
              setError(null);
              setOpen(true);
            }}
            onFocus={show}
          />
        </label>
        <button type="submit" className={s.btn} aria-label={busy ? "שומר" : "שמירה בתיק"}>
          <b>{busy ? "שומר…" : "שמירה"}</b>
          <Icon name={plan?.state === "ready" ? "tick" : "back"} />
        </button>
      </form>
      {open && (
        // Keeps the focus in the field, so a tap here doesn't close the box.
        <div className={s.addBox} onMouseDown={(e) => e.preventDefault()} aria-live="polite">
          {plan ? <Preview plan={plan} symbol={symbol ?? ""} look={look} typedPrice={trade?.price ?? null} /> : <Help />}
          {error && <p className={s.warn}>{error}</p>}
        </div>
      )}
    </div>
  );
}

function Help() {
  return (
    <>
      <p>כותבים פעולה, כמות, סימול ומחיר ליחידה. למשל:</p>
      <p className={s.addSample}>
        קניתי 3 VOO ב־640
        <br />
        מכרתי 2 AAPL
      </p>
      <p className={s.addLinks}>
        <Link href="/portfolio">לערוך את כל התיק</Link>
        <Link href="/portfolio/import">לייבא תיק</Link>
      </p>
    </>
  );
}

function Preview({
  plan,
  symbol,
  look,
  typedPrice,
}: {
  plan: Plan;
  symbol: string;
  look?: Look;
  typedPrice: number | null;
}) {
  if (plan.state === "wait") return <p>רגע, בודק את {symbol}…</p>;
  if (plan.state === "problem") return <p className={s.warn}>{plan.text}</p>;
  const { trade, before, after, atMarket } = plan;
  const money = (n: number) => ltr(formatMoney(n, nativeCurrency(symbol)));
  const found = look?.state === "found" ? look : null;
  const farFromMarket =
    trade.buy && typedPrice !== null && found?.price ? Math.abs(typedPrice / found.price - 1) > 0.4 : false;
  return (
    <>
      <p>זה מה שהבנתי:</p>
      <p className={s.chips}>
        <span className={cx(s.bit, s.bitVerb)}>{trade.buy ? "קנייה" : "מכירה"}</span>
        <span className={cx(s.bit, s.bitSymbol)}>{symbol}</span>
        <span className={s.bit}>{units(trade.qty)}</span>
        {trade.buy && (
          <span className={s.bit}>{trade.price === null ? "בלי מחיר קנייה" : `${money(trade.price)} ליחידה`}</span>
        )}
      </p>
      {found?.name && (
        <p className={s.addName}>
          <bdi>{found.name}</bdi>
        </p>
      )}
      <p>
        {before.qty === 0
          ? "נכס חדש בתיק."
          : after.qty === 0
            ? `בתיק ${units(before.qty)}, ולא יישאר כלום.`
            : `בתיק ${units(before.qty)}, יהיו ${units(after.qty)}.`}
        {trade.buy && before.cost !== null && after.cost !== null && before.cost !== after.cost && (
          <> מחיר הקנייה הממוצע יעבור מ־{money(before.cost)} ל־{money(after.cost)}.</>
        )}
      </p>
      {trade.buy && before.qty > 0 && before.cost === null && (
        <p>לא רשום לנכס הזה מחיר קנייה, אז מתעדכנת רק הכמות.</p>
      )}
      {atMarket && <p>לא כתבתם מחיר, אז זה מחיר השוק עכשיו.</p>}
      {farFromMarket && found?.price && (
        <p className={s.warn}>מחיר השוק עכשיו הוא {money(found.price)}. מה שכתבתם הוא המחיר ליחידה אחת?</p>
      )}
      {!trade.buy && typedPrice !== null && <p>במכירה מתעדכנת רק הכמות. המחיר לא נשמר.</p>}
      {trade.buy && look?.state === "unknown" && <p>לא הצלחתי לבדוק את הסימול כרגע. אפשר לשמור בכל זאת.</p>}
    </>
  );
}
