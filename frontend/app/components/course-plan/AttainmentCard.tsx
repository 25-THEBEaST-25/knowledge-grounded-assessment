"use client";

import { Badge } from "../ui/Badge";
import { Card, CardBody, CardHeader } from "../ui/Card";
import type { AssessmentAttainment, Attainment, OutcomeAttainment, PlanOutcomeAttainment, Rule } from "../../lib/coursePlans";
import { counted } from "../../lib/words";
import { AgainstTarget } from "./shared";

/** Why there is no level. Never shown as a 0 or a level: only `calculated` has figures. */
const NO_LEVEL: Record<Exclude<OutcomeAttainment["status"], "calculated">, [string, string]> = {
  rule_not_set: ["Rule not set.", "Enter the attainment rule first."],
  no_questions: ["No question is mapped", "to this CO."],
  no_data: ["No data yet.", "Questions are mapped, but no published result has all the marks for them."],
  weights_incomplete: ["Weights incomplete.", "An assessment has no weight yet."],
};

/** Students the figures beside it are not about. Old results can hold an answer that no person ever gave marks for. */
function LeftOut({ of }: { of: OutcomeAttainment }) {
  if (!of.undecided && !of.no_maximum) return null;
  return (
    <span className="mt-1 block text-xs text-amber-900">
      {!!of.undecided && `${counted(of.undecided, "student")} left out: nobody decided the marks of one of their answers. `}
      {!!of.no_maximum && `${counted(of.no_maximum, "student")} left out: their questions have no maximum marks.`}
    </span>
  );
}

