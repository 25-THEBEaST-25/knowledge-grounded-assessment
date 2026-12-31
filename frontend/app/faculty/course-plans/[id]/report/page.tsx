"use client";

import { use, useCallback, useState } from "react";
import Link from "next/link";
import { Printer } from "lucide-react";
import { AppShell } from "../../../../components/AppShell";
import { MARKS_TOGETHER, Reached } from "../../../../components/course-plan/ClassCards";
import { METHODS, NO_VALUE } from "../../../../components/course-plan/programmeWords";
import { primary } from "../../../../components/course-plan/shared";
import { WeakOutcomesList } from "../../../../components/course-plan/WeakOutcomesCard";
import { DistributionView } from "../../../../components/DistributionView";
import { SessionBar } from "../../../../components/SessionBar";
import { LoadState } from "../../../../components/ui/LoadState";
import { coursePlans, termText, type Attainment, type Judged, type PlanReport, type ProgrammeAttainment } from "../../../../lib/coursePlans";
import { useLoaded } from "../../../../lib/useLoaded";
import { counted, percentText } from "../../../../lib/words";

const NO_LEVEL = { rule_not_set: "Attainment rule not set", no_questions: "No question is mapped to it", no_data: "No data", weights_incomplete: "Assessment weights incomplete" };

const th = "border border-slate-300 bg-slate-50 px-2 py-1 font-medium text-slate-700";
const td = "border border-slate-300 px-2 py-1 align-top";

