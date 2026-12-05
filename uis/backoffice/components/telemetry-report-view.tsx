"use client";

import type { ReactNode } from "react";

import { useLanguage } from "@/components/language-provider";
import type { TelemetryReport } from "@/types/telemetry-report";

interface TelemetryReportViewProps {
  report: TelemetryReport | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

function formatInstant(value: string, locale: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const instantFormatter = new Intl.DateTimeFormat(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: "UTC",
  });
  return `${instantFormatter.format(date)} UTC`;
}

const sectionClass = "grid gap-3 rounded-lg border border-gray-200 bg-white p-4 sm:p-6";
const tableWrapperClass = "min-w-0 overflow-x-auto";
const tableClass = "w-full min-w-[480px] border-collapse text-left text-sm text-gray-800";
const headClass = "bg-gray-100 text-xs uppercase text-gray-700";
const cellClass = "px-4 py-3";

function MetricSection({
  id,
  title,
  question,
  empty,
  children,
}: {
  id: string;
  title: string;
  question: string;
  empty: boolean;
  children: ReactNode;
}) {
  const { t } = useLanguage();
  return (
    <section aria-labelledby={id} className={sectionClass}>
      <div>
        <h2 id={id} className="text-xl font-bold">{title}</h2>
        <p className="text-sm text-gray-700">{question}</p>
      </div>
      {empty ? (
        <p role="status" className="text-gray-700">{t.telemetry.noData}</p>
      ) : (
        <div className={tableWrapperClass}>{children}</div>
      )}
    </section>
  );
}

