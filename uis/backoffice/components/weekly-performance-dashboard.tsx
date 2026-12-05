"use client";

import { useLanguage } from "@/components/language-provider";
import type { Dictionary } from "@/lib/i18n";
import {
  currentWeekStart,
  formatCount,
  formatMoney,
  formatPercent,
  formatWeekRange,
  groupByCurrency,
  locationLabel,
  shiftWeek,
  type CurrencyGroup,
} from "@/lib/business-performance";
import type {
  LocationPerformance,
  PipelineRunSummary,
  WeeklyLocationPerformance,
} from "@/types/business-performance";

type KpiKey =
  | "total_purchase_cost"
  | "total_waste_cost"
  | "waste_ratio"
  | "stockout_events_count"
  | "price_alert_events_count";

type ReportingMessages = Dictionary["reporting"];

interface KpiDefinition {
  key: KpiKey;
  /** Nombre exacto del KPI en la sección "KPIs a medir" del BRIEFING (en castellano). */
  name: string;
  measures: string;
  format: (value: number, currency: string) => string;
}

// Mismo orden y mismos nombres que la sección 2 del BRIEFING de Brasaland; los textos, del diccionario.
function buildKpis(m: ReportingMessages): KpiDefinition[] {
  return [
    { key: "total_purchase_cost", ...m.kpis.total_purchase_cost, format: formatMoney },
    { key: "total_waste_cost", ...m.kpis.total_waste_cost, format: formatMoney },
    { key: "waste_ratio", ...m.kpis.waste_ratio, format: (value) => formatPercent(value) },
    { key: "stockout_events_count", ...m.kpis.stockout_events_count, format: (value) => m.times(formatCount(value), value) },
    { key: "price_alert_events_count", ...m.kpis.price_alert_events_count, format: (value) => m.alerts(formatCount(value), value) },
  ];
}

const cardClass = "grid gap-4 rounded-lg border border-gray-200 bg-white p-4 sm:p-6";
const buttonClass =
  "min-h-11 rounded-lg border border-gray-400 bg-white px-4 font-semibold disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2";

function Freshness({ run }: { run: PipelineRunSummary | null }) {
  const { t, locale } = useLanguage();
  const m = t.reporting;
  if (!run) return null;
  if (run.status === "running") {
    return <p className="text-sm text-gray-700">{m.updating}</p>;
  }
  const updatedFormatter = new Intl.DateTimeFormat(locale("es-ES"), {
    dateStyle: "long",
    timeStyle: "short",
    timeZone: "UTC",
  });
  const updatedAt = run.finished_at ? new Date(run.finished_at) : null;
  return (
    <div className="grid gap-2">
      {updatedAt && !Number.isNaN(updatedAt.getTime()) && (
        <p className="text-sm text-gray-700">
          {m.updatedOn}{" "}
          <time dateTime={run.finished_at ?? undefined}>{updatedFormatter.format(updatedAt)} UTC</time>.
        </p>
      )}
      {run.status === "failed" && (
        <p role="status" className="rounded bg-amber-50 p-3 text-sm text-amber-950">
          {m.lastRunFailed}
        </p>
      )}
    </div>
  );
}

function rankByKpi(rows: LocationPerformance[], key: KpiKey): LocationPerformance[] {
  return [...rows].sort(
    (a, b) => b[key] - a[key] || Number(a.location_id) - Number(b.location_id),
  );
}

