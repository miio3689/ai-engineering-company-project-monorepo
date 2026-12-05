import Link from "next/link";

import LocalizedNav from "@/components/localized-nav";
import T from "@/components/t";
import IncidentAnalysisDashboard from "@/components/incident-analysis-dashboard";

export default function IncidentAnalysisPage() {
  return (
    <main className="incident-shell">
      <LocalizedNav className="incident-breadcrumb" labelKey="incidents.breadcrumbAria">
        <Link href="/"><T k="incidents.backToCandidates" /></Link>
        <span aria-current="page"><T k="incidents.analysisCurrent" /></span>
      </LocalizedNav>
      <IncidentAnalysisDashboard />
    </main>
  );
}