export default function TelemetryReportView({
  report,
  loading,
  error,
  onRetry,
}: TelemetryReportViewProps) {
  const { t, localize, locale } = useLanguage();
  const m = t.telemetry;
  const formatLocale = locale("es-ES");
  const numberFormatter = new Intl.NumberFormat(formatLocale, { maximumFractionDigits: 1 });
  const percentFormatter = new Intl.NumberFormat(formatLocale, {
    style: "percent",
    maximumFractionDigits: 1,
  });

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
        <button
          type="button"
          onClick={onRetry}
          className="min-h-11 w-fit rounded border border-red-800 px-4 font-semibold underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          {m.retry}
        </button>
      </div>
    );
  }

  if (!report) return null;

  const { metrics } = report;
  const maxEvents = metrics.events_per_day.reduce((max, row) => Math.max(max, row.events), 1);

  return (
    <div className="grid min-w-0 gap-6">
      <p className="rounded-lg border border-gray-200 bg-white p-4 text-gray-800">
        <span className="font-semibold">{m.period}</span>{" "}
        <time dateTime={report.period.from}>{formatInstant(report.period.from, formatLocale)}</time>
        {" → "}
        <time dateTime={report.period.to}>{formatInstant(report.period.to, formatLocale)}</time>
        {m.periodNote}
      </p>

      <MetricSection
        id="events-per-day"
        title={m.eventsPerDay.title}
        question={m.eventsPerDay.question}
        empty={metrics.events_per_day.length === 0}
      >
        <table className={tableClass}>
          <caption className="sr-only">{m.eventsPerDay.caption}</caption>
          <thead className={headClass}>
            <tr>
              <th scope="col" className={cellClass}>{m.day}</th>
              <th scope="col" className={cellClass}>{m.eventType}</th>
              <th scope="col" className={cellClass}>{m.events}</th>
              <th scope="col" className={cellClass}>{m.eventsPerDay.volume}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {metrics.events_per_day.map((row) => (
              <tr key={`${row.date}-${row.event_type}`}>
                <td className={cellClass}>{row.date}</td>
                <td className={cellClass}>{row.event_type}</td>
                <td className={cellClass}>{numberFormatter.format(row.events)}</td>
                <td className={cellClass}>
                  <progress
                    className="h-2.5 w-full appearance-none overflow-hidden rounded-full bg-orange-100 [&::-webkit-progress-bar]:rounded-full [&::-webkit-progress-bar]:bg-orange-100 [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-orange-300 [&::-moz-progress-bar]:rounded-full [&::-moz-progress-bar]:bg-orange-300"
                    value={row.events}
                    max={maxEvents}
                    aria-label={m.eventsPerDay.barAria(row.events, row.event_type, row.date)}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </MetricSection>

      <MetricSection
        id="error-rate-by-day"
        title={m.errorRateByDay.title}
        question={m.errorRateByDay.question}
        empty={metrics.error_rate_by_day.length === 0}
      >
        <table className={tableClass}>
          <caption className="sr-only">{m.errorRateByDay.caption}</caption>
          <thead className={headClass}>
            <tr>
              <th scope="col" className={cellClass}>{m.day}</th>
              <th scope="col" className={cellClass}>{m.events}</th>
              <th scope="col" className={cellClass}>{m.errors}</th>
              <th scope="col" className={cellClass}>{m.warnings}</th>
              <th scope="col" className={cellClass}>{m.errorRateByDay.errorRate}</th>
              <th scope="col" className={cellClass}>{m.problemRate}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {metrics.error_rate_by_day.map((row) => (
              <tr key={row.date}>
                <td className={cellClass}>{row.date}</td>
                <td className={cellClass}>{numberFormatter.format(row.events)}</td>
                <td className={cellClass}>{numberFormatter.format(row.errors)}</td>
                <td className={cellClass}>{numberFormatter.format(row.warnings)}</td>
                <td className={cellClass}>{percentFormatter.format(row.error_rate)}</td>
                <td className={cellClass}>{percentFormatter.format(row.problem_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </MetricSection>

      <MetricSection
        id="error-rate-by-type"
        title={m.errorRateByType.title}
        question={m.errorRateByType.question}
        empty={metrics.error_rate_by_type.length === 0}
      >
        <table className={tableClass}>
          <caption className="sr-only">{m.errorRateByType.caption}</caption>
          <thead className={headClass}>
            <tr>
              <th scope="col" className={cellClass}>{m.eventType}</th>
              <th scope="col" className={cellClass}>{m.events}</th>
              <th scope="col" className={cellClass}>{m.errors}</th>
              <th scope="col" className={cellClass}>{m.warnings}</th>
              <th scope="col" className={cellClass}>{m.problemRate}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {metrics.error_rate_by_type.map((row) => (
              <tr key={row.event_type}>
                <td className={cellClass}>{row.event_type}</td>
                <td className={cellClass}>{numberFormatter.format(row.events)}</td>
                <td className={cellClass}>{numberFormatter.format(row.errors)}</td>
                <td className={cellClass}>{numberFormatter.format(row.warnings)}</td>
                <td className={cellClass}>{percentFormatter.format(row.problem_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </MetricSection>

      <MetricSection
        id="page-load"
        title={m.pageLoad.title}
        question={m.pageLoad.question}
        empty={metrics.page_load_ms_by_route.length === 0}
      >
        <table className={tableClass}>
          <caption className="sr-only">{m.pageLoad.caption}</caption>
          <thead className={headClass}>
            <tr>
              <th scope="col" className={cellClass}>{m.day}</th>
              <th scope="col" className={cellClass}>{m.pageLoad.route}</th>
              <th scope="col" className={cellClass}>{m.pageLoad.samples}</th>
              <th scope="col" className={cellClass}>{m.pageLoad.average}</th>
              <th scope="col" className={cellClass}>{m.pageLoad.p95}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {metrics.page_load_ms_by_route.map((row) => (
              <tr key={`${row.date}-${row.route}`}>
                <td className={cellClass}>{row.date}</td>
                <td className={cellClass}>{row.route}</td>
                <td className={cellClass}>{numberFormatter.format(row.samples)}</td>
                <td className={cellClass}>{numberFormatter.format(row.avg_ms)}</td>
                <td className={cellClass}>{numberFormatter.format(row.p95_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </MetricSection>

      <MetricSection
        id="auth-failure-rate"
        title={m.authFailures.title}
        question={m.authFailures.question}
        empty={metrics.auth_failure_rate.length === 0}
      >
        <table className={tableClass}>
          <caption className="sr-only">{m.authFailures.caption}</caption>
          <thead className={headClass}>
            <tr>
              <th scope="col" className={cellClass}>{m.day}</th>
              <th scope="col" className={cellClass}>{m.authFailures.attempts}</th>
              <th scope="col" className={cellClass}>{m.authFailures.failures}</th>
              <th scope="col" className={cellClass}>{m.authFailures.failureRate}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-200">
            {metrics.auth_failure_rate.map((row) => (
              <tr key={row.date}>
                <td className={cellClass}>{row.date}</td>
                <td className={cellClass}>{numberFormatter.format(row.attempts)}</td>
                <td className={cellClass}>{numberFormatter.format(row.failures)}</td>
                <td className={cellClass}>{percentFormatter.format(row.failure_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </MetricSection>
    </div>
  );
}
