"use client";

import { useState } from "react";
import { Badge } from "../ui/Badge";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { coursePlans, type Attainment, type Plan } from "../../lib/coursePlans";
import { ConfirmButton, input, primary, type Save } from "./shared";

const STATE = { none: ["No weights", "neutral"], incomplete: ["Incomplete", "review"], complete: ["Weights set", "live"] } as const;

function WeightsForm({ plan, attainment, save }: { plan: Plan; attainment: Attainment; save: Save }) {
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const { assessments } = attainment;
  const shown = (id: string) => draft[id] ?? plan.weights[id]?.toString() ?? "";
  return (
    <form aria-label="Assessment weights" autoComplete="off" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      const weights = Object.fromEntries(assessments.map((a) => [a.id, shown(a.id) === "" ? null : Number(shown(a.id))]));
      await save(() => coursePlans.setWeights(plan.id, weights), "The weights were saved.");
      setBusy(false);
    }}>
      <ul className="divide-y divide-slate-100">
        {assessments.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-3 text-sm">
            <label htmlFor={`weight-${a.id}`} className="min-w-0 flex-1 basis-48 break-words font-medium text-slate-900">Weight of {a.title}
              {a.outcomes.length === 0 && <span className="block text-xs font-normal text-slate-500">None of its questions is mapped to a CO, so it needs no weight now.</span>}
            </label>
            <input id={`weight-${a.id}`} type="number" min="0" max="100" step="any" autoComplete="off" className={`${input} max-w-32`}
              value={shown(a.id)} onChange={(e) => setDraft({ ...draft, [a.id]: e.target.value })} />
          </li>
        ))}
      </ul>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy} className={primary}>Save weights</button>
        {Object.keys(plan.weights).length > 0 && (
          <ConfirmButton label="Clear the weights" title="Clear all weights?" confirm="Clear all weights"
            onConfirm={() => void save(() => coursePlans.clearWeights(plan.id), "The weights were cleared.")}>
            <p>The marks of all assessments then count together again. Marks and results do not change.</p>
          </ConfirmButton>
        )}
      </div>
    </form>
  );
}

/** How much each assessment counts in the CO levels. No field says or hints which value to enter: that is the college's policy. */
export function WeightsCard({ plan, attainment, save }: { plan: Plan; attainment: Attainment; save: Save }) {
  const [text, variant] = STATE[attainment.weighting.status];
  return (
    <Card className="mb-6">
      <CardHeader title="Assessment weights (optional)" action={<Badge variant={variant} className="shrink-0 whitespace-nowrap">{text}</Badge>}
        subtitle="Without weights, the marks of all assessments count together. With them, a CO gets a level in each assessment, and its level in the plan is their mean by these weights. SNAPTIX suggests none." />
      <CardBody>
        <p className="mb-2 text-sm text-slate-600">Each is above 0 and at most 100. They count in proportion, so they need not add up to 100. Enter one for every assessment with questions mapped to a CO, or none at all.</p>
        {attainment.assessments.length === 0 ? <p className="text-sm text-slate-600">This plan covers no assessment now.</p>
          : <WeightsForm key={JSON.stringify(plan.weights)} plan={plan} attainment={attainment} save={save} />}
      </CardBody>
    </Card>
  );
}