/** The browser repeats its head on every sheet of paper. */
function Table({ caption, head, children }: { caption: string; head: string[]; children: React.ReactNode }) {
  return (
    <div className="relative overflow-x-auto print:overflow-visible" tabIndex={0} role="region" aria-label={`Table: ${caption}, can be scrolled sideways`}>
      <table className="w-full border-collapse text-left text-sm print:text-[10px] print:[&_span]:text-[10px]">
        <caption className="sr-only">{caption}</caption>
        <thead><tr>{head.map((h, i) => <th key={i} scope="col" className={th}>{h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <section aria-label={title} className="mt-6 space-y-2"><h2 className="break-after-avoid text-base font-semibold text-slate-900">{title}</h2>{children}</section>;
}

/** Three cells, or nothing at all without a target. */
const targetHead = (target: number | null) => (target === null ? [] : ["Target", "Gap", "Reached"]);
function TargetCells({ of, target }: { of: Judged; target: number | null }) {
  if (target === null) return null;
  return <><td className={td}>{target}</td><td className={td}>{of.gap ?? "–"}</td><td className={td}>{of.met === null ? "No figure" : of.met ? "Yes" : "No"}</td></>;
}

function Facts({ of }: { of: PlanReport }) {
  const { rule, weighting, assessments, target_level } = of.attainment;
  const method = of.programme_attainment.method;
  const entered = (level: number | null) => (level === null ? "Not entered" : `${level} of 3`);
  const facts: [string, React.ReactNode][] = [
    ["Course", `${of.subject.code} ${of.subject.name}`], ["Term", termText(of)],
    ["Programme", of.programme ? `${of.programme.name}, ${of.programme.department}, ${of.programme.institution}` : "Not entered"],
    ["Attainment rule", rule ? `Target mark ${rule.target_percent}% of a CO's marks. Level 1 from ${rule.level1_percent}%, level 2 from ${rule.level2_percent}%, level 3 from ${rule.level3_percent}% of the students.` : "Not set"],
    ["Assessment weights", weighting.status === "none" ? "None: the marks of all assessments count together"
      : assessments.filter((a) => a.weight !== null).map((a) => `${a.title}: ${a.weight}`).join("; ") + (weighting.status === "incomplete" ? " (incomplete)" : "")],
    ["PO and PSO method", method ? `${METHODS[method].name}: ${METHODS[method].formula}` : "Not chosen"],
    ["Target levels", `COs: ${entered(target_level)}. POs and PSOs: ${entered(of.programme_attainment.target_level)}.`],
    ["Results", `${counted(of.attainment.results, "published result")} in ${counted(assessments.length, "assessment")}. Direct attainment only: no surveys.`],
    ["Made at", `${new Date(of.made_at).toISOString().slice(0, 16).replace("T", " ")} UTC`],
  ];
  return (
    <dl className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[11rem_minmax(0,1fr)] print:grid-cols-[9rem_minmax(0,1fr)] print:text-xs">
      {facts.map(([name, value]) => <div key={name} className="contents"><dt className="font-medium text-slate-600">{name}</dt><dd className="break-words text-slate-900">{value}</dd></div>)}
    </dl>
  );
}

function CoTables({ of }: { of: Attainment }) {
  const weighted = of.weighting.status !== "none";
  if (of.outcomes.length === 0) return <p className="text-sm text-slate-600">This plan has no COs.</p>;
  return (
    <div className="space-y-3">
      <Table caption="CO attainment" head={["CO", "Description", "Level (0-3)", weighted ? "Sum of level × weight ÷ weights" : "Students at the target mark", ...targetHead(of.target_level)]}>
        {of.outcomes.map((o) => (
          <tr key={o.id}>
            <th scope="row" className={td}>{o.code}</th>
            <td className={`${td} whitespace-pre-line break-words`}>{o.description}</td>
            <td className={td}>{o.status === "calculated" ? <b>{o.level}</b> : NO_LEVEL[o.status]}</td>
            <td className={td}>{o.status !== "calculated" ? "–" : o.students === null ? `${o.weighted?.total} ÷ ${o.weighted?.divisor}` : `${o.reached} of ${o.students} (${percentText(o.share_percent)})`}
              {!!o.weighted?.left_out.length && o.status === "calculated" && <span className="block">Without {o.weighted.left_out.join(", ")}</span>}</td>
            <TargetCells of={o} target={of.target_level} />
          </tr>
        ))}
      </Table>
      {of.assessments.some((a) => a.outcomes.length > 0) && (
        <Table caption="CO attainment in each assessment" head={["Assessment", ...(weighted ? ["Weight"] : []), "CO", "Level (0-3)", "Students at the target mark"]}>
          {of.assessments.flatMap((a) => a.outcomes.map((o) => (
            <tr key={a.id + o.id}>
              <th scope="row" className={`${td} break-words font-normal`}>{a.title}</th>
              {weighted && <td className={td}>{a.weight ?? "None"}</td>}
              <td className={td}>{o.code}</td><td className={td}>{o.status === "calculated" ? o.level : NO_LEVEL[o.status]}</td>
              <td className={td}>{o.students === null ? "–" : `${o.reached} of ${o.students} (${percentText(o.share_percent)})`}</td>
            </tr>
          )))}
        </Table>
      )}
    </div>
  );
}

function PoTable({ of }: { of: ProgrammeAttainment }) {
  if (of.outcomes.length === 0) return <p className="text-sm text-slate-600">This plan has no POs or PSOs.</p>;
  return (
    <Table caption="PO and PSO attainment" head={["PO/PSO", "Description", "Attainment (0-3)", "Level × strength of each CO", "Sum ÷ divisor", ...targetHead(of.target_level)]}>
      {of.outcomes.map((o) => (
        <tr key={o.id}>
          <th scope="row" className={td}>{o.code}</th>
          <td className={`${td} whitespace-pre-line break-words`}>{o.description}</td>
          <td className={td}>{o.status === "calculated" ? <b>{o.value}</b> : NO_VALUE[o.status]}</td>
          <td className={td}>{o.contributions.filter((c) => c.contribution !== null).map((c) => `${c.code}: ${c.level} × ${c.strength} = ${c.contribution}`).join("; ") || "–"}
            {o.left_out.length > 0 && <span className="block">Without a level: {o.left_out.join(", ")}</span>}</td>
          <td className={td}>{o.status === "calculated" ? `${o.total} ÷ ${o.divisor}` : "–"}</td>
          <TargetCells of={o} target={of.target_level} />
        </tr>
      ))}
    </Table>
  );
}

function Students({ of }: { of: NonNullable<PlanReport["students"]> }) {
  if (of.students.length === 0) return <p className="text-sm text-slate-600">No student has a published result in this plan.</p>;
  return (
    <>
      {of.weighted && <p className="text-sm text-slate-600">{MARKS_TOGETHER}</p>}
      <Table caption="Students" head={["Roll number", "Name", "Marks", "Percent", ...of.outcomes.map((o) => o.code)]}>
        {of.students.map((s) => (
          <tr key={s.roll_no}>
            <th scope="row" className={td}>{s.roll_no}</th><td className={`${td} break-words`}>{s.name || "Not given"}</td>
            <td className={td}>{s.marks === null ? "No data" : `${s.marks} of ${s.max_marks}`}</td><td className={td}>{s.percent === null ? "No data" : percentText(s.percent)}</td>
            {s.outcomes.map((o) => <td key={o.id} className={td}><Reached of={o} target={of.target_percent} /></td>)}
          </tr>
        ))}
      </Table>
    </>
  );
}

/** The figures of a course plan on paper. The browser prints it or saves it as a PDF, so names in every script come out right. */
export default function PlanReportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [names, setNames] = useState(false); // off: the server records every reading with the students in it
  const { data, error, loading, reload } = useLoaded(useCallback(() => coursePlans.report(id, names), [id, names]));
  const students = names ? data?.students : null; // gone at once when they are not wanted
  return (
    <AppShell role="faculty" title="Attainment report" tabTitle={data ? `Attainment report ${data.subject.code}` : undefined}
      action={<Link href={`/faculty/course-plans/${id}`} className="text-sm font-medium text-indigo-700 hover:underline">← Back to the course plan</Link>}>
      <style>{"@page { size: A4; margin: 14mm }"}</style>
      <div className="print:hidden">
        <SessionBar role="faculty" />
        <div className="mb-6 flex flex-wrap items-center gap-x-6 gap-y-3 rounded-2xl border border-slate-200 bg-white px-6 py-4 text-sm">
          <button type="button" disabled={!data || loading} className={`${primary} inline-flex items-center gap-2`} onClick={() => window.print()}><Printer size={16} aria-hidden="true" /> Print or save as PDF</button>
          <label className="flex items-start gap-2 text-slate-800">
            <input type="checkbox" className="mt-1" checked={names} onChange={(e) => setNames(e.target.checked)} />
            <span>Include the student list<span className="block text-xs text-slate-600">It has roll numbers, names and marks: keep it as safe as the marks themselves. That you made it is recorded.</span></span>
          </label>
        </div>
      </div>
      {!data ? <LoadState what="the report" error={error} retry={() => void reload()} /> : (
        // On paper no row is cut in two, and no head of a table stands alone at the end of a sheet.
        <article aria-label="Attainment report"
          className="rounded-2xl border border-slate-200 bg-white px-6 py-5 print:border-0 print:p-0 print:[&_tr]:break-inside-avoid print:[&_thead]:break-after-avoid print:[&_tbody>tr:first-child]:break-before-avoid">
          <Facts of={data} />
          <Section title="What is missing">
            {data.missing.length === 0 ? <p className="text-sm text-slate-600">Nothing.</p>
              : <ul className="list-disc space-y-0.5 pl-5 text-sm text-slate-800">{data.missing.map((line, i) => <li key={i} className="break-words">{line}</li>)}</ul>}
          </Section>
          <Section title="CO attainment"><CoTables of={data.attainment} /></Section>
          <Section title="PO and PSO attainment"><PoTable of={data.programme_attainment} /></Section>
          <Section title="Weak outcomes"><WeakOutcomesList of={data.weak_outcomes} /></Section>
          <Section title="Distribution of results"><DistributionView of={data.distribution} showAssessment /></Section>
          {students && <Section title="Students"><Students of={students} /></Section>}
        </article>
      )}
    </AppShell>
  );
}
