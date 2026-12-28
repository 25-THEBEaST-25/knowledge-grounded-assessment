"use client";

import { useState } from "react";
import type { PlanRow, Subject, Term } from "../../lib/coursePlans";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { input, primary } from "./shared";

/** A second plan for a subject that already has one: it is taught again in another term. */
export function NewTermPlan({ plans, busy, onCreate }: { plans: PlanRow[]; busy: boolean; onCreate: (subject: Subject, term: Term) => void }) {
  const subjects = [...new Map(plans.map((p) => [p.subject.id, p.subject])).values()];
  const [subject, setSubject] = useState(subjects[0].id);
  const [year, setYear] = useState("");
  const [semester, setSemester] = useState("");
  return (
    <Card className="mb-6">
      <CardHeader title="A plan for another term" subtitle="When you teach a subject again. The new plan starts empty and covers the assessments with the same term." />
      <CardBody>
        <form aria-label="A plan for another term" autoComplete="off" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_minmax(0,1fr)_auto] lg:items-end"
          onSubmit={(e) => {
            e.preventDefault();
            onCreate(subjects.find((s) => s.id === subject) ?? subjects[0], { academic_year: year.trim() || null, semester: semester.trim() || null });
          }}>
          <label className="text-sm font-medium text-slate-700">Subject
            <select className={`${input} h-10`} value={subject} onChange={(e) => setSubject(e.target.value)}>
              {subjects.map((s) => <option key={s.id} value={s.id}>{s.code} {s.name}</option>)}
            </select>
          </label>
          <label className="text-sm font-medium text-slate-700">Academic year
            <input className={`${input} h-10`} maxLength={30} value={year} onChange={(e) => setYear(e.target.value)} />
          </label>
          <label className="text-sm font-medium text-slate-700">Semester
            <input className={`${input} h-10`} maxLength={30} value={semester} onChange={(e) => setSemester(e.target.value)} />
          </label>
          <button type="submit" className={`${primary} h-10 justify-self-start`} disabled={busy || !(year.trim() || semester.trim())}>Create plan</button>
        </form>
      </CardBody>
    </Card>
  );
}
