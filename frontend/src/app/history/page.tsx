"use client";

import { useEffect, useRef, useState } from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
} from "recharts";
import { getReportsHistory, getReport, getReportSeries, getFxRate } from "@/lib/api";
import type {
  ReportSummary,
  ReportDetail,
  ReportSeriesPoint,
} from "@/lib/types";
import { FinalReportView } from "@/components/FinalReportView";

import { useUserId } from "@/lib/useUserId";
import { AppNav } from "@/components/AppNav";
import { CONCENTRATION_LABEL } from "@/lib/he";

const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
type Fmt = (usdAmount: number) => string;

// V41: history shows ₪ at TODAY's rate (one rate for every row), so the rows
// stay comparable. The page says so under the title. Falls back to $.
function makeFmt(ilsPerUsd: number | null): Fmt {
  if (!ilsPerUsd) return (v) => usd.format(v);
  return (v) => `₪${Math.round(v * ilsPerUsd).toLocaleString("en-US")}`;
}

function dateTimeHe(iso: string): string {
  return new Date(iso).toLocaleString("he-IL", { dateStyle: "short", timeStyle: "short" });
}
const pct = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;

interface TrendPoint {
  label: string;
  totalUsd: number;
  portfolioPct: number;
  sp500Pct: number | null;
  nasdaqPct: number | null;
}

interface TrendTooltipProps {
  active?: boolean;
  payload?: { payload: TrendPoint }[];
}

const SP500_COLOR = "#8C9C98"; // grey
const NASDAQ_COLOR = "#E07B3A"; // orange

function TrendTooltip({ active, payload, fmt }: TrendTooltipProps & { fmt: Fmt }) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload;
  return (
    <div className="rounded-xl border border-line bg-card px-3 py-2 text-xs shadow-lg">
      <p className="text-muted">{p.label}</p>
      <p className="font-mono text-ink">
        התיק {pct(p.portfolioPct)}{" "}
        <span className="text-faint">({fmt(p.totalUsd)})</span>
      </p>
      {p.sp500Pct != null && (
        <p className="font-mono text-faint">S&amp;P 500 {pct(p.sp500Pct)}</p>
      )}
      {p.nasdaqPct != null && (
        <p className="font-mono text-ochre">Nasdaq {pct(p.nasdaqPct)}</p>
      )}
    </div>
  );
}

