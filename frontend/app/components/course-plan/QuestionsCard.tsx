"use client";

import Link from "next/link";
import { FileQuestion } from "lucide-react";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { EmptyState } from "../ui/EmptyState";
import { coursePlans, type Plan, type Questions } from "../../lib/coursePlans";
import { counted } from "../../lib/words";
import { input, type Save } from "./shared";

const short = (text: string) => (text.length > 60 ? `${text.slice(0, 57)}…` : text);

/** Which CO each question assesses: at most one, chosen by faculty and never guessed. */
export function QuestionsCard({ plan, questions, save, show }: {
  plan: Plan; questions: Questions; save: Save; /** Show a choice before the server has answered. */ show: (q: Questions) => void;
}) {
  const choose = (questionId: string, name: string, outcomeId: string | null) => {
    const code = plan.outcomes.find((o) => o.id === outcomeId)?.code;
    void save(() => coursePlans.mapQuestion(plan.id, questionId, outcomeId), code ? `${name} is mapped to ${code}.` : `${name} is not mapped to a CO.`,
      () => show({ assessments: questions.assessments.map((a) => ({ ...a,
        questions: a.questions.map((q) => (q.id === questionId ? { ...q, course_outcome_id: outcomeId } : q)) })) }));
  };
  return (
    <Card className="mb-6">
      <CardHeader title="Questions" subtitle="The CO each question assesses, at most one. A question without a CO counts towards none." />
      <CardBody className="space-y-6">
        {questions.assessments.length === 0 && (
          <EmptyState icon={FileQuestion} title="No assessments in this plan now"
            description={`The plan covers the assessments in ${plan.subject.code} that you own, and there are none at the moment.`} />
        )}
        {questions.assessments.length > 0 && plan.outcomes.length === 0 && (
          <p className="text-sm text-slate-600">Add a course outcome first; then each question can be mapped to it.</p>
        )}
        {questions.assessments.map((a) => (
          <section key={a.id} aria-label={`Questions of ${a.title}`}>
            <div className="flex flex-wrap items-baseline justify-between gap-x-4">
              <h3 className="min-w-0 break-words text-sm font-semibold text-slate-900">
                <Link href={`/faculty/workflow/${a.id}`} className="hover:underline">{a.title}</Link>
              </h3>
              {a.questions.length > 0 && (
                <p className="text-xs text-slate-500">{a.questions.filter((q) => q.course_outcome_id).length} of {counted(a.questions.length, "question")} mapped</p>
              )}
            </div>
            {a.questions.length === 0 ? (
              <p className="mt-2 text-sm text-slate-600">No question paper has been read for this assessment yet.</p>
            ) : (
              <ul className="mt-2 divide-y divide-slate-100 border-t border-slate-100">
                {a.questions.map((q) => (
                  <li key={q.id} className="grid gap-2 py-3 text-sm md:grid-cols-[minmax(0,1fr)_18rem] md:gap-6">
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900">{q.question}
                        <span className="ml-2 text-xs font-normal text-slate-500">
                          {q.max_marks === null ? "Maximum marks not set" : counted(q.max_marks, "mark")}
                        </span>
                      </p>
                      <p className="whitespace-pre-line break-words text-slate-600">{q.text}</p>
                    </div>
                    <select className={`${input} self-start`} aria-label={`CO of ${q.question} in ${a.title}`} disabled={plan.outcomes.length === 0}
                      value={q.course_outcome_id ?? ""} onChange={(e) => choose(q.id, q.question, e.target.value || null)}>
                      <option value="">Not mapped</option>
                      {plan.outcomes.map((o) => <option key={o.id} value={o.id}>{o.code}: {short(o.description)}</option>)}
                    </select>
                  </li>
                ))}
              </ul>
            )}
          </section>
        ))}
      </CardBody>
    </Card>
  );
}
