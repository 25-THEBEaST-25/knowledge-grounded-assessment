"use client";

import { Card, CardBody, CardHeader } from "../ui/Card";
import { coursePlans, type Mapping, type Plan, type Strength } from "../../lib/coursePlans";
import type { Save } from "./shared";

/** How strongly each CO supports each PO and PSO, as faculty entered it. Nothing is calculated from it. */
export function MatrixCard({ plan, save, show }: { plan: Plan; save: Save; /** Show a choice before the server has answered. */ show: (m: Mapping[]) => void }) {
  const strengthOf = (co: string, po: string) => plan.mappings.find((x) => x.course_outcome_id === co && x.programme_outcome_id === po)?.strength;
  const choose = (co: string, po: string, name: string, strength: Strength | null) => void save(
    () => coursePlans.setMapping(plan.id, co, po, strength), strength ? `${name}: strength ${strength}.` : `${name}: not mapped.`,
    () => show([...plan.mappings.filter((x) => x.course_outcome_id !== co || x.programme_outcome_id !== po),
      ...(strength ? [{ course_outcome_id: co, programme_outcome_id: po, strength }] : [])]));
  const ready = plan.outcomes.length > 0 && plan.programme_outcomes.length > 0;
  return (
    <Card className="mb-6">
      <CardHeader title="CO to PO and PSO matrix" subtitle="How strongly each CO supports each PO and PSO: 1, 2 or 3, where 3 is the strongest. A dash means not mapped." />
      <CardBody className="space-y-4">
        {!ready ? (
          <p className="text-sm text-slate-600">The matrix needs at least one CO and one PO or PSO. Add them above.</p>
        ) : (
          <div className="overflow-x-auto pb-1">
            {plan.programme_outcomes.length > 4 && <p className="sticky left-0 mb-1 text-xs text-slate-500 sm:hidden">Scroll the table sideways for more.</p>}
            <table className="text-left text-sm">
              <caption className="sr-only">CO to PO and PSO matrix</caption>
              <thead className="text-xs text-slate-600">
                <tr>
                  <th scope="col" className="sticky left-0 z-10 bg-white py-2 pr-4 font-medium">CO</th>
                  {plan.programme_outcomes.map((o) => <th key={o.id} scope="col" title={o.description} className="px-0.5 py-2 text-center font-medium">{o.code}</th>)}
                </tr>
              </thead>
              <tbody>
                {plan.outcomes.map((co) => (
                  <tr key={co.id} className="border-t border-slate-100">
                    <th scope="row" title={co.description} className="sticky left-0 z-10 bg-white py-2 pr-4 font-semibold text-slate-900">{co.code}</th>
                    {plan.programme_outcomes.map((po) => {
                      const strength = strengthOf(co.id, po.id);
                      return (
                        <td key={po.id} className="px-0.5 py-2 text-center">
                          <select aria-label={`${co.code} to ${po.code}`} value={strength ?? ""}
                            className={`w-12 rounded-md border px-1 py-1.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 ${
                              strength ? "border-indigo-300 bg-indigo-50 font-semibold text-indigo-900" : "border-slate-300 bg-white text-slate-500"}`}
                            onChange={(e) => choose(co.id, po.id, `${co.code} to ${po.code}`, e.target.value ? (Number(e.target.value) as Strength) : null)}>
                            <option value="">–</option>
                            <option value="1">1</option>
                            <option value="2">2</option>
                            <option value="3">3</option>
                          </select>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p role="note" className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
          <b>PO and PSO attainment is not calculated.</b> How CO levels and these strengths combine is your college&apos;s decision,
          and SNAPTIX has not been given it. The matrix is kept and shown as you entered it.
        </p>
      </CardBody>
    </Card>
  );
}