function ValueTrendChart({ series, fmt }: { series: ReportSeriesPoint[]; fmt: Fmt }) {
  const [showSp500, setShowSp500] = useState(true);
  const [showNasdaq, setShowNasdaq] = useState(true);

  // A line needs at least two points to read as a trend.
  if (series.length < 2) return null;
  // Plot % RETURN from the first report (each series rebased to 0%) so the
  // portfolio and the indices are directly comparable — raw index values are too
  // large to show their moves next to a portfolio value (V24.2). sp500_usd /
  // nasdaq_usd are already rebased to the first total, so dividing by it gives
  // each index's own % return.
  const firstTotal = series[0].total_usd;
  const data: TrendPoint[] = series.map((p) => ({
    label: new Date(p.generated_at).toLocaleDateString("he-IL", {
      month: "short",
      day: "numeric",
    }),
    totalUsd: p.total_usd,
    portfolioPct: firstTotal ? (p.total_usd / firstTotal - 1) * 100 : 0,
    sp500Pct:
      firstTotal && p.sp500_usd != null ? (p.sp500_usd / firstTotal - 1) * 100 : null,
    nasdaqPct:
      firstTotal && p.nasdaq_usd != null
        ? (p.nasdaq_usd / firstTotal - 1) * 100
        : null,
  }));
  const hasSp500 = data.some((d) => d.sp500Pct != null);
  const hasNasdaq = data.some((d) => d.nasdaqPct != null);

  return (
    <section className="mt-8 rounded-3xl bg-card shadow-card ring-1 ring-line/60 p-5">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-serif text-lg font-medium tracking-wide text-ink">
          התשואה שלכם מול השוק
        </h2>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
          <span className="flex items-center gap-1.5 text-muted">
            <span className="h-0.5 w-4 rounded bg-forest" /> התיק שלכם
          </span>
          {hasSp500 && (
            <label className="flex cursor-pointer items-center gap-1.5 text-muted">
              <input
                type="checkbox"
                checked={showSp500}
                onChange={(e) => setShowSp500(e.target.checked)}
                className="h-3 w-3 cursor-pointer accent-[#8C9C98]"
              />
              <span
                className="h-0.5 w-4 rounded"
                style={{ backgroundColor: SP500_COLOR }}
              />{" "}
              S&amp;P 500
            </label>
          )}
          {hasNasdaq && (
            <label className="flex cursor-pointer items-center gap-1.5 text-muted">
              <input
                type="checkbox"
                checked={showNasdaq}
                onChange={(e) => setShowNasdaq(e.target.checked)}
                className="h-3 w-3 cursor-pointer accent-[#E07B3A]"
              />
              <span
                className="h-0.5 w-4 rounded"
                style={{ backgroundColor: NASDAQ_COLOR }}
              />{" "}
              Nasdaq
            </label>
          )}
        </div>
      </div>
      <ResponsiveContainer width="100%" height={220}>
        <LineChart data={data} margin={{ top: 5, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid stroke="#E4E9E7" strokeDasharray="3 3" />
          <XAxis
            dataKey="label"
            stroke="#566664"
            fontSize={11}
            tickLine={false}
            axisLine={{ stroke: "#E4E9E7" }}
            minTickGap={24}
          />
          <YAxis
            stroke="#566664"
            fontSize={11}
            tickLine={false}
            axisLine={false}
            width={48}
            tickFormatter={(v: number) => `${v.toFixed(0)}%`}
          />
          <Tooltip content={<TrendTooltip fmt={fmt} />} />
          {/* Baseline: 0% = the first report. */}
          <ReferenceLine y={0} stroke="#CBD3D0" strokeDasharray="2 2" />
          {hasSp500 && showSp500 && (
            <Line
              type="monotone"
              dataKey="sp500Pct"
              stroke={SP500_COLOR}
              strokeWidth={1.5}
              strokeDasharray="4 3"
              dot={false}
              isAnimationActive={false}
              connectNulls
            />
          )}
          {hasNasdaq && showNasdaq && (
            <Line
              type="monotone"
              dataKey="nasdaqPct"
              stroke={NASDAQ_COLOR}
              strokeWidth={1.5}
              strokeDasharray="2 3"
              dot={false}
              isAnimationActive={false}
              connectNulls
            />
          )}
          <Line
            type="monotone"
            dataKey="portfolioPct"
            stroke="#0F6E64"
            strokeWidth={2}
            dot={{ r: 3, fill: "#0F6E64" }}
            activeDot={{ r: 5 }}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </section>
  );
}

export default function HistoryPage() {
  const { userId } = useUserId();
  const [load, setLoad] = useState<"loading" | "ready" | "error">("loading");
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [series, setSeries] = useState<ReportSeriesPoint[]>([]);
  const [selected, setSelected] = useState<ReportDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [openingId, setOpeningId] = useState<string | null>(null);
  const [ilsPerUsd, setIlsPerUsd] = useState<number | null>(null);
  const fmt = makeFmt(ilsPerUsd);
  // The opened report renders directly under its own row; scroll it into view so
  // a click always visibly lands somewhere.
  const detailRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!userId) return;
    let active = true;
    Promise.all([getReportsHistory(userId), getReportSeries(userId)])
      .then(([hist, ser]) => {
        if (!active) return;
        setReports(hist);
        setSeries(ser);
        setLoad("ready");
      })
      .catch(() => active && setLoad("error"));
    return () => {
      active = false;
    };
  }, [userId]);

  useEffect(() => {
    let active = true;
    getFxRate()
      .then((r) => active && setIlsPerUsd(r.ils_per_usd))
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  async function openReport(id: string) {
    setOpeningId(id);
    setDetailLoading(true);
    setDetailError(null);
    try {
      setSelected(await getReport(id));
    } catch {
      setSelected(null);
      setDetailError("לא הצלחתי לטעון את הדוח. כדאי לנסות שוב.");
    } finally {
      setDetailLoading(false);
    }
  }

  // Bring the opened report into view once it has rendered.
  useEffect(() => {
    if (selected && detailRef.current) {
      detailRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [selected]);

  return (
    <main className="min-h-screen bg-backdrop text-ink">
      <div className="mx-auto max-w-3xl px-4 py-8 sm:px-6 sm:py-10">
        <div className="no-print">
          <AppNav />
          <h1 className="mt-3 font-serif text-3xl font-medium tracking-[-0.02em] sm:text-4xl">היסטוריית דוחות</h1>
          <p className="mt-1 text-sm text-muted">
            דוחות קודמים, מהחדש לישן. לחיצה פותחת את הדוח.
            {ilsPerUsd && " הסכומים בשקלים לפי השער של היום, כדי שאפשר יהיה להשוות בין הדוחות."}
          </p>
        </div>

        {load === "loading" && <p className="mt-8 text-sm text-faint">טוען היסטוריה…</p>}
        {load === "error" && <p className="mt-8 text-sm text-terracotta">לא הצלחתי לטעון את ההיסטוריה.</p>}
        {load === "ready" && (
          <div className="no-print">
            <ValueTrendChart series={series} fmt={fmt} />
          </div>
        )}
        {load === "ready" && reports.length === 0 && (
          <p className="mt-8 rounded-2xl border border-dashed border-line px-4 py-10 text-center text-sm text-faint">
            עוד אין דוחות. אפשר להפיק דוח מעמוד ההשקעות.
          </p>
        )}

        {load === "ready" && reports.length > 0 && (
          <ul className="mt-8 space-y-2 print:mt-0 print:space-y-0">
            {reports.map((r) => {
              const isSel = selected?.report_id === r.report_id;
              const isOpening = openingId === r.report_id;
              const change = r.change_24h_percent ?? 0;
              const up = change >= 0;
              return (
                <li key={r.report_id}>
                  <button
                    onClick={() => openReport(r.report_id)}
                    className={`no-print flex min-h-[40px] w-full items-center justify-between gap-4 rounded-2xl border px-4 py-3 text-start transition-colors ${
                      isSel
                        ? "border-forest bg-wash-pos"
                        : "border-line bg-card hover:bg-inset"
                    }`}
                  >
                    <div>
                      <p className="font-mono text-sm text-ink">
                        {r.total_usd != null ? fmt(r.total_usd) : "—"}
                        <span className={`ms-2 text-xs ${up ? "text-forest" : "text-terracotta"}`}>
                          {up ? "▲" : "▼"} {Math.abs(change).toFixed(2)}%
                        </span>
                      </p>
                      <p className="mt-0.5 text-xs text-faint">
                        {dateTimeHe(r.generated_at)}
                      </p>
                    </div>
                    {r.confidence_flag && (
                      <span
                        className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                          r.confidence_flag === "high"
                            ? "bg-wash-pos text-forest"
                            : "bg-ochre/10 text-ochre"
                        }`}
                      >
                        ביטחון {CONCENTRATION_LABEL[r.confidence_flag] ?? r.confidence_flag}
                      </span>
                    )}
                  </button>

                  {/* The opened report renders directly under its own row. */}
                  {isOpening && detailLoading && (
                    <p className="no-print mt-3 text-sm text-faint">טוען דוח…</p>
                  )}
                  {isOpening && detailError && !detailLoading && (
                    <p className="no-print mt-3 text-sm text-terracotta">
                      {detailError}
                    </p>
                  )}
                  {isSel && selected && !detailLoading && (
                    <div ref={detailRef} className="mt-4 scroll-mt-6">
                      <div className="no-print mb-3 flex items-center justify-between">
                        <h2 className="font-serif text-lg font-medium tracking-wide text-muted">
                          דוח · {dateTimeHe(selected.generated_at)}
                        </h2>
                        <button
                          onClick={() => {
                            setSelected(null);
                            setOpeningId(null);
                          }}
                          className="text-xs text-label transition-colors hover:text-muted"
                        >
                          סגירה ✕
                        </button>
                      </div>
                      <FinalReportView
                        report={selected.report}
                        reportId={selected.report_id}
                      />
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </main>
  );
}