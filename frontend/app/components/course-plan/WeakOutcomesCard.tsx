"use client";

import { useCallback } from "react";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { LoadState } from "../ui/LoadState";
import { coursePlans, type WeakOutcome, type WeakOutcomes } from "../../lib/coursePlans";
import { useLoaded } from "../../lib/useLoaded";
import { counted, percentText } from "../../lib/words";

function Shows({ of }: { of: WeakOutcome }) {
  return (
    <ul className="mt-1 list-disc space-y-0.5 pl-5 text-slate-700">
      {of.assessments.length > 0 && <li>Levels in the assessments: {of.assessments.map((a) => `${a.title}: ${a.level} (${a.reached} of ${counted(a.students, "student")})`).join("; ")}</li>}
      {of.questions.length > 0 && <li>Lowest means among its questions: {of.questions.map((q) => `${q.question} in ${q.assessment}: ${percentText(q.mean_percent)}`).join("; ")}</li>}
      {of.cos.length > 0 && <li>Levels of its COs: {of.cos.map((c) => `${c.code}: ${c.level} (strength ${c.strength})`).join("; ")}</li>}
      {of.highest_possible !== null && of.highest_possible < 3 && (
        <li>With these strengths and this method it could be at most {of.highest_possible}, if all of these COs were at level 3{of.highest_possible < of.target && ". That is below the target"}.</li>
      )}
    </ul>
  );
}

/** What is below the target levels, largest gap first. Also on the printable report. */
export function WeakOutcomesList({ of }: { of: WeakOutcomes }) {
  const { co_target_level: co, po_target_level: po, weak, judged, without_figure } = of;
  if (co === null && po === null) return <p className="text-sm text-slate-600">No target level is entered, so no outcome is judged.</p>;
  return (
    <div className="space-y-3 text-sm">
      <p className="text-slate-600">
        {co === null ? "COs have no target level and are not judged." : `Target level for COs: ${co}.`} {po === null ? "POs and PSOs have no target level and are not judged." : `Target level for POs and PSOs: ${po}.`}
      </p>
      {judged > 0 && weak.length === 0 && <p className="text-slate-800">{judged === 1 ? "The one outcome with a figure reaches its target." : `All ${judged} outcomes with a figure reach their target.`}</p>}
      {weak.length > 0 && (
        <ol aria-label="Outcomes below their target" className="divide-y divide-slate-100 border-y border-slate-100">
          {weak.map((o) => (
            <li key={o.id} className="break-inside-avoid py-3" data-testid={`weak-${o.code}`}>
              <p className="text-slate-900"><b className="font-semibold">{o.code}</b> is at {o.value}, <b className="font-semibold">{o.gap} below</b> its target of {o.target}.</p>
              <p className="whitespace-pre-line break-words text-slate-600">{o.description}</p>
              <Shows of={o} />
            </li>
          ))}
        </ol>
      )}
      {without_figure.length > 0 && <p className="text-slate-600">Not judged, because {without_figure.length === 1 ? "it has" : "they have"} no figure: {without_figure.map((o) => o.code).join(", ")}.</p>}
    </div>
  );
}

export function WeakOutcomesCard({ planId, version }: { planId: string; version: number }) {
  // eslint-disable-next-line react-hooks/exhaustive-deps -- read again with every version
  const { data, error, reload } = useLoaded(useCallback(() => coursePlans.weakOutcomes(planId), [planId, version]));
  return (
    <Card className="mb-6">
      <CardHeader title="Weak outcomes" subtitle="Outcomes below the target levels you entered, largest gap first, with what the published results show. These are figures, not causes." />
      <CardBody>
        {data ? <WeakOutcomesList of={data} /> : <LoadState what="the weak outcomes" error={error} retry={() => void reload()} />}
        {data && data.co_target_level === null && data.po_target_level === null && <p className="mt-1 text-sm"><a href="#targets" className="font-medium text-indigo-700 underline">Enter target levels</a></p>}
      </CardBody>
    </Card>
  );
}
