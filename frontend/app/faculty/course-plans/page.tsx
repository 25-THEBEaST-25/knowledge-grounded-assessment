/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Loader2, Plus, Target } from "lucide-react";
import { AppShell } from "../../components/AppShell";
import { SessionBar } from "../../components/SessionBar";
import { NewTermPlan } from "../../components/course-plan/NewTermPlan";
import { Badge } from "../../components/ui/Badge";
import { Card, CardBody, CardHeader } from "../../components/ui/Card";
import { EmptyState } from "../../components/ui/EmptyState";
import { coursePlans, termText, type PlanList, type Subject, type Term } from "../../lib/coursePlans";
import { counted } from "../../lib/words";

/** The account's own course plans, and the subjects it could make one for. */
export default function CoursePlans() {
  const router = useRouter();
  const [data, setData] = useState<PlanList | null>(null);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState("");

  const load = useCallback(async () => {
    try {
      setData(await coursePlans.list());
    } catch (e) {
      setData(null);
      setError(e instanceof Error ? e.message : "Could not load your course plans.");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function create(subject: Subject, term?: Term) {
    setCreating(subject.id);
    setError("");
    try {
      router.push(`/faculty/course-plans/${(await coursePlans.create(subject.id, term)).id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The course plan was not created.");
      setCreating("");
      await load(); // e.g. it was created in another tab
    }
  }

  return (
    <AppShell role="faculty" title="Course plans" subtitle="Course outcomes, the questions that assess them, and their attainment. Only you see your plans.">
      <SessionBar role="faculty" />
      {error && <p role="alert" className="mb-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
      {data === null ? !error && (
        <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading course plans…</p>
      ) : (
        <>
          <Card className="mb-6">
            <CardHeader title="Your course plans" />
            <CardBody>
              {data.plans.length > 0 ? (
                <ul className="divide-y divide-slate-100">
                  {data.plans.map((p) => (
                    <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-4">
                      <Link href={`/faculty/course-plans/${p.id}`} className="min-w-0 break-words font-medium text-indigo-700 hover:underline">
                        {p.subject.code} {p.subject.name}
                      </Link>
                      <span className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
                        {termText(p)}<span aria-hidden="true">·</span>
                        {counted(p.outcomes, "course outcome")}
                        <Badge variant={p.rule_set ? "live" : "review"}>{p.rule_set ? "Rule set" : "Rule not set"}</Badge>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : data.subjects_without_plan.length > 0 ? (
                <EmptyState icon={Target} title="No course plans yet" description="Create one below for a subject you teach." />
              ) : (
                <EmptyState icon={Target} title="Create an assessment first"
                  description="A course plan belongs to a subject, and you do not own an assessment in any subject yet."
                  action={<Link href="/faculty/workflow" className="text-sm font-medium text-indigo-700 hover:underline">Go to assessments</Link>} />
              )}
            </CardBody>
          </Card>

          {data.plans.length > 0 && <NewTermPlan plans={data.plans} busy={!!creating} onCreate={(subject, term) => void create(subject, term)} />}

          {data.subjects_without_plan.length > 0 && (
            <Card>
              <CardHeader title="Subjects without a course plan" subtitle="Subjects in which you own an assessment. A new plan is for your assessments in it without a term; you can give it a term afterwards." />
              <CardBody>
                <ul className="divide-y divide-slate-100">
                  {data.subjects_without_plan.map((s) => (
                    <li key={s.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
                      <span className="min-w-0 break-words font-medium text-slate-800">{s.code} {s.name}</span>
                      <button type="button" disabled={!!creating} aria-label={`Create a course plan for ${s.code}`} onClick={() => void create(s)}
                        className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
                        {creating === s.id ? <Loader2 size={16} className="animate-spin" /> : <Plus size={16} />} Create a course plan
                      </button>
                    </li>
                  ))}
                </ul>
              </CardBody>
            </Card>
          )}
        </>
      )}
    </AppShell>
  );
}