function KpiTable({ kpi, group }: { kpi: KpiDefinition; group: CurrencyGroup }) {
  const { t, localize } = useLanguage();
  const m = t.reporting;
  const groupLabel = localize(group.label);
  const rows = rankByKpi(group.locations, kpi.key);
  const max = Math.max(...rows.map((row) => row[kpi.key]), 0);
  const total = group.totals[kpi.key];

  return (
    <div className="grid min-w-0 gap-2">
      <h3 className="font-semibold text-gray-800">{groupLabel}</h3>
      {max === 0 ? (
        <p className="text-sm text-gray-700">
          {m.noActivity(groupLabel)}
        </p>
      ) : (
        <div className="min-w-0 overflow-x-auto">
          <table className="w-full min-w-[420px] border-collapse text-left text-sm text-gray-800">
            <caption className="sr-only">{m.tableCaption(kpi.name, groupLabel)}</caption>
            <thead className="bg-gray-100 text-xs uppercase text-gray-700">
              <tr>
                <th scope="col" className="px-3 py-2">{m.location}</th>
                <th scope="col" className="px-3 py-2 text-right">{kpi.name}</th>
                <th scope="col" className="w-2/5 px-3 py-2">
                  <span className="sr-only">{m.comparison}</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {rows.map((row) => (
                <tr key={row.location_id}>
                  <th scope="row" className="px-3 py-2 font-normal">{localize(locationLabel(row.location_id))}</th>
                  <td className="px-3 py-2 text-right font-semibold tabular-nums">
                    {kpi.format(row[kpi.key], row.currency)}
                  </td>
                  <td className="px-3 py-2" aria-hidden="true">
                    <div className="h-3 w-full rounded bg-gray-100">
                      <div
                        className="h-3 rounded bg-orange-600"
                        style={{ width: `${max > 0 ? (row[kpi.key] / max) * 100 : 0}%` }}
                      />
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot className="border-t-2 border-gray-300">
              <tr>
                <th scope="row" className="px-3 py-2 text-left">
                  {kpi.key === "waste_ratio" ? m.allLocations : m.total}
                </th>
                <td className="px-3 py-2 text-right font-bold tabular-nums">
                  {kpi.format(total, group.currency)}
                </td>
                <td />
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </div>
  );
}

function SummaryTiles({ group, kpis }: { group: CurrencyGroup; kpis: KpiDefinition[] }) {
  const { t, localize } = useLanguage();
  const groupLabel = localize(group.label);
  return (
    <section aria-label={t.reporting.summaryOf(groupLabel)} className="grid gap-2">
      <h3 className="font-semibold text-gray-800">
        {groupLabel} · {t.reporting.locationCount(group.locations.length)}
      </h3>
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {kpis.map((kpi) => (
          <div key={kpi.key} className="rounded-lg border border-gray-200 bg-gray-50 p-3">
            <dt className="text-xs font-semibold text-gray-700">{kpi.name}</dt>
            <dd className="mt-1 text-lg font-bold tabular-nums">
              {kpi.format(group.totals[kpi.key], group.currency)}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

interface WeeklyPerformanceDashboardProps {
  report: WeeklyLocationPerformance | null;
  latestRun: PipelineRunSummary | null;
  loading: boolean;
  error: string | null;
  selectedWeek: string | null;
  onSelectWeek: (weekStart: string | null) => void;
  onRetry: () => void;
}

export default function WeeklyPerformanceDashboard({
  report,
  latestRun,
  loading,
  error,
  selectedWeek,
  onSelectWeek,
  onRetry,
}: WeeklyPerformanceDashboardProps) {
  const { t, localize, locale } = useLanguage();
  const m = t.reporting;
  const kpis = buildKpis(m);

  if (loading) {
    return (
      <p role="status" className="rounded-lg border border-gray-200 bg-white p-5 text-gray-700">
        {m.loading}
      </p>
    );
  }

  if (error) {
    return (
      <div role="alert" className="grid gap-3 rounded-lg border border-red-300 bg-red-50 p-5 text-red-950">
        <p>{localize(error)}</p>
        <button type="button" onClick={onRetry} className="min-h-11 w-fit rounded border border-red-800 px-4 font-semibold underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2">
          {m.retry}
        </button>
      </div>
    );
  }

  if (!report) return null;

  if (!report.week_start) {
    return (
      <p role="status" className="rounded-lg border border-gray-200 bg-white p-5 text-gray-700">
        {m.noWeek}
      </p>
    );
  }

  const week = report.week_start;
  const groups = groupByCurrency(report.locations);
  const nextWeek = shiftWeek(week, 1);
  const isCurrentWeek = week === currentWeekStart();

  return (
    <div className="grid min-w-0 gap-6">
      <section aria-labelledby="report-period" className={cardClass}>
        <div className="grid gap-1">
          <p className="text-sm font-semibold text-gray-700">{m.period}</p>
          <h2 id="report-period" className="text-xl font-bold sm:text-2xl">
            {m.weekOf(formatWeekRange(week, locale("es-ES")))}
          </h2>
          {isCurrentWeek && (
            <p className="text-sm text-amber-900">
              {m.currentWeek}
            </p>
          )}
          <Freshness run={latestRun} />
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={buttonClass} onClick={() => onSelectWeek(shiftWeek(week, -1))}>
            {m.previousWeek}
          </button>
          <button
            type="button"
            className={buttonClass}
            disabled={nextWeek > currentWeekStart()}
            onClick={() => onSelectWeek(nextWeek)}
          >
            {m.nextWeek}
          </button>
          {selectedWeek !== null && (
            <button type="button" className={buttonClass} onClick={() => onSelectWeek(null)}>
              {m.latestWeek}
            </button>
          )}
        </div>
      </section>

      {groups.length === 0 ? (
        <p role="status" className="rounded-lg border border-gray-200 bg-white p-5 text-gray-700">
          {m.noFigures}
        </p>
      ) : (
        <>
          <section aria-labelledby="summary" className={cardClass}>
            <div>
              <h2 id="summary" className="text-xl font-bold">{m.weekSummary}</h2>
              <p className="text-sm text-gray-700">
                {m.currencyNote}
              </p>
            </div>
            {groups.map((group) => <SummaryTiles key={group.currency} group={group} kpis={kpis} />)}
          </section>

          {kpis.map((kpi) => (
            <section key={kpi.key} aria-labelledby={`kpi-${kpi.key}`} className={cardClass}>
              <div>
                <h2 id={`kpi-${kpi.key}`} className="text-xl font-bold">{kpi.name}</h2>
                <p className="text-sm text-gray-700">{kpi.measures}{m.ranking}</p>
              </div>
              {groups.map((group) => <KpiTable key={group.currency} kpi={kpi} group={group} />)}
            </section>
          ))}
        </>
      )}
    </div>
  );
}
