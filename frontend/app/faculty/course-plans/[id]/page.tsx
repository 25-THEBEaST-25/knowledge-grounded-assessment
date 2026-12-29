"use client";

import { use, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Loader2, X } from "lucide-react";
import { AppShell } from "../../../components/AppShell";
import { SessionBar } from "../../../components/SessionBar";
import { AttainmentCard } from "../../../components/course-plan/AttainmentCard";
import { DistributionCard, ReportsCard, StudentsCard } from "../../../components/course-plan/ClassCards";
import { MatrixCard } from "../../../components/course-plan/MatrixCard";
import { CourseOutcomesCard, ProgrammeOutcomesCard } from "../../../components/course-plan/OutcomesCard";
import { ProgrammeAttainmentCard } from "../../../components/course-plan/ProgrammeAttainmentCard";
import { QuestionsCard } from "../../../components/course-plan/QuestionsCard";
import { RuleCard } from "../../../components/course-plan/RuleCard";
import { ConfirmButton, type Save } from "../../../components/course-plan/shared";
import { TargetsCard } from "../../../components/course-plan/TargetsCard";
import { TermCard } from "../../../components/course-plan/TermCard";
import { TrendCard } from "../../../components/course-plan/TrendCard";
import { WeakOutcomesCard } from "../../../components/course-plan/WeakOutcomesCard";
import { WeightsCard } from "../../../components/course-plan/WeightsCard";
import { analytics, type Programme } from "../../../lib/analytics";
import { coursePlans, termText, type Attainment, type Plan, type ProgrammeAttainment, type Questions } from "../../../lib/coursePlans";
import { WorkflowError } from "../../../lib/workflowApi";

/** `version` counts the readings, so that the cards that read figures of their own read them again. */
interface Shown { plan: Plan; questions: Questions; attainment: Attainment; programme: ProgrammeAttainment; programmes: Programme[]; version: number }

export default function CoursePlanPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const [shown, setShown] = useState<Shown | null>(null);
  const [loadError, setLoadError] = useState("");
  const [message, setMessage] = useState<{ text: string; refused: boolean } | null>(null);

  // Changes are sent one after the other, and the plan is read again when the last one is answered. An earlier reading
  // never replaces what was chosen since.
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const waiting = useRef(0);
  const reading = useRef(0);

  const load = useCallback(async () => {
    const mine = ++reading.current;
    try {
      const [plan, questions, attainment, programme, programmes] = await Promise.all([
        coursePlans.get(id), coursePlans.questions(id), coursePlans.attainment(id), coursePlans.programmeAttainment(id), analytics.programmes()]);
      if (mine !== reading.current || waiting.current) return;
      setShown({ plan, questions, attainment, programme, programmes, version: mine });
      setLoadError("");
    } catch (e) {
      if (mine !== reading.current) return;
      if (e instanceof WorkflowError && [401, 403, 404].includes(e.status)) setShown(null); // no longer this account's to see
      setLoadError(e instanceof Error ? e.message : "Could not load the course plan.");
    }
  }, [id]);
  useEffect(() => { void load(); }, [load]);

  const save: Save = async (write, done, now) => {
    now?.();
    waiting.current++;
    setMessage(null);
    const sent = queue.current.then(write);
    queue.current = sent.catch(() => undefined);
    let refused = "";
    try {
      await sent;
    } catch (e) {
      refused = e instanceof Error ? e.message : "The change was refused.";
    }
    setMessage({ text: refused || done, refused: !!refused });
    if (--waiting.current === 0) await load(); // also after a refusal: something else may have changed the plan
    return !refused;
  };

  async function remove() {
    setMessage(null);
    try {
      await coursePlans.remove(id);
      router.push("/faculty/course-plans");
    } catch (e) {
      setMessage({ text: e instanceof Error ? e.message : "The course plan was not deleted.", refused: true });
    }
  }

  const plan = shown?.plan;
  return (
    <AppShell role="faculty" title={plan ? `${plan.subject.code} ${plan.subject.name}` : "Course plan"}
      subtitle={plan ? `${termText(plan)}. Course plan: outcomes, the questions that assess them, and attainment.` : ""}
      action={<Link href="/faculty/course-plans" className="text-sm font-medium text-indigo-700 hover:underline">← All course plans</Link>}>
      <SessionBar role="faculty" />
      {loadError && <p role="alert" className="mb-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">{loadError}</p>}
      {!shown && !loadError && <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading the course plan…</p>}

      {shown && plan && (
        <div className="pb-20">
          <AttainmentCard attainment={shown.attainment} />
          <ProgrammeAttainmentCard plan={plan} attainment={shown.programme} save={save}
            show={(po_method) => setShown((s) => s && { ...s, plan: { ...s.plan, po_method } })} />
          <WeakOutcomesCard planId={plan.id} version={shown.version} />
          <TermCard plan={plan} programmes={shown.programmes} save={save} />
          <CourseOutcomesCard plan={plan} save={save} />
          <QuestionsCard plan={plan} questions={shown.questions} save={save} show={(questions) => setShown((s) => s && { ...s, questions })} />
          <div id="rule"><RuleCard plan={plan} save={save} /></div>
          <div id="weights"><WeightsCard plan={plan} attainment={shown.attainment} save={save} /></div>
          <div id="targets"><TargetsCard plan={plan} save={save} /></div>
          <ProgrammeOutcomesCard plan={plan} save={save} />
          <MatrixCard plan={plan} save={save} show={(mappings) => setShown((s) => s && { ...s, plan: { ...s.plan, mappings } })} />
          <TrendCard planId={plan.id} version={shown.version} />
          <DistributionCard planId={plan.id} version={shown.version} assessments={shown.questions.assessments} />
          <StudentsCard planId={plan.id} version={shown.version} />
          <ReportsCard planId={plan.id} />
          <ConfirmButton label="Delete this course plan" title={`Delete the course plan for ${plan.subject.code}?`} confirm="Delete the plan"
            onConfirm={() => void remove()}>
            <p>Its outcomes, matrix, attainment rule, weights, target levels and the mapping of its questions are deleted. This cannot be undone.</p>
            <p>Assessments, marks and results do not change.</p>
          </ConfirmButton>
        </div>
      )}

      {/* Beside whatever was changed, on a page this long; always there, so that screen readers announce it. */}
      <div className="pointer-events-none fixed inset-x-4 bottom-4 z-30 flex justify-center md:left-72">
        <div role={message?.refused ? "alert" : "status"}>
          {message && (
            <p className={`pointer-events-auto flex items-start gap-3 rounded-lg border p-3 text-sm shadow-lg ${
              message.refused ? "border-rose-300 bg-rose-50 text-rose-800" : "border-emerald-300 bg-emerald-50 text-emerald-900"}`}>
              {message.text}
              <button type="button" aria-label="Dismiss this message" onClick={() => setMessage(null)}><X size={16} /></button>
            </p>
          )}
        </div>
      </div>
    </AppShell>
  );
}
