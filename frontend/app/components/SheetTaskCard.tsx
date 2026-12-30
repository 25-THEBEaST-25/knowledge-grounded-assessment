"use client";

import type { SubmissionView } from "../lib/workflowApi";
import { InstructionHistory } from "./InstructionHistory";

/** The instructions and questions this answer sheet was uploaded for, for the person who marks it. */
export function SheetTaskCard({ sub }: { sub: SubmissionView }) {
  const task = sub.task;
  if (!task) {
    return (
      <p data-testid="sheet-task" className="mb-4 rounded-lg border border-slate-300 bg-slate-50 p-3 text-sm leading-6 text-slate-800">
        Which instructions and questions applied when this sheet was uploaded was <strong>not recorded</strong>. It is older
        than this record. Check it before you mark if they were changed since.
      </p>
    );
  }
  return (
    <section data-testid="sheet-task" aria-label="Task of this answer sheet"
      className="mb-4 space-y-2 rounded-lg border border-slate-300 bg-slate-50 p-3 text-sm leading-6 text-slate-900">
      {!task.instructions_current && (
        <p role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950">
          The instructions were changed after this sheet was uploaded. Mark it by the instructions it was written for, below.
        </p>
      )}
      <h2 className="font-semibold">
        {task.by_student ? "Shown to the student when they uploaded this sheet" : "In force when faculty uploaded this sheet"}
      </h2>
      <p><strong>Instructions: </strong><span className="whitespace-pre-line break-words">{task.instructions || "none"}</span></p>
      <details>
        <summary className="cursor-pointer font-medium">
          {task.questions.length} question{task.questions.length === 1 ? "" : "s"}
          {task.questions_shown ? "" : " (not shown to students in SNAPTIX)"}
        </summary>
        <ul className="mt-1 space-y-1">
          {task.questions.map((q) => (
            <li key={q.id} className="break-words"><strong>{q.id}</strong> {q.text}{q.max_marks !== null && ` (${q.max_marks} marks)`}</li>
          ))}
        </ul>
      </details>
      {!task.instructions_current && <InstructionHistory assessmentId={sub.assessment_id} sheetVersion={task.instructions_version} />}
    </section>
  );
}
