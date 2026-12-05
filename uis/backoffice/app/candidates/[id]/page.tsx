import { notFound } from "next/navigation";

import CandidateDetailManager from "@/components/candidate-detail-manager";
import PageLoadError from "@/components/page-load-error";
import T from "@/components/t";
import { fetchCandidateById, fetchCandidateNotes } from "@/services/api";
import type { Candidate, CandidateNote } from "@/types/models";

export const dynamic = "force-dynamic";

interface CandidateDetailPageProps {
  params: Promise<{ id?: string | string[] }>;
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

function buildBackHref(
  q?: string | string[],
  status?: string | string[],
  stage?: string | string[],
): string {
  const params = new URLSearchParams();
  const query = getSingleValue(q)?.trim();
  const statusValue = getSingleValue(status);
  const stageValue = getSingleValue(stage);

  if (query) {
    params.set("q", query);
  }

  if (statusValue) {
    params.set("status", statusValue);
  }

  if (stageValue) {
    params.set("stage", stageValue);
  }

  const queryString = params.toString();
  return queryString ? `/?${queryString}` : "/";
}

export default async function CandidateDetailPage({
  params,
  searchParams,
}: CandidateDetailPageProps) {
  const { id } = await params;
  const resolvedSearchParams = await searchParams;
  const candidateId = Array.isArray(id) ? id[0] : id;

  if (!candidateId) {
    notFound();
  }

  let candidate: Candidate | null;
  try {
    candidate = await fetchCandidateById(candidateId);
  } catch {
    return (
      <PageLoadError
        title={<T k="candidates.detailLoadErrorTitle" />}
        message={<T k="candidates.detailLoadErrorMessage" />}
        exitHref="/"
        exitLabel={<T k="candidates.backToList" />}
      />
    );
  }

  if (!candidate) {
    notFound();
  }

  let notes: CandidateNote[];
  try {
    notes = await fetchCandidateNotes(candidateId);
  } catch {
    return (
      <PageLoadError
        title={<T k="candidates.notesLoadErrorTitle" />}
        message={<T k="candidates.notesLoadErrorMessage" />}
        exitHref="/"
        exitLabel={<T k="candidates.backToList" />}
      />
    );
  }

  const backHref = buildBackHref(
    resolvedSearchParams.q,
    resolvedSearchParams.status,
    resolvedSearchParams.stage,
  );

  return <CandidateDetailManager candidate={candidate} notes={notes} backHref={backHref} />;
}
