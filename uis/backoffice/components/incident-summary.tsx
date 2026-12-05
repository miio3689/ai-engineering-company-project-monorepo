"use client";

import { useLanguage } from "@/components/language-provider";
import { useIncidentSummary } from "@/hooks/use-incidents";
import {
  getIncidentOptionLabel,
  INCIDENT_BRANCHES,
  INCIDENT_CATEGORIES,
  INCIDENT_ORIGINS,
  INCIDENT_STATUSES,
} from "@/types/incident";

function Breakdown<T extends string>({
  title,
  options,
  counts,
}: {
  title: string;
  options: readonly { value: T; label: string }[];
  counts: Readonly<Record<T, number>>;
}) {
  const { localize } = useLanguage();
  return (
    <section className="min-w-0 rounded-xl border border-gray-200 bg-white p-4 sm:p-5">
      <h3 className="mb-3 text-lg font-bold">{title}</h3>
      <ul className="grid gap-2">
        {options.map(({ value }) => (
          <li
            key={value}
            className="flex min-h-10 items-center justify-between gap-3 border-b border-gray-100 py-2 last:border-0"
          >
            <span className="break-words">{localize(getIncidentOptionLabel(options, value))}</span>
            <strong className="shrink-0 tabular-nums">{counts[value]}</strong>
          </li>
        ))}
      </ul>
    </section>
  );
}

function BreakdownSkeleton({ rowCount }: { rowCount: number }) {
  return (
    <section
      aria-hidden="true"
      className="min-w-0 rounded-xl border border-gray-200 bg-white p-4 sm:p-5"
    >
      <div className="mb-3 h-7 w-2/5 rounded bg-gray-200" />
      <ul className="grid gap-2">
        {Array.from({ length: rowCount }, (_, index) => (
          <li
            key={index}
            className="flex min-h-10 items-center justify-between gap-3 border-b border-gray-100 py-2 last:border-0"
          >
            <span className="h-6 w-2/3 rounded bg-gray-200" />
            <span className="h-6 w-6 shrink-0 rounded bg-gray-200" />
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function IncidentSummary() {
  const { summary, loading, error, retry } = useIncidentSummary();
  const { t, localize } = useLanguage();
  const m = t.incidents.summary;

  return (
    <section
      className="grid min-w-0 gap-4"
      aria-labelledby="incident-summary-title"
      aria-busy={loading}
    >
      <header className="rounded-2xl border border-orange-200 bg-orange-50 p-5 sm:p-7">
        <h2 id="incident-summary-title" className="text-xl font-bold">
          {m.title}
        </h2>
        <p className="mt-2 text-gray-700">
          {m.intro}
        </p>
      </header>

      {loading && (
        <>
          <p role="status" className="sr-only">{m.loading}</p>
          <article
            aria-hidden="true"
            className="rounded-2xl border border-orange-300 bg-white p-5 shadow-sm"
          >
            <div className="h-5 w-1/4 rounded bg-gray-200" />
            <div className="mt-1 h-10 w-20 rounded bg-gray-200" />
          </article>
          <div
            aria-hidden="true"
            className="grid min-w-0 gap-4 md:grid-cols-2"
          >
            <BreakdownSkeleton rowCount={INCIDENT_STATUSES.length} />
            <BreakdownSkeleton rowCount={INCIDENT_CATEGORIES.length} />
            <BreakdownSkeleton rowCount={INCIDENT_ORIGINS.length} />
            <BreakdownSkeleton rowCount={INCIDENT_BRANCHES.length} />
          </div>
        </>
      )}

      {!loading && error && (
        <div role="alert" className="rounded-xl border border-red-300 bg-red-50 p-4 text-red-900">
          <p>{localize(error)}</p>
          <button
            type="button"
            onClick={retry}
            className="mt-3 min-h-11 rounded-lg border border-red-700 px-4 font-semibold underline focus-visible:outline-2 focus-visible:outline-offset-2"
          >
            {t.incidents.retry}
          </button>
        </div>
      )}

      {!loading && summary && (
        <>
          <article className="rounded-2xl border border-orange-300 bg-white p-5 shadow-sm">
            <p className="text-sm font-semibold text-orange-800">{m.total}</p>
            <strong className="mt-1 block text-4xl tabular-nums">{summary.total}</strong>
          </article>
          <div className="grid min-w-0 gap-4 md:grid-cols-2">
            <Breakdown
              title={m.byStatus}
              options={INCIDENT_STATUSES}
              counts={summary.by_status}
            />
            <Breakdown
              title={m.byCategory}
              options={INCIDENT_CATEGORIES}
              counts={summary.by_category}
            />
            <Breakdown
              title={m.byOrigin}
              options={INCIDENT_ORIGINS}
              counts={summary.by_origin}
            />
            <Breakdown
              title={m.byBranch}
              options={INCIDENT_BRANCHES}
              counts={summary.by_branch}
            />
          </div>
        </>
      )}
    </section>
  );
}
