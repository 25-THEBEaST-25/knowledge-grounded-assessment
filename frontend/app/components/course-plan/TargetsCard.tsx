"use client";

import { useState } from "react";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { coursePlans, type Plan, type Targets } from "../../lib/coursePlans";
import { input, primary, type Save } from "./shared";

const FIELDS: [keyof Targets, string][] = [["co_target_level", "Target level for COs"], ["po_target_level", "Target level for POs and PSOs"]];

function TargetsForm({ plan, save }: { plan: Plan; save: Save }) {
  const [draft, setDraft] = useState(() => FIELDS.map(([field]) => plan[field]?.toString() ?? ""));
  const [busy, setBusy] = useState(false);
  return (
    <form aria-label="Target levels" autoComplete="off" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      const [co_target_level, po_target_level] = draft.map((v) => (v === "" ? null : Number(v)));
      await save(() => coursePlans.setTargets(plan.id, { co_target_level, po_target_level }), "The target levels were saved.");
      setBusy(false);
    }}>
      <div className="grid gap-4 sm:grid-cols-2">
        {FIELDS.map(([field, label], i) => (
          <label key={field} className="text-sm font-medium text-slate-700">{label}
            <input type="number" min="0" max="3" step="any" autoComplete="off" className={input} value={draft[i]}
              onChange={(e) => setDraft(draft.map((v, j) => (j === i ? e.target.value : v)))} />
          </label>
        ))}
      </div>
      <button type="submit" disabled={busy} className={`${primary} mt-4`}>Save target levels</button>
    </form>
  );
}

/** What attainment is measured against. Entered by faculty, and never hinted at. */
export function TargetsCard({ plan, save }: { plan: Plan; save: Save }) {
  return (
    <Card className="mb-6">
      <CardHeader title="Target levels (optional)"
        subtitle="The attainment, above 0 and at most 3, that each outcome should reach. SNAPTIX suggests none, and calls no outcome weak without one. Leave a field empty for no target." />
      <CardBody><TargetsForm key={`${plan.co_target_level} ${plan.po_target_level}`} plan={plan} save={save} /></CardBody>
    </Card>
  );
}
