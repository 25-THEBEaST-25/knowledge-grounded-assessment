"use client";

import { useCallback } from "react";
import Link from "next/link";
import { Bar } from "../ui/Bar";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { LoadState } from "../ui/LoadState";
import { coursePlans, termText, type Trend, type TrendOutcome, type TrendStatus, type TrendTerm } from "../../lib/coursePlans";
import { useLoaded } from "../../lib/useLoaded";
import { counted } from "../../lib/words";
import { METHODS } from "./programmeWords";

/** In place of a figure. Never 0. */
const NONE: Record<Exclude<TrendStatus, "calculated">, string> = {
  rule_not_set: "Rule not set", no_questions: "No question", no_data: "No data", weights_incomplete: "Weights incomplete",
  method_not_chosen: "No method", not_mapped: "Not mapped", not_in_plan: "Not in the plan",
};
const figure = (v: TrendOutcome["values"][number]) => v.value ?? NONE[v.status as keyof typeof NONE];

const RULE = (t: TrendTerm) => t.rule ? `Target mark ${t.rule.target_percent}%; levels from ${t.rule.level1_percent}, ${t.rule.level2_percent} and ${t.rule.level3_percent}%` : "Not set";
const WEIGHTS = (t: TrendTerm) => t.weighting === "none" ? "None" : t.weights.map((w) => `${w.assessment}: ${w.weight}`).join("; ") + (t.weighting === "incomplete" ? " (incomplete)" : "");

function Differences({ of }: { of: Trend }) {
  const { rule, weights, method } = of.differs;
  const what = [rule && "attainment rules", weights && "assessment weights (compared by the titles of the assessments)", method && "methods for POs and PSOs"].filter(Boolean);
  const mapping = of.outcomes.filter((o) => o.mapping_differs).map((o) => o.code);
  const words = of.outcomes.filter((o) => o.descriptions_differ).map((o) => o.code);
  if (what.length + mapping.length + words.length === 0) return null;
  return (
    <div role="note" className="space-y-1 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
      {what.length > 0 && <p><b>These figures are not directly comparable.</b> The terms use different {what.join(", ")}. A change between terms may come from that alone.</p>}
      {mapping.length > 0 && <p>Other COs or strengths are mapped to {mapping.join(", ")} in some terms, which changes the figure too.</p>}
      {words.length > 0 && <p>Your plans describe {words.join(", ")} in different words. Check that it is the same outcome.</p>}
    </div>
  );
}

/** A small chart for each outcome: one bar a term, all on the scale from 0 to 3, each with its number. */
function Bars({ of, terms }: { of: TrendOutcome; terms: TrendTerm[] }) {
  return (
    <li className="min-w-0" data-testid={`trend-${of.code}`}>
      <h3 className="text-sm font-semibold text-slate-900">{of.code}</h3>
      <ul className="mt-1 space-y-1.5">
        {of.values.map((v, i) => (
          <li key={terms[i].plan_id} title={`${of.code}, ${termText(terms[i])}: ${figure(v)}`} className="grid grid-cols-[minmax(0,7rem)_minmax(0,1fr)] items-center gap-2 text-xs text-slate-600">
            <span className="break-words">{termText(terms[i])}</span>
            {v.value === null ? <span>{figure(v)}</span>
              : <span className="flex items-center gap-2"><Bar value={v.value} max={3} /><span className="w-12 shrink-0 text-sm tabular-nums text-slate-900">{v.value}</span></span>}
          </li>
        ))}
      </ul>
    </li>
  );
}

function TrendTable({ of }: { of: Trend }) {
  const cell = "py-2 pr-4";
  return (
    <div className="relative overflow-x-auto pb-1" tabIndex={0} role="region" aria-label="Table of terms, can be scrolled sideways">
      <table className="w-full text-left text-sm">
        <caption className="mb-1 text-left text-sm font-semibold text-slate-900">Attainment in each term, from 0 to 3</caption>
        <thead className="border-b border-slate-200 text-xs text-slate-500"><tr>
          {["Term", ...of.outcomes.map((o) => o.code), "Results", "Attainment rule", "Weights", "Method"].map((h, i) => <th key={i} scope="col" className="whitespace-nowrap py-2 pr-4 font-medium">{h}</th>)}
        </tr></thead>
        <tbody className="divide-y divide-slate-100 align-top">
          {of.terms.map((t, i) => (
            <tr key={t.plan_id}>
              <th scope="row" className={`${cell} min-w-28 font-medium text-slate-900`}>
                {t.current ? termText(t) : <Link href={`/faculty/course-plans/${t.plan_id}`} className="text-indigo-700 underline">{termText(t)}</Link>}
                {t.current && <span className="block text-xs font-normal text-slate-500">This plan</span>}
              </th>
              {of.outcomes.map((o) => <td key={o.kind + o.code} className={`${cell} whitespace-nowrap tabular-nums`}>{figure(o.values[i])}</td>)}
              <td className={`${cell} tabular-nums`}>{t.results}</td>
              <td className={`${cell} min-w-44 text-slate-600`}>{RULE(t)}</td>
              <td className={`${cell} min-w-32 break-words text-slate-600`}>{WEIGHTS(t)}</td>
              <td className={`${cell} min-w-28 text-slate-600`}>{t.method ? METHODS[t.method].name : "Not chosen"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The subject over the terms of the account's own plans, as the server calculated each. No change is worked out: with another
 * paper, rule or class a difference is not by itself progress. */
export function TrendCard({ planId, version }: { planId: string; version: number }) {
  // eslint-disable-next-line react-hooks/exhaustive-deps -- read again with every version
  const { data, error, reload } = useLoaded(useCallback(() => coursePlans.trend(planId), [planId, version]));
  return (
    <Card className="mb-6">
      <CardHeader title="Trend over terms" subtitle="Your own course plans of this subject. Each term had its own class and papers, so a difference is not by itself progress." />
      <CardBody className="space-y-5">
        {!data ? <LoadState what="the trend" error={error} retry={() => void reload()} />
          : data.terms.length < 2 ? <p className="text-sm text-slate-600">There is one term so far. When you have a plan of this subject for another term, both are shown here side by side.</p>
            : data.outcomes.length === 0 ? <p className="text-sm text-slate-600">None of your {counted(data.terms.length, "plan")} of this subject has an outcome yet.</p> : (
              <>
                <Differences of={data} />
                <ul aria-label="Attainment of each outcome by term" className="grid gap-x-8 gap-y-5 sm:grid-cols-2 xl:grid-cols-3">
                  {data.outcomes.map((o) => <Bars key={o.kind + o.code} of={o} terms={data.terms} />)}
                </ul>
                <TrendTable of={data} />
                <p className="text-xs text-slate-500">
                  Terms are text, and SNAPTIX knows no calendar. They are in the order of the academic year as written, then of the first answer sheet, then of the
                  semester as written. Plans without an academic year come last.
                </p>
              </>
            )}
      </CardBody>
    </Card>
  );
}
