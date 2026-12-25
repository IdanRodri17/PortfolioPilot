"use client";

/** V55: an amount drawn in dots, like a display board, and a count-up for it. */

import { useEffect, useRef, useState } from "react";
import { cx } from "./format";
import s from "./home.module.css";

// Seven rows each; the comma hangs one row below the line.
const GLYPHS: Record<string, string> = {
  "0": ".###.|#...#|#...#|#...#|#...#|#...#|.###.",
  "1": ".#.|##.|.#.|.#.|.#.|.#.|###",
  "2": ".###.|#...#|....#|...#.|..#..|.#...|#####",
  "3": ".###.|#...#|....#|..##.|....#|#...#|.###.",
  "4": "...#.|..##.|.#.#.|#..#.|#####|...#.|...#.",
  "5": "#####|#....|####.|....#|....#|#...#|.###.",
  "6": ".###.|#....|#....|####.|#...#|#...#|.###.",
  "7": "#####|....#|...#.|..#..|..#..|..#..|..#..",
  "8": ".###.|#...#|#...#|.###.|#...#|#...#|.###.",
  "9": ".###.|#...#|#...#|.####|....#|....#|.###.",
  ",": "..|..|..|..|..|.#|.#|#.",
  "₪": "####..#|#...#.#|#.#.#.#|#.#.#.#|#.#.#.#|#.#...#|#.####.",
};

function draw(text: string) {
  let x = 0;
  let path = "";
  for (const ch of text) {
    const rows = GLYPHS[ch]?.split("|");
    if (!rows) continue;
    rows.forEach((row, y) => {
      for (let i = 0; i < row.length; i++) if (row[i] === "#") path += `M${x + i + 0.5} ${y + 0.5}h.01`;
    });
    x += rows[0].length + 1;
  }
  return { path, width: Math.max(1, x - 1) };
}

/** `label` is what a screen reader says: the final amount while `text` still counts. */
export function DotNumber({ text, label = text, className }: { text: string; label?: string; className?: string }) {
  const { path, width } = draw(text);
  return (
    <svg
      className={cx(s.dots, className)}
      viewBox={`0 0 ${width} 7`}
      preserveAspectRatio="xMaxYMid meet"
      role="img"
      aria-label={label}
    >
      <path d={path} />
    </svg>
  );
}

/** Counts from the last value to the new one; jumps when motion is reduced. */
export function useCount(target: number, ms = 950): number {
  const [shown, setShown] = useState(target);
  const at = useRef(target);
  useEffect(() => {
    const from = at.current;
    if (from === target) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const t0 = performance.now();
    let frame = requestAnimationFrame(function step(t) {
      const p = still ? 1 : Math.min(1, Math.max(0, (t - t0) / ms));
      at.current = p === 1 ? target : from + (target - from) * (1 - (1 - p) ** 3);
      setShown(at.current);
      if (p < 1) frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [target, ms]);
  return shown;
}
