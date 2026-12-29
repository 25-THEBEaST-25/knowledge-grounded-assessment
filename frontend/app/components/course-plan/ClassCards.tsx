"use client";

import { useCallback, useState } from "react";
import Link from "next/link";
import { Download, Printer } from "lucide-react";
import { coursePlans, type PlanAssessment, type Report, type StudentRow, type StudentSort } from "../../lib/coursePlans";
import { useLoaded } from "../../lib/useLoaded";
import { counted, percentText } from "../../lib/words";
import { DistributionView } from "../DistributionView";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { LoadState } from "../ui/LoadState";
import { Pages } from "../ui/Pages";
import { input, small } from "./shared";

/** `version` changes when the plan was read again: these figures are then read again too. */
interface Props { planId: string; version: number }

export function DistributionCard({ planId, version, assessments }: Props & { assessments: PlanAssessment[] }) {
  const [chosen, setChosen] = useState("");
  const of = assessments.some((a) => a.id === chosen) ? chosen : ""; // it may have left the plan
  // eslint-disable-next-line react-hooks/exhaustive-deps -- read again with every version
  const read = useCallback(() => (of ? coursePlans.assessmentDistribution(of) : coursePlans.distribution(planId)), [of, planId, version]);
  const { data, error, reload } = useLoaded(read);
  return (
    <Card className="mb-6">
      <CardHeader title="Distribution of results" subtitle="Published results of current answer sheets, in percent of the marks. In the whole plan, a student counts once for each assessment." />
      <CardBody className="space-y-4">
        <label className="block max-w-sm text-sm font-medium text-slate-700">Show the results of
          <select className={input} value={of} onChange={(e) => setChosen(e.target.value)}>
            <option value="">The whole plan</option>
            {assessments.map((a) => <option key={a.id} value={a.id}>{a.title}</option>)}
          </select>
        </label>
        {data ? <DistributionView of={data} showAssessment={!of} /> : <LoadState what="the distribution" error={error} retry={() => void reload()} />}
      </CardBody>
    </Card>
  );
}

const SORTS: [string, StudentSort, "asc" | "desc"][] = [
  ["Roll number", "roll_no", "asc"], ["Name", "name", "asc"], ["Highest percentage first", "percent", "desc"], ["Lowest percentage first", "percent", "asc"]];

/** The marks of a student for a CO, all assessments together. */
export function Reached({ of, target }: { of: StudentRow["outcomes"][number]; target: number | null }) {
  if (of.undecided) return <span className="text-slate-600">Marks not decided</span>;
  if (of.percent === null) return <span className="text-slate-500">No data</span>;
  return <>{percentText(of.percent, target)} <span className="block text-xs text-slate-600">{target === null ? "Rule not set" : of.reached ? "Reached" : "Not reached"}</span></>;
}

export const MARKS_TOGETHER = "This plan has assessment weights. A student's marks for a CO are of all assessments together here, while the CO levels come from each assessment by itself.";

