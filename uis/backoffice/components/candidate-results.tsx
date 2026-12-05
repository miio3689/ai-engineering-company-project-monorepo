"use client";

import Link from "next/link";

import { useLanguage } from "@/components/language-provider";
import { getStageLabel, getStatusLabel } from "@/lib/candidate-labels";
import type { Candidate } from "@/types/models";

interface CandidateResultsProps {
  candidates: Candidate[];
  currentQuery: string;
}

/** Resultados del listado de candidaturas (cliente para poder traducirlos). */
export default function CandidateResults({ candidates, currentQuery }: CandidateResultsProps) {
  const { t, localize } = useLanguage();
  const m = t.candidates;

  if (candidates.length === 0) {
    return (
      <section className="empty-state" aria-live="polite">
        <h2>{m.noResultsTitle}</h2>
        <p>{m.noResultsBody}</p>
      </section>
    );
  }

  return (
    <ul className="candidate-grid" aria-live="polite">
      {candidates.map((candidate) => (
        <li key={candidate.id} className="candidate-card">
          <h2 className="candidate-name">
            <Link className="candidate-link" href={`/candidates/${candidate.id}${currentQuery}`}>
              {localize(candidate.name)}
            </Link>
          </h2>
          <p><strong>{m.position}</strong> {localize(candidate.position)}</p>
          <p><strong>{m.status}</strong> {localize(getStatusLabel(candidate.status))}</p>
          <p><strong>{m.stage}</strong> {localize(getStageLabel(candidate.stage))}</p>
          <div className="candidate-actions">
            <Link
              className="link-button"
              href={`/candidates/${candidate.id}${currentQuery}#editar-candidatura`}
              aria-label={m.editAria(localize(candidate.name))}
            >
              {m.edit}
            </Link>
          </div>
        </li>
      ))}
    </ul>
  );
}
