/**
 * V55: what the tank on the home screen shows. Pure.
 *
 * Money that can be used today is water, the rest is ice. A study fund with a
 * known opening date turns into water at that date, so each such month is a
 * "stop". Amounts are always today's: nothing here guesses growth or future
 * deposits.
 */

import type { NetWorth, NetWorthPart, SavingsAccount, SavingsKind } from "@/lib/financeApi";
import { addYears, dayMonth, monthName, monthOf } from "./format";

const STUDY_FUND_YEARS = 6; // the backend's HISHTALMUT_LIQUID_YEARS
const MAX_STOPS = 3;
const PER_ROW = 3;

export const LIQUID: NetWorthPart[] = ["portfolio", "hishtalmut_liquid", "gemel_invest"];

export const PART_LABELS: Record<NetWorthPart, string> = {
  portfolio: "תיק ההשקעות",
  pension: "פנסיה",
  hishtalmut_liquid: "השתלמות נזילה",
  hishtalmut_locked: "השתלמות (עוד לא נזילה)",
  gemel: "קופת גמל",
  gemel_invest: "גמל להשקעה",
  managers_insurance: "ביטוח מנהלים",
  other: "אחר",
};

const SHORT_KIND: Record<SavingsKind, string> = {
  pension: "פנסיה",
  hishtalmut: "השתלמות",
  gemel: "גמל",
  gemel_invest: "גמל להשקעה",
  managers_insurance: "ביטוח מנהלים",
  other: "חיסכון",
};

const LOCKED_NOTE: Partial<Record<NetWorthPart, string>> = {
  pension: "קצבה בפרישה",
  managers_insurance: "לפרישה",
  gemel: "לפרישה",
  other: "נעול",
};

export interface Tile {
  key: string;
  part: NetWorthPart;
  name: string;
  /** Who and where, for the tooltip and screen readers. */
  full: string;
  ils: number;
  note: string;
  /** Index of the stop at which it is available: 0 = today, Infinity = never here. */
  opens: number;
}

export interface Stop {
  key: string;
  label: string;
}

export interface TankModel {
  total: number;
  stops: Stop[];
  tiles: Tile[];
}

const valueOf = (a: SavingsAccount) => a.estimate?.estimated_balance_ils ?? a.balance_ils ?? 0;

function partOf(a: SavingsAccount, today: string): NetWorthPart {
  if (a.kind === "hishtalmut") {
    return a.opened_date && addYears(a.opened_date, STUDY_FUND_YEARS) <= today
      ? "hishtalmut_liquid"
      : "hishtalmut_locked";
  }
  return a.kind;
}

/** Folds every tile that matches into one. */
function merge(tiles: Tile[], match: (t: Tile) => boolean, name: (n: number) => string): Tile[] {
  const hit = tiles.filter(match);
  if (hit.length < 2) return tiles;
  const one: Tile = {
    ...hit[0],
    key: hit.map((t) => t.key).join("+"),
    name: name(hit.length),
    full: hit.map((t) => t.full).join(", "),
    ils: hit.reduce((s, t) => s + t.ils, 0),
  };
  if (hit.some((t) => t.note !== hit[0].note)) one.note = hit[0].opens === 0 ? "נזילות" : "עוד לא נזילות";
  return tiles.filter((t) => t === hit[0] || !match(t)).map((t) => (t === hit[0] ? one : t));
}

