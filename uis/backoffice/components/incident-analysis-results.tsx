"use client";

import { useLanguage } from "@/components/language-provider";
import type { IncidentAnalysisResponse } from "@/types/incident-analysis";

interface BreakdownTableProps {
  title: string;
  rows: Record<string, { count: number; percentage: number }>;
}

function BreakdownTable({ title, rows }: BreakdownTableProps) {
  return (
    <section className="incident-card incident-breakdown">
      <h2>{title}</h2>
      <ul>
        {Object.entries(rows ?? {}).map(([label, values]) => (
          <li key={label}>
            <span>{label.replaceAll("_", " ")}</span>
            <strong>{values?.count ?? 0}</strong>
            <span className="incident-percentage">{(values?.percentage ?? 0).toFixed(1)}%</span>
            <span className="incident-bar-track" aria-hidden="true">
              <span className="incident-bar" style={{ width: `${values?.percentage ?? 0}%` }} />
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function AnalysisResults({ analysis }: { analysis: IncidentAnalysisResponse }) {
  const { t } = useLanguage();
  const m = t.incidents.analysis;
  const invalidRecords = analysis.invalid_records ?? 0;
  const satisfactionAverage = analysis.satisfaction?.average ?? null;

  return (
    <div className="incident-results" aria-live="polite">
      <section className="incident-metrics" aria-label={m.summaryTitle}>
        <article className="incident-card incident-metric">
          <span>{m.totalIncidents}</span>
          <strong>{analysis.total_records ?? 0}</strong>
        </article>
        <article className="incident-card incident-metric incident-metric-good">
          <span>{m.validRecords}</span>
          <strong>{analysis.valid_records ?? 0}</strong>
        </article>
        <article className="incident-card incident-metric incident-metric-warning">
          <span>{m.invalidRecords}</span>
          <strong>{invalidRecords}</strong>
        </article>
      </section>

      {invalidRecords > 0 && (
        <section className="incident-card incident-invalid" aria-label={m.invalidRecords}>
          <h2>{m.needsReview}</h2>
          <p>
            {m.invalidFoundBefore}<strong>{invalidRecords}</strong>{m.invalidFoundAfter}
          </p>
          <ul>
            {Object.entries(analysis.invalid_by_rule ?? {}).map(([rule, count]) => (
              <li key={rule}>
                <span>{m.rules[rule] ?? rule.replaceAll("_", " ")}</span>
                <strong>{count}</strong>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="incident-breakdown-grid">
        <BreakdownTable title={m.byCategory} rows={analysis.category_counts ?? {}} />
        <BreakdownTable title={m.byStatus} rows={analysis.status_counts ?? {}} />
      </div>

      <section className="incident-card incident-satisfaction">
        <div className="incident-section-heading">
          <div>
            <h2>{m.satisfactionTitle}</h2>
            <p>{m.closedResponses(analysis.satisfaction?.scored_cases ?? 0)}</p>
          </div>
          <strong className="incident-average">
            {satisfactionAverage === null
              ? "—"
              : `${satisfactionAverage.toFixed(2)} / 5`}
          </strong>
        </div>
        <ul>
          {Object.entries(analysis.satisfaction?.counts ?? {}).map(([score, count]) => (
            <li key={score}>
              <span className="incident-score">{score}</span>
              <span>{m.satisfaction[score] ?? m.score(score)}</span>
              <strong>{count}</strong>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
