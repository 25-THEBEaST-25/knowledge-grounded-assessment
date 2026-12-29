"use client";

import { Bar } from "../ui/Bar";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { coursePlans, type Method, type Plan, type PoAttainment, type ProgrammeAttainment } from "../../lib/coursePlans";
import { counted } from "../../lib/words";
import { AgainstTarget, small, type Save } from "./shared";
import { METHODS, NO_VALUE } from "./programmeWords";

const CO_WITHOUT_LEVEL: Record<string, string> = {
  rule_not_set: "attainment rule not set", no_questions: "no question is mapped to it", no_data: "no data yet", weights_incomplete: "assessment weights incomplete",
};

type Show = (method: Method | null) => void;

function MethodChoice({ plan, save, show }: { plan: Plan; save: Save; show: Show }) {
  const choose = (method: Method | null) =>
    void save(() => coursePlans.setMethod(plan.id, method), method ? `The method is now: ${METHODS[method].name}.` : "No method is chosen. Nothing is calculated.", () => show(method));
  return (
    <fieldset>
      <legend className="text-sm font-semibold text-slate-900">Method</legend>
      <p className="mt-0.5 text-sm text-slate-600">
        Your college decides which formula applies. These are two common ones, and they give different figures. SNAPTIX recommends none.
      </p>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        {(Object.keys(METHODS) as Method[]).map((method) => (
          <label key={method} className={`flex cursor-pointer gap-3 rounded-lg border p-3 text-sm ${plan.po_method === method ? "border-indigo-500 bg-indigo-50" : "border-slate-300"}`}>
            <input type="radio" name="po-method" className="mt-1" checked={plan.po_method === method} onChange={() => choose(method)} />
            <span className="min-w-0"><b className="font-semibold text-slate-900">{METHODS[method].name}</b>
              <span className="block break-words text-slate-600">{METHODS[method].formula}</span></span>
          </label>
        ))}
      </div>
      {plan.po_method && <button type="button" className={`${small} mt-3`} onClick={() => choose(null)}>Clear the method</button>}
    </fieldset>
  );
}

function Breakdown({ of, method }: { of: PoAttainment; method: Method }) {
  return (
    <details className="mt-2">
      <summary className="cursor-pointer text-sm font-medium text-indigo-700">How {of.code} was calculated</summary>
      <div className="mt-2 overflow-x-auto">
        <table className="text-left text-sm">
          <caption className="sr-only">The COs of {of.code}</caption>
          <thead className="text-xs text-slate-500"><tr>
            {["CO", "Level", "Strength", "Level × strength"].map((h) => <th key={h} scope="col" className="py-1 pr-5 font-medium">{h}</th>)}
          </tr></thead>
          <tbody className="divide-y divide-slate-100 tabular-nums">
            {of.contributions.map((c) => (
              <tr key={c.id}>
                <th scope="row" className="py-1.5 pr-5 font-medium">{c.code}</th>
                <td className="py-1.5 pr-5">{c.level ?? `None: ${CO_WITHOUT_LEVEL[c.status]}`}</td>
                <td className="py-1.5 pr-5">{c.strength}</td>
                <td className="py-1.5">{c.contribution ?? "Left out"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {of.status === "calculated" && (
        <p className="mt-2 text-sm text-slate-700">
          Sum {of.total} divided by {of.divisor} ({method === "weighted_mean" ? "the sum of the strengths" : `3 × ${counted(of.used, "CO")}`}) = <b>{of.value}</b>
        </p>
      )}
    </details>
  );
}

function Outcome({ of, method, target }: { of: PoAttainment; method: Method | null; target: number | null }) {
  return (
    <li className="py-4" data-testid={`po-${of.code}`}>
      <div className="grid gap-x-6 gap-y-2 sm:grid-cols-[minmax(0,1fr)_14rem]">
        <div className="min-w-0 text-sm">
          <p className="font-semibold text-slate-900">{of.code} <span className="text-xs font-normal text-slate-500">{of.kind}</span></p>
          <p className="whitespace-pre-line break-words text-slate-600">{of.description}</p>
        </div>
        {of.value !== null ? (
          <div>
            <p className="text-sm text-slate-600"><b className="text-lg font-semibold tabular-nums text-slate-900">{of.value}</b> of 3</p>
            <Bar value={of.value} max={3} />
            <p className="mt-1 text-xs text-slate-500">From {counted(of.used, "CO")}</p>
            <AgainstTarget of={of} target={target} />
          </div>
        ) : <p className="text-sm text-slate-600">{NO_VALUE[of.status as keyof typeof NO_VALUE]}</p>}
      </div>
      {of.status === "calculated" && of.left_out.length > 0 && (
        <p className="mt-1 text-sm text-amber-900">{counted(of.left_out.length, "CO")} left out, without a level: {of.left_out.join(", ")}.</p>
      )}
      {method && of.contributions.length > 0 && <Breakdown of={of} method={method} />}
    </li>
  );
}

/** PO and PSO attainment as the server calculated it, with everything needed to do each sum again by hand. */
export function ProgrammeAttainmentCard({ plan, attainment, save, show }: {
  plan: Plan; attainment: ProgrammeAttainment; save: Save; /** Show a choice before the server has answered. */ show: Show;
}) {
  return (
    <Card className="mb-6">
      <CardHeader title="PO and PSO attainment"
        subtitle="Calculated from the CO levels and the matrix each time this page is opened. Direct attainment only: from assessments, without surveys." />
      <CardBody className="space-y-5">
        <MethodChoice plan={plan} save={save} show={show} />
        {!attainment.method && (
          <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950"><b>Choose the method first.</b> No PO or PSO figure is calculated until you do.</p>
        )}
        {attainment.outcomes.length === 0 ? (
          <p className="text-sm text-slate-600">This plan has no POs or PSOs yet. Add them below and map the COs to them in the matrix.</p>
        ) : attainment.method && (
          <ul aria-label="PO and PSO attainment" className="divide-y divide-slate-100 border-t border-slate-100">
            {attainment.outcomes.map((o) => <Outcome key={o.id} of={o} method={attainment.method} target={attainment.target_level} />)}
          </ul>
        )}
      </CardBody>
    </Card>
  );
}
