/** V55: the ice of the tank. Facets catch the light on one edge, cracks run between them. */

import s from "./home.module.css";

const FACETS: { from: [number, number]; to: [number, number]; light: number; d: string }[] = [
  { from: [440, 111], to: [444, 216], light: 0.62, d: "M-10 128L120 104L268 150L430 96L600 134L760 76L910 92L928 196L778 180L618 238L448 200L286 254L138 208L8 232Z" },
  { from: [581, 218], to: [431, 218], light: 0.6, d: "M590 -10L548 92L612 206L566 330L590 470L440 496L416 356L462 232L398 118L440 16Z" },
  { from: [299, 232], to: [426, 217], light: 0.5, d: "M262 -10L306 110L268 232L338 360L320 470L448 462L466 352L396 224L434 102L390 -18Z" },
  { from: [487, 250], to: [478, 172], light: 0.42, d: "M910 214L770 186L660 250L520 226L372 292L190 262L-10 322L-24 244L176 184L358 214L506 148L646 172L756 108L896 136Z" },
  { from: [772, 210], to: [865, 221], light: 0.55, d: "M806 -10L742 120L790 262L752 470L844 488L882 280L834 138L898 8Z" },
  { from: [94, 210], to: [8, 217], light: 0.55, d: "M74 -10L128 120L66 262L110 470L24 484L-20 276L42 134L-12 4Z" },
  { from: [451, 54], to: [510, 42], light: 0.4, d: "M430 -10L470 70L452 101L516 115L534 84L494 4Z" },
];

const CRACKS = [
  "M-10 128L120 104L268 150L430 96L600 134L760 76L910 92",
  "M590 -10L548 92L612 206L566 330L590 470",
  "M262 -10L306 110L268 232L338 360L320 470",
  "M910 214L770 186L660 250L520 226L372 292L190 262L-10 322",
  "M806 -10L742 120L790 262L752 470",
  "M74 -10L128 120L66 262L110 470",
  "M430 -10L470 70L452 101",
].join("");

const HAIRLINES = [
  "M120 104L152 170L134 236",
  "M268 150L226 196L236 262",
  "M430 96L398 160L420 214L396 262",
  "M600 134L664 176L690 240",
  "M760 76L716 58L690 -10",
  "M548 92L486 70L452 18",
  "M306 110L352 84L372 24",
  "M742 120L690 150L676 204",
  "M790 262L846 300L860 372",
  "M128 120L190 94L204 30",
  "M612 206L650 190L700 214",
  "M66 262L24 236L-10 246",
].join("");

export function Ice() {
  return (
    <svg className={s.ice} viewBox="0 0 900 460" preserveAspectRatio="xMidYMin slice" aria-hidden="true">
      <defs>
        {FACETS.map((f, i) => (
          <linearGradient
            key={i}
            id={`pp-ice-${i}`}
            gradientUnits="userSpaceOnUse"
            x1={f.from[0]}
            y1={f.from[1]}
            x2={f.to[0]}
            y2={f.to[1]}
          >
            <stop offset="0" className={s.iceLight} stopOpacity={f.light} />
            <stop offset="1" className={s.iceLight} stopOpacity="0" />
          </linearGradient>
        ))}
      </defs>
      <g>
        {FACETS.map((f, i) => (
          <path key={i} fill={`url(#pp-ice-${i})`} d={f.d} />
        ))}
      </g>
      <path className={s.crack} d={CRACKS} />
      <path className={s.hairline} d={HAIRLINES} />
    </svg>
  );
}
