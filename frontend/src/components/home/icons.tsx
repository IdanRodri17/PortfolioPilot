/** V55: the home screen's line icons, one path each on a 24 px grid. */

import { cx } from "./format";
import s from "./home.module.css";

const PATHS = {
  // navigation, by NAV_ITEMS key
  home: "M4 11.2 12 4.5l8 6.7M6.3 9.6V19h11.4V9.6M10 19v-5h4v5",
  savings:
    "M5 7c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3ZM5 7v5c0 1.7 3.1 3 7 3s7-1.3 7-3V7M5 12v5c0 1.7 3.1 3 7 3s7-1.3 7-3v-5",
  tax: "M6 3.5h12v17l-2.4-1.6-2.4 1.6L12 19.6l-1.2.9-2.4-1.6L6 20.5v-17ZM9.6 13.6l4.8-5M9.7 8.8h.01M14.3 13.4h.01",
  invest: "M4 17.5 9.5 12l3.5 3.5 7-7.5M15 8h5v5",
  more: "M5.5 12h.01M12 12h.01M18.5 12h.01",
  // cards
  lock: "M7.5 11V8.5a4.5 4.5 0 0 1 9 0V11M5.5 11h13v9h-13z",
  calendar: "M5 6.5h14v13H5zM5 10.5h14M9 4v4M15 4v4",
  donut: "M11 4.6A8 8 0 1 0 19.4 13H11V4.6ZM14.8 3.9a8 8 0 0 1 5.3 5.3h-5.3V3.9Z",
  search: "M10.5 4.5a6 6 0 1 0 0 12 6 6 0 0 0 0-12ZM15 15l4.5 4.5",
  bell: "M7 9.5a5 5 0 0 1 10 0c0 4.8 2 6 2 6H5s2-1.2 2-6ZM10.4 19a1.9 1.9 0 0 0 3.2 0",
  // kinds of money
  pension: "M4 12a8 8 0 0 1 16 0ZM12 12v8M9 20h6",
  hishtalmut: "M3 9.5 12 5l9 4.5-9 4.5-9-4.5ZM7 11.8V16c0 1.2 2.2 2.3 5 2.3s5-1.1 5-2.3v-4.2M21 9.5V15",
  gemel:
    "M8 4h8M9 4v3.2C6.6 8.3 5 10.7 5 13.5 5 17.6 8.1 20 12 20s7-2.4 7-6.5c0-2.8-1.6-5.2-4-6.3V4M9 14h6",
  other: "M5 8.5h14v11H5zM5 8.5 7 4.5h10l2 4M10 12.5h4",
  // actions
  tick: "M5.5 12.5 10 17l8.5-9.5",
  down: "M6.5 9.5 12 15l5.5-5.5",
  back: "M19 12H5M11 6l-6 6 6 6",
  out: "M14 4.5h5v15h-5M15 12H4.5M8.5 8l-4 4 4 4",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, className }: { name: IconName; className?: string }) {
  return (
    <svg className={cx(s.icon, name === "more" && s.iconDots, className)} viewBox="0 0 24 24" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}

export function Logo() {
  return (
    <svg className={s.logo} viewBox="0 0 52 52" role="img" aria-label="PortfolioPilot">
      <defs>
        <linearGradient id="pp-logo-night" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#2a2070" />
          <stop offset="1" stopColor="#0f0a28" />
        </linearGradient>
        <linearGradient id="pp-logo-sea" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#5b90ff" />
          <stop offset="1" stopColor="#2340cf" />
        </linearGradient>
        <clipPath id="pp-logo-shape">
          <rect width="52" height="52" rx="17" />
        </clipPath>
      </defs>
      <g clipPath="url(#pp-logo-shape)">
        <rect width="52" height="52" fill="url(#pp-logo-night)" />
        <path
          className={s.logoWave}
          d="M-26 37q6.5-3.6 13 0t13 0 13 0 13 0 13 0 13 0V52H-26Z"
          fill="url(#pp-logo-sea)"
        />
      </g>
      <path
        d="M10.5 31.5 21 20.5l8 6.5 12.5-14.5"
        fill="none"
        stroke="#fff"
        strokeWidth="4.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
