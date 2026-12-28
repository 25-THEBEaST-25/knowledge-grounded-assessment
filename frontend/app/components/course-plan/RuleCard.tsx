"use client";

import { useState } from "react";
import { Badge } from "../ui/Badge";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { coursePlans, type Plan, type Rule } from "../../lib/coursePlans";
import { ConfirmButton, input, primary, type Save } from "./shared";

/** What each value means. No field says or hints which value to enter: that is the college's policy. */
const FIELDS: [keyof Rule, string, string][] = [
  ["target_percent", "Target mark", "% of the marks for a CO's questions that a student must have"],
  ["level1_percent", "Level 1 cut-off", "% of students at the target from which the CO is at level 1"],
  ["level2_percent", "Level 2 cut-off", "% of students at the target from which the CO is at level 2"],
  ["level3_percent", "Level 3 cut-off", "% of students at the target from which the CO is at level 3"],
];

function RuleForm({ plan, save }: { plan: Plan; save: Save }) {
  const [draft, setDraft] = useState(() => FIELDS.map(([field]) => plan.rule?.[field].toString() ?? ""));
  const [busy, setBusy] = useState(false);
  return (
    <form aria-label="Attainment rule" autoComplete="off" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      const [target_percent, level1_percent, level2_percent, level3_percent] = draft.map(Number);
      await save(() => coursePlans.setRule(plan.id, { target_percent, level1_percent, level2_percent, level3_percent }), "The rule was saved.");
      setBusy(false);
    }}>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {FIELDS.map(([field, label, meaning], i) => (
          <div key={field} className="flex flex-col">
            <label htmlFor={field} className="text-sm font-medium text-slate-700">{label}</label>
            <p id={`${field}-meaning`} className="mt-0.5 flex-1 text-xs leading-5 text-slate-500">{meaning}</p>
            <input id={field} type="number" min="0" max="100" step="any" required autoComplete="off" className={input}
              aria-describedby={`${field}-meaning`} value={draft[i]}
              onChange={(e) => setDraft(draft.map((v, j) => (j === i ? e.target.value : v)))} />
          </div>
        ))}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy} className={primary}>Save rule</button>
        {plan.rule && (
          <ConfirmButton label="Clear the rule" title="Clear the attainment rule?" confirm="Clear all four values"
            onConfirm={() => void save(() => coursePlans.clearRule(plan.id), "The rule was cleared.")}>
            <p>No CO of this plan has a level until all four values are entered again. Marks and results do not change.</p>
          </ConfirmButton>
        )}
      </div>
    </form>
  );
}

export function RuleCard({ plan, save }: { plan: Plan; save: Save }) {
  return (
    <Card className="mb-6">
      <CardHeader title="Attainment rule" action={<Badge variant={plan.rule ? "live" : "review"} className="shrink-0 whitespace-nowrap">{plan.rule ? "Rule set" : "Rule not set"}</Badge>}
        subtitle="Your college's policy decides these four values. SNAPTIX suggests none, and calculates nothing until all four are entered. The cut-offs rise from level 1 to level 3." />
      <CardBody>
        {/* Starts again when the saved rule changes, and only then: a half-entered rule survives other changes. */}
        <RuleForm key={JSON.stringify(plan.rule)} plan={plan} save={save} />
      </CardBody>
    </Card>
  );
}
