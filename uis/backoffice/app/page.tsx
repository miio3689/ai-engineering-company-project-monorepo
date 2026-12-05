import Link from "next/link";

import CandidateListFilters from "@/components/candidate-list-filters";
import CandidateResults from "@/components/candidate-results";
import CreateCandidateForm from "@/components/create-candidate-form";
import PageLoadError from "@/components/page-load-error";
import T from "@/components/t";
import { fetchCandidates } from "@/services/api";
import type { Candidate, CandidateStage, CandidateStatus } from "@/types/models";

export const dynamic = "force-dynamic";

const VALID_STATUSES: CandidateStatus[] = ["received", "in_progress", "selected", "discarded"];
const VALID_STAGES: CandidateStage[] = [
  "pending",
  "review",
  "personal_interview",
  "technical_interview",
  "offer_presented",
];

interface CandidatesPageProps {
  searchParams: Promise<{
    q?: string | string[];
    status?: string | string[];
    stage?: string | string[];
  }>;
}

function getSingleValue(value?: string | string[]): string | undefined {
  if (!value) {
    return undefined;
  }

  return Array.isArray(value) ? value[0] : value;
}

function parseStatus(value?: string): CandidateStatus | undefined {
  if (!value) {
    return undefined;
  }

  return VALID_STATUSES.includes(value as CandidateStatus)
    ? (value as CandidateStatus)
    : undefined;
}

function parseStage(value?: string): CandidateStage | undefined {
  if (!value) {
    return undefined;
  }

  return VALID_STAGES.includes(value as CandidateStage)
    ? (value as CandidateStage)
    : undefined;
}

function matchesSearch(candidate: Candidate, query: string): boolean {
  if (!query) {
    return true;
  }

  const normalizedQuery = query.toLocaleLowerCase();
  return (
    candidate.name.toLocaleLowerCase().includes(normalizedQuery)
    || candidate.email.toLocaleLowerCase().includes(normalizedQuery)
  );
}

function buildCurrentQuery(
  searchQuery: string,
  status: CandidateStatus | undefined,
  stage: CandidateStage | undefined,
): string {
  const params = new URLSearchParams();

  if (searchQuery) {
    params.set("q", searchQuery);
  }

  if (status) {
    params.set("status", status);
  }

  if (stage) {
    params.set("stage", stage);
  }

  const query = params.toString();
  return query ? `?${query}` : "";
}

export default async function CandidatesPage({ searchParams }: CandidatesPageProps) {
  const resolvedSearchParams = await searchParams;
  const rawQuery = getSingleValue(resolvedSearchParams.q) ?? "";
  const searchQuery = rawQuery.trim();
  const statusFilter = parseStatus(getSingleValue(resolvedSearchParams.status));
  const stageFilter = parseStage(getSingleValue(resolvedSearchParams.stage));

  let candidates: Candidate[];
  try {
    candidates = await fetchCandidates();
  } catch {
    return (
      <PageLoadError
        title={<T k="candidates.loadErrorTitle" />}
        message={<T k="candidates.loadErrorMessage" />}
        exitHref="/incidents"
        exitLabel={<T k="candidates.loadErrorExit" />}
      />
    );
  }
  const filteredCandidates = candidates.filter((candidate) => {
    const matchesStatus = !statusFilter || candidate.status === statusFilter;
    const matchesStage = !stageFilter || candidate.stage === stageFilter;
    const matchesQuery = matchesSearch(candidate, searchQuery);

    return matchesStatus && matchesStage && matchesQuery;
  });
  const currentQuery = buildCurrentQuery(searchQuery, statusFilter, stageFilter);

  return (
    <main className="page-shell">
      <header className="page-header">
        <p className="page-eyebrow"><T k="candidates.eyebrow" /></p>
        <h1 className="page-title"><T k="candidates.listTitle" /></h1>
        <p className="page-subtitle"><T k="candidates.listSubtitle" /></p>
        <Link className="candidate-link" href="/incidents">
          <T k="candidates.incidentAnalysisLink" />
        </Link>
        <Link className="candidate-link" href="/suppliers">
          <T k="candidates.supplierDirectoryLink" />
        </Link>
      </header>

      <CandidateListFilters
        searchQuery={searchQuery}
        statusFilter={statusFilter}
        stageFilter={stageFilter}
        totalCandidates={candidates.length}
        shownCandidates={filteredCandidates.length}
      />

      <CreateCandidateForm />

      <CandidateResults candidates={filteredCandidates} currentQuery={currentQuery} />
    </main>
  );
}