export function buildTank(
  nw: NetWorth,
  accounts: SavingsAccount[],
  memberName: Map<number, string>,
  today: string,
): TankModel {
  let tiles: Tile[] = [];

  if (nw.parts.portfolio > 0) {
    const asOf = nw.portfolios.find((p) => p.as_of && !p.live)?.as_of;
    tiles.push({
      key: "portfolio",
      part: "portfolio",
      name: PART_LABELS.portfolio,
      full: PART_LABELS.portfolio,
      ils: nw.parts.portfolio,
      note: !asOf ? "זמין" : asOf === today ? "נכון להיום" : `נכון ל־${dayMonth(asOf)}`,
      opens: 0,
    });
  }

  const byPart = new Map<NetWorthPart, SavingsAccount[]>();
  for (const a of accounts) {
    if (valueOf(a) <= 0) continue;
    const p = partOf(a, today);
    byPart.set(p, [...(byPart.get(p) ?? []), a]);
  }
  // The total is the source of truth: a part whose accounts don't add up to it
  // is shown as one amount.
  const addsUp = (part: NetWorthPart) =>
    Math.abs((byPart.get(part) ?? []).reduce((s, a) => s + valueOf(a), 0) - nw.parts[part]) <= 2;

  // Study funds that open later: the nearest few months become the stops.
  const opening = (a: SavingsAccount) => (a.opened_date ? addYears(a.opened_date, STUDY_FUND_YEARS) : null);
  const locked = addsUp("hishtalmut_locked") ? (byPart.get("hishtalmut_locked") ?? []) : [];
  const months = [...new Set(locked.flatMap((a) => opening(a)?.slice(0, 7) ?? []))].sort().slice(0, MAX_STOPS);

  for (const [part, ils] of Object.entries(nw.parts) as [NetWorthPart, number][]) {
    if (part === "portfolio" || ils <= 0) continue;
    if (!addsUp(part)) {
      tiles.push({
        key: part,
        part,
        name: PART_LABELS[part],
        full: PART_LABELS[part],
        ils,
        note: LIQUID.includes(part) ? "זמין" : (LOCKED_NOTE[part] ?? "נעול"),
        opens: LIQUID.includes(part) ? 0 : Infinity,
      });
      continue;
    }
    for (const a of byPart.get(part) ?? []) {
      const who = a.member_id != null ? memberName.get(a.member_id) : undefined;
      const same = accounts.filter((b) => b.kind === a.kind && valueOf(b) > 0);
      const twin = same.filter((b) => b.member_id === a.member_id).length > 1;
      const kind = SHORT_KIND[a.kind];
      const opens = opening(a);
      const base = {
        key: `account-${a.id ?? a.account_ref ?? a.provider}`,
        part,
        // Tiles are narrow: say whose it is only when two people have one.
        name: twin ? `${kind} ${a.provider}` : same.length > 1 && who ? `${kind} ${who}` : kind,
        full: [kind, who && `של ${who}`, `ב${a.provider}`].filter(Boolean).join(" "),
        ils: valueOf(a),
      };
      if (part === "hishtalmut_liquid") {
        tiles.push({ ...base, note: `נזילה מ־${opens?.slice(0, 4)}`, opens: 0 });
      } else if (part === "gemel_invest") {
        tiles.push({ ...base, note: "תמיד זמין", opens: 0 });
      } else if (part === "hishtalmut_locked" && opens) {
        const at = months.indexOf(opens.slice(0, 7));
        tiles.push({ ...base, note: `נזילה מ־${monthOf(opens)}`, opens: at === -1 ? Infinity : at + 1 });
      } else {
        const note = part === "hishtalmut_locked" ? "חסר תאריך" : (LOCKED_NOTE[part] ?? "נעול");
        tiles.push({ ...base, note, opens: Infinity });
      }
    }
  }

  // Too many to read: fold the ones that say the same thing, pensions first.
  const ice = () => tiles.filter((t) => t.opens > 0).length;
  const folds: [NetWorthPart, (n: number) => string][] = [
    ["pension", (n) => (n === 2 ? "שתי הפנסיות" : `${n} קרנות פנסיה`)],
    ["managers_insurance", (n) => `${n} ביטוחי מנהלים`],
    ["gemel", (n) => `${n} קופות גמל`],
    ["other", (n) => `${n} חסכונות`],
  ];
  for (const [part, name] of folds) {
    if (ice() > PER_ROW) tiles = merge(tiles, (t) => t.part === part, name);
  }
  if (ice() > PER_ROW * 2) {
    tiles = merge(tiles, (t) => t.part === "hishtalmut_locked" && t.opens === Infinity, (n) => `${n} השתלמויות`);
    for (let i = 1; i <= months.length; i++) {
      tiles = merge(tiles, (t) => t.opens === i, (n) => `${n} השתלמויות`);
    }
  }
  if (tiles.filter((t) => t.opens !== Infinity).length > PER_ROW * 2) {
    tiles = merge(tiles, (t) => t.part === "hishtalmut_liquid", (n) => `${n} השתלמויות`);
    tiles = merge(tiles, (t) => t.part === "gemel_invest", (n) => `${n} קופות להשקעה`);
  }

  tiles.sort((a, b) => a.opens - b.opens || b.ils - a.ils);

  return {
    total: nw.total_ils,
    stops: [
      { key: "today", label: "היום" },
      // Four buttons only fit a phone with the short form, 2/2028.
      ...months.map((m) => ({ key: m, label: (months.length > 2 ? monthOf : monthName)(`${m}-01`) })),
    ],
    tiles,
  };
}

/** Money available at a stop, in today's amounts. */
export const availableAt = (m: TankModel, stop: number, liquidToday: number) =>
  liquidToday + m.tiles.reduce((s, t) => s + (t.opens > 0 && t.opens <= stop ? t.ils : 0), 0);

