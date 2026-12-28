"use client";

import Link from "next/link";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { TermForm } from "../TermForm";
import type { Programme } from "../../lib/analytics";
import { coursePlans, termText, type Plan } from "../../lib/coursePlans";
import { counted } from "../../lib/words";
import { input, small, type Save } from "./shared";

/** When the course is taught and which programme it belongs to. The term decides which assessments the plan covers. */
export function TermCard({ plan, programmes, save }: { plan: Plan; programmes: Programme[]; save: Save }) {
  return (
    <Card className="mb-6">
      <CardHeader title="Term and programme" subtitle="For a subject you teach again, make a plan for each term. Then the results of two years never mix." />
      <CardBody className="space-y-5">
        <TermForm key={JSON.stringify([plan.academic_year, plan.semester])} term={plan} label="Term of this plan"
          onSave={(term) => save(() => coursePlans.setTerm(plan.id, term), `The term is now: ${termText(term)}.`)} />
        {plan.left_out.length > 0 && (
          <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
            <p className="font-medium">{counted(plan.left_out.length, "assessment")} in {plan.subject.code} not in this plan, because the term is another:</p>
            <ul aria-label="Assessments of another term" className="mt-1 divide-y divide-amber-200">
              {plan.left_out.map((a) => (
                <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <span className="min-w-0 break-words"><Link href={`/faculty/workflow/${a.id}`} className="font-medium underline">{a.title}</Link>: {termText(a)}</span>
                  <button type="button" className={small} aria-label={`Give ${a.title} the term of this plan`}
                    onClick={() => void save(() => coursePlans.setAssessmentTerm(a.id, { academic_year: plan.academic_year, semester: plan.semester }),
                      `${a.title} now has the term of this plan: ${termText(plan)}.`)}>Move to this term</button>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="border-t border-slate-100 pt-4">
          <label className="block max-w-xl text-sm font-medium text-slate-700">Programme of this plan
            <select className={input} value={plan.programme_id ?? ""} disabled={programmes.length === 0}
              onChange={(e) => {
                const chosen = programmes.find((p) => p.id === e.target.value);
                void save(() => coursePlans.setProgramme(plan.id, chosen?.id ?? null), chosen ? `This plan is part of ${chosen.name}.` : "This plan is in no programme.");
              }}>
              <option value="">No programme</option>
              {programmes.map((p) => <option key={p.id} value={p.id}>{p.name}, {p.department}, {p.institution}</option>)}
            </select>
          </label>
          <p className="mt-1 text-xs text-slate-500">
            {programmes.length === 0 ? "You have no programme yet. Add it" : "Programmes are added and changed"} on the{" "}
            <Link href="/faculty/analytics" className="font-medium text-indigo-700 underline">Analytics</Link> page, which shows your courses of a programme together.
          </p>
        </div>
      </CardBody>
    </Card>
  );
}
