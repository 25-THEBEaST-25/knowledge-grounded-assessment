"use client";

import { useCallback, useState } from "react";
import { AppShell } from "../../components/AppShell";
import { SessionBar } from "../../components/SessionBar";
import { ComparisonCard } from "../../components/analytics/ComparisonCard";
import { ProgrammeCard } from "../../components/analytics/ProgrammeCard";
import { input } from "../../components/course-plan/shared";
import { Card, CardBody } from "../../components/ui/Card";
import { LoadState } from "../../components/ui/LoadState";
import { analytics, type TermFilter } from "../../lib/analytics";
import { useLoaded } from "../../lib/useLoaded";

const EVERYTHING: TermFilter = { academic_year: "", semester: "" };
const PARTS: [keyof TermFilter, string, string][] = [["academic_year", "Academic year", "All years"], ["semester", "Semester", "All semesters"]];

/** The account's own course plans together: by programme, and side by side. */
export default function Analytics() {
  const [filter, setFilter] = useState(EVERYTHING);
  const [page, setPage] = useState(1);
  const compared = useLoaded(useCallback(() => analytics.compare(filter, page), [filter, page]));
  const programmes = useLoaded(analytics.programmes);
  const terms = compared.data?.terms ?? [];

  return (
    <AppShell role="faculty" title="Analytics" subtitle="Your own courses together, calculated from published results each time you open this page. Nobody else sees them, and you do not see those of other faculty members.">
      <SessionBar role="faculty" />
      {(terms.length > 0 || filter !== EVERYTHING) && (
        <Card className="mb-6">
          <CardBody>
            <form aria-label="Filters" className="grid gap-3 sm:grid-cols-2 sm:gap-6 lg:max-w-2xl" onSubmit={(e) => e.preventDefault()}>
              {PARTS.map(([part, name, all]) => (
                <label key={part} className="text-sm font-medium text-slate-700">{name}
                  <select className={input} value={filter[part]} onChange={(e) => { setFilter({ ...filter, [part]: e.target.value }); setPage(1); }}>
                    <option value="">{all}</option>
                    {[...new Set(terms.map((t) => t[part]).concat(filter[part]))].filter(Boolean).map((value) => <option key={value} value={value!}>{value}</option>)}
                  </select>
                </label>
              ))}
            </form>
          </CardBody>
        </Card>
      )}
      {programmes.data ? <ProgrammeCard programmes={programmes.data} filter={filter} changed={() => { void programmes.reload(); void compared.reload(); }} />
        : <Card className="mb-6"><CardBody><LoadState what="your programmes" error={programmes.error} retry={() => void programmes.reload()} /></CardBody></Card>}
      {compared.data ? <ComparisonCard of={compared.data} filtered={!!(filter.academic_year || filter.semester)} onPage={setPage} />
        : <Card className="mb-6"><CardBody><LoadState what="your courses" error={compared.error} retry={() => void compared.reload()} /></CardBody></Card>}
    </AppShell>
  );
}