/** The available share of everything at a stop, 0 to 1. */
export const shareAt = (m: TankModel, stop: number, liquidToday: number) =>
  Math.min(1, availableAt(m, stop, liquidToday) / m.total);

interface Rows {
  wet: number;
  icy: number;
}

function rowsAt(m: TankModel, stop: number): Rows {
  const wet = m.tiles.filter((t) => t.opens <= stop).length;
  return { wet: Math.ceil(wet / PER_ROW), icy: Math.ceil((m.tiles.length - wet) / PER_ROW) };
}

/** Where things stand in the tank, in px from its bottom. */
export interface Spots {
  /** The least height it needs. The wide one stretches beside a taller card. */
  height: number;
  /** The water line, to scale: the available share of the height. */
  line: number;
  num: number;
  ice: number;
  /** The number is under water (white) and not on the ice (dark). */
  deep: boolean;
  /** The water is lower than the tiles that float in it. */
  shallow: boolean;
  /** The water reaches the heading. */
  high: boolean;
}

/**
 * Both layouts at once; home.module.css picks one by the width it has. The
 * sizes here (tile rows, number, heading) are the ones .tank uses there.
 * `tall` is the height it really got, 0 before it is known.
 */
export function tankSpots(
  m: TankModel,
  stop: number,
  liquidToday: number,
  tall: number,
): { phone: Spots; wide: Spots } {
  const stops = m.stops.map((_, i) => ({ share: shareAt(m, i, liquidToday), rows: rowsAt(m, i) }));
  const most = Math.max(...stops.map((x) => x.rows.wet + x.rows.icy));
  return {
    phone: phoneSpots(stops, stop, most),
    wide: wideSpots(stops[stop].share, stops[stop].rows, most, tall),
  };
}

const TITLE = 140;
const PHONE = { row: 82, number: 78 };
const WIDE = { row: 83, number: 88 };

/** One column, from the top: heading, stops, ice, the number, water. */
function phoneSpots(stops: { share: number; rows: Rows }[], stop: number, most: number): Spots {
  const head = TITLE + (stops.length > 1 ? 60 : 0);
  const least = 16 + most * PHONE.row + PHONE.number + head + 30;

  const at = (height: number) =>
    stops.map(({ share, rows }) => {
      const line = share * height;
      const floor = 16 + rows.wet * PHONE.row; // top of the tiles in the water
      const deep = line - 24 - PHONE.number >= floor;
      const iceTop = height - head - rows.icy * PHONE.row + 8;
      const top = height - head - 8 - PHONE.number; // right under the heading
      const num = deep ? Math.min(line - 24 - PHONE.number, top) : Math.max(line + 16, floor + 8);
      const ice = Math.min(Math.max(line + 24, floor + 8, deep ? 0 : num + PHONE.number + 14), iceTop);
      return {
        height,
        line,
        // Little ice left: it hangs into the water, and the number goes below it.
        num: deep && rows.icy > 0 ? Math.min(num, ice - 14 - PHONE.number) : num,
        ice,
        deep,
        shallow: line < floor - 8,
        high: line > height - TITLE,
      };
    });

  // The water line is to scale, so how much fits above and below it depends on
  // the height: the lowest one where nothing overlaps at any stop, and if it
  // can be, all the ice is above the water.
  const heights = Array.from({ length: 38 }, (_, i) => least + i * 4);
  const clear = (x: Spots) => x.deep || x.ice >= x.num + PHONE.number + 8;
  const dry = (x: Spots, i: number) => stops[i].rows.icy === 0 || x.ice >= x.line + 16;
  const height =
    heights.find((h) => at(h).every((x, i) => clear(x) && dry(x, i))) ??
    heights.find((h) => at(h).every(clear)) ??
    heights[heights.length - 1];
  return at(height)[stop];
}

/** The number at the start of the line, the tiles at its end. */
function wideSpots(share: number, rows: Rows, most: number, tall: number): Spots {
  const least = Math.max(446, 78 + most * WIDE.row + 44);
  const height = Math.max(least, tall);
  const line = share * height;
  const floor = 20 + rows.wet * WIDE.row;
  const deep = line - 30 - WIDE.number >= 14;
  return {
    height: least,
    line,
    num: deep ? Math.min(line - 30 - WIDE.number, height - TITLE - WIDE.number - 8) : line + 18,
    ice: Math.min(Math.max(line + 24, floor + 6), height - 78 - rows.icy * WIDE.row + 9),
    deep,
    shallow: line < floor - 8,
    high: line > height - TITLE,
  };
}