export function StudentsCard({ planId, version }: Props) {
  const [sort, setSort] = useState(0);
  const [page, setPage] = useState(1);
  const [, by, order] = SORTS[sort];
  // eslint-disable-next-line react-hooks/exhaustive-deps -- read again with every version
  const read = useCallback(() => coursePlans.students(planId, by, order, page), [planId, by, order, page, version]);
  const { data, error, reload } = useLoaded(read);
  return (
    <Card className="mb-6">
      <CardHeader title="Students" subtitle="Everybody with a published result in this plan: all their marks in it together, and whether they reached the target of each CO." />
      <CardBody className="space-y-4">
        {!data ? <LoadState what="the students" error={error} retry={() => void reload()} /> : data.total === 0 ? (
          <p className="text-sm text-slate-600">No data: no student has a published result in this plan yet.</p>
        ) : (
          <>
            <label className="block max-w-xs text-sm font-medium text-slate-700">Sort by
              <select className={input} value={sort} onChange={(e) => { setSort(Number(e.target.value)); setPage(1); }}>
                {SORTS.map(([name], i) => <option key={name} value={i}>{name}</option>)}
              </select>
            </label>
            {data.unpublished > 0 && <p className="text-sm text-slate-600">{counted(data.unpublished, "answer sheet")} without a published result {data.unpublished === 1 ? "is" : "are"} not counted.</p>}
            {data.weighted && <p className="text-sm text-slate-600">{MARKS_TOGETHER}</p>}
            <div className="relative overflow-x-auto pb-1" tabIndex={0} role="region" aria-label="Table of students, can be scrolled sideways">
              <table className="w-full text-left text-sm">
                <caption className="sr-only">Students of this plan</caption>
                <thead className="border-b border-slate-200 text-xs text-slate-500"><tr>
                  {["Roll number", "Name", "Percent", ...data.outcomes.map((o) => o.code)].map((h, i) => <th key={i} scope="col" className="whitespace-nowrap py-2 pr-4 font-medium">{h}</th>)}
                </tr></thead>
                <tbody className="divide-y divide-slate-100">
                  {data.rows.map((s) => (
                    <tr key={s.roll_no} className="align-top">
                      <th scope="row" className="py-2 pr-4 font-medium text-slate-900">{s.roll_no}</th>
                      <td className="min-w-32 break-words py-2 pr-4 text-slate-700">{s.name || "Not given"}</td>
                      <td className="whitespace-nowrap py-2 pr-4 tabular-nums">{s.percent === null ? "No data" : percentText(s.percent)}
                        <span className="block text-xs text-slate-500">{s.marks !== null && `${s.marks} of ${s.max_marks}, `}{counted(s.results, "result")}</span></td>
                      {s.outcomes.map((o) => <td key={o.id} className="whitespace-nowrap py-2 pr-4 tabular-nums"><Reached of={o} target={data.target_percent} /></td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pages page={data.page} size={data.page_size} total={data.total} onPage={setPage} what="students" />
          </>
        )}
      </CardBody>
    </Card>
  );
}

const REPORTS: [Report, string, string][] = [
  ["co-attainment", "CO attainment", "Every CO with its level and counts, for the plan and each assessment."],
  ["po-attainment", "PO and PSO attainment", "Every figure with the COs, levels and strengths it is from."],
  ["student-performance", "Student performance", "Roll numbers, names and marks: keep this file as safe as the marks themselves."],
];

export function ReportsCard({ planId }: { planId: string }) {
  const [message, setMessage] = useState<{ text: string; refused: boolean } | null>(null);
  const [busy, setBusy] = useState<Report | "">("");
  async function download(report: Report, name: string) {
    setBusy(report);
    setMessage(null);
    try {
      await coursePlans.download(planId, report);
      setMessage({ text: `The report "${name}" was downloaded.`, refused: false });
    } catch (e) {
      setMessage({ text: e instanceof Error ? e.message : "The report was not downloaded.", refused: true });
    }
    setBusy("");
  }
  return (
    <Card className="mb-6">
      <CardHeader title="Reports" subtitle="CSV files for a spreadsheet. Each says which rule, weights, targets and method were used, how many results it is from, and what is missing. Every download is recorded." />
      <CardBody>
        <ul className="divide-y divide-slate-100">
          {REPORTS.map(([report, name, what]) => (
            <li key={report} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
              <span className="min-w-0 flex-1 basis-60"><b className="font-medium text-slate-900">{name}</b><span className="block text-slate-600">{what}</span></span>
              <button type="button" disabled={!!busy} className={`${small} inline-flex items-center gap-1.5`} aria-label={`Download ${name}`} onClick={() => void download(report, name)}>
                <Download size={14} aria-hidden="true" /> Download CSV
              </button>
            </li>
          ))}
          <li className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
            <span className="min-w-0 flex-1 basis-60"><b className="font-medium text-slate-900">Printable report</b>
              <span className="block text-slate-600">All figures on one page, to print or to save as a PDF. It names students only if you choose so there.</span></span>
            <Link href={`/faculty/course-plans/${planId}/report`} className={`${small} inline-flex items-center gap-1.5`}><Printer size={14} aria-hidden="true" /> Open the printable report</Link>
          </li>
        </ul>
        <p role={message?.refused ? "alert" : "status"} className={`text-sm ${message?.refused ? "text-rose-700" : "text-emerald-800"}`}>{message?.text}</p>
      </CardBody>
    </Card>
  );
}