/** `target`: of the plan's own figures; an assessment alone is not judged. */
function AttainmentTable({ name, rows, target = null }: { name: string; rows: (OutcomeAttainment | PlanOutcomeAttainment)[]; target?: number | null }) {
  return (
    <table className="w-full table-fixed text-left text-sm">
      <caption className="sr-only">CO attainment: {name}</caption>
      <thead className="border-b border-slate-200 text-xs text-slate-500">
        <tr>
          <th scope="col" className="w-[22%] py-2 pr-3 font-medium sm:w-auto">Course outcome</th>
          <th scope="col" className="py-2 pr-3 font-medium sm:w-40">Level</th>
          <th scope="col" className="py-2 pr-3 font-medium sm:w-44">Students at the target</th>
          <th scope="col" className="w-[21%] py-2 text-right font-medium sm:w-24">Questions</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100">
        {rows.map((o) => (
          <tr key={o.id} className="align-top">
            <th scope="row" className="py-3 pr-3 font-normal">
              <span className="break-words font-semibold text-slate-900">{o.code}</span>
              {o.description && <span className="hidden whitespace-pre-line break-words text-slate-600 sm:block">{o.description}</span>}
            </th>
            {o.status === "calculated" ? (
              <>
                <td className="py-3 pr-3">
                  <Badge variant={o.level === 0 ? "danger" : "live"} className="whitespace-nowrap">Level {o.level}</Badge>
                  {o.level === 0 && <span className="mt-1 block text-xs text-slate-600">{o.students === null ? "In every assessment" : "Below the level 1 cut-off"}</span>}
                  {"gap" in o && <AgainstTarget of={o} target={target} />}
                </td>
                <td className="py-3 pr-3 text-slate-800">
                  {o.students === null ? <span className="text-slate-600">See each assessment: the level is their weighted mean</span>
                    : <>{o.reached} of {counted(o.students, "student")} <span className="block text-xs text-slate-500">{o.share_percent}%</span></>}
                  <LeftOut of={o} />
                </td>
              </>
            ) : (
              <td colSpan={2} className="py-3 pr-3 text-slate-500"><b className="font-medium text-slate-700">{NO_LEVEL[o.status][0]}</b> {NO_LEVEL[o.status][1]}<LeftOut of={o} /></td>
            )}
            <td className="py-3 text-right tabular-nums text-slate-800">{o.questions}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function RuleUsed({ rule }: { rule: Rule }) {
  return (
    <p className="text-sm text-slate-600">
      A student is at the target with at least {rule.target_percent}% of the marks for a CO&apos;s questions. A CO is at level 1 when at
      least {rule.level1_percent}% of the students are, level 2 from {rule.level2_percent}% and level 3 from {rule.level3_percent}%.
    </p>
  );
}

/** The weighted mean of one CO, to be done again by hand. */
function Weighted({ of }: { of: PlanOutcomeAttainment }) {
  if (!of.weighted) return null;
  const { assessments, total, divisor, left_out } = of.weighted;
  return (
    <details className="mt-2">
      <summary className="cursor-pointer text-sm font-medium text-indigo-700">How {of.code} was calculated from the assessments</summary>
      <div className="mt-2 overflow-x-auto">
        <table className="text-left text-sm">
          <caption className="sr-only">The assessments of {of.code}</caption>
          <thead className="text-xs text-slate-500"><tr>
            {["Assessment", "Level", "Weight", "Level × weight"].map((h) => <th key={h} scope="col" className="py-1 pr-5 font-medium">{h}</th>)}
          </tr></thead>
          <tbody className="divide-y divide-slate-100 tabular-nums">
            {assessments.map((a) => (
              <tr key={a.id}>
                <th scope="row" className="break-words py-1.5 pr-5 font-medium">{a.title}</th>
                <td className="py-1.5 pr-5">{a.level ?? (a.status === "no_questions" ? `None: no question of ${of.code}` : "None: no data yet")}</td>
                <td className="py-1.5 pr-5">{a.weight}</td>
                <td className="py-1.5">{a.product ?? "Left out"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {of.status === "calculated" && (
        <p className="mt-2 text-sm text-slate-700">
          Sum {total} divided by {divisor} (the sum of the weights{left_out.length > 0 && ` without ${left_out.join(", ")}`}) = <b>{of.level}</b>
        </p>
      )}
    </details>
  );
}

function OfAssessment({ of }: { of: AssessmentAttainment }) {
  return (
    <section className="border-t border-slate-200 pt-5" data-testid="assessment-attainment" aria-label={`CO attainment in ${of.title}`}>
      <h3 className="break-words text-sm font-semibold text-slate-900">{of.title}{of.weight !== null && <span className="font-normal text-slate-500"> Weight {of.weight}</span>}</h3>
      <p className="mb-2 text-xs text-slate-500">
        {of.sheets === 0 ? "No answer sheets yet." : `${of.results} of ${counted(of.sheets, "student")} with an answer sheet ${of.results === 1 ? "has" : "have"} a published result.`}
      </p>
      {of.outcomes.length > 0 ? <AttainmentTable name={of.title} rows={of.outcomes} /> : (
        <p className="text-sm text-slate-600">
          {of.unmapped_questions.length ? "No question in this assessment is mapped to a CO." : "No question paper has been read for this assessment yet."}
        </p>
      )}
      {of.unmapped_questions.length > 0 && (
        <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
          <p className="font-medium">{counted(of.unmapped_questions.length, "question")} not mapped to a CO, so counted for none:</p>
          <ul aria-label="Questions not mapped to a CO" className="mt-1 space-y-1">
            {of.unmapped_questions.map((q) => (
              <li key={q.id} className="break-words"><b className="font-medium">{q.question}</b> {q.text}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

/** CO attainment as the server calculated it. A table and not a chart: each level is read with its counts. */
export function AttainmentCard({ attainment }: { attainment: Attainment }) {
  const { rule, outcomes, assessments, results, target_level, weighting } = attainment;
  return (
    <Card className="mb-6">
      <CardHeader title="CO attainment" subtitle="Calculated from published results of students' current answer sheets, each time this page is opened." />
      <CardBody className="space-y-5">
        {outcomes.length === 0 ? (
          <p className="text-sm text-slate-600">Nothing to calculate yet: this plan has no course outcomes. Add them below.</p>
        ) : (
          <>
            {rule ? <RuleUsed rule={rule} /> : (
              <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
                <b>Enter the rule first.</b> No level is calculated until the <a href="#rule" className="font-medium underline">attainment rule</a> is set.
              </p>
            )}
            {weighting.status === "incomplete" && (
              <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
                <b>Some assessments have no weight.</b> No CO has a level in the whole plan until {weighting.without.map((a) => a.title).join(", ")}{" "}
                {weighting.without.length === 1 ? "has" : "have"} one too, or all <a href="#weights" className="font-medium underline">weights</a> are cleared.
              </p>
            )}
            <section aria-label="CO attainment of the whole plan">
              <h3 className="text-sm font-semibold text-slate-900">The whole plan</h3>
              <p className="mb-2 text-xs text-slate-500">
                {weighting.status === "none"
                  ? <>All assessments below together, {counted(results, "published result")}. Each student counts once, however many assessments they took.</>
                  : <>The mean of the levels in the assessments below, by the weights you entered; {counted(results, "published result")}.</>}
              </p>
              <AttainmentTable name="The whole plan" rows={outcomes} target={target_level} />
              {outcomes.map((o) => <Weighted key={o.id} of={o} />)}
            </section>
            {assessments.map((a) => <OfAssessment key={a.id} of={a} />)}
          </>
        )}
      </CardBody>
    </Card>
  );
}
