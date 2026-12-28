"use client";

import { useRef, useState } from "react";
import { ListChecks } from "lucide-react";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { EmptyState } from "../ui/EmptyState";
import { coursePlans, type OutcomeFields, type OutcomeList, type Plan, type ProgrammeKind } from "../../lib/coursePlans";
import { counted } from "../../lib/words";
import { ConfirmButton, input, primary, small, type Save } from "./shared";

interface Row { id: string; code: string; description: string; kind?: ProgrammeKind; questions?: number }

/** Add an outcome, or change one: then only the fields that were changed are sent. */
function OutcomeForm({ label, start, submit, onSubmit, onCancel }: {
  label: string; start: OutcomeFields; submit: string;
  onSubmit: (fields: OutcomeFields) => Promise<boolean>; onCancel?: () => void;
}) {
  const [fields, setFields] = useState(start);
  const [busy, setBusy] = useState(false);
  const code = useRef<HTMLInputElement>(null);
  return (
    <form aria-label={label} className={`grid gap-3 sm:items-end ${fields.kind ? "sm:grid-cols-[5.5rem_8rem_minmax(0,1fr)_auto]" : "sm:grid-cols-[8rem_minmax(0,1fr)_auto]"}`}
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        const saved = await onSubmit(fields);
        setBusy(false);
        if (saved && !onCancel) {
          setFields({ ...start, kind: fields.kind });
          code.current?.focus(); // ready for the next one
        }
      }}>
      {fields.kind && (
        <label className="text-sm font-medium text-slate-700">Kind
          <select className={`${input} h-10`} value={fields.kind} onChange={(e) => setFields({ ...fields, kind: e.target.value as ProgrammeKind })}>
            <option value="PO">PO</option>
            <option value="PSO">PSO</option>
          </select>
        </label>
      )}
      <label className="text-sm font-medium text-slate-700">Code
        <input ref={code} className={`${input} h-10`} required maxLength={20} autoComplete="off" autoFocus={!!onCancel} value={fields.code}
          onChange={(e) => setFields({ ...fields, code: e.target.value })} />
      </label>
      <label className="text-sm font-medium text-slate-700">Description
        <textarea className={`${input} block min-h-10`} required maxLength={2000} rows={1} value={fields.description}
          onChange={(e) => setFields({ ...fields, description: e.target.value })} />
      </label>
      <span className="flex gap-2">
        <button type="submit" disabled={busy} className={`${primary} h-10`}>{submit}</button>
        {onCancel && <button type="button" className={small} onClick={onCancel}>Cancel</button>}
      </span>
    </form>
  );
}

function OutcomeRow({ plan, list, row, save }: { plan: Plan; list: OutcomeList; row: Row; save: Save }) {
  const [editing, setEditing] = useState(false);
  const mapped = plan.mappings.filter((x) => x.course_outcome_id === row.id || x.programme_outcome_id === row.id).length;
  if (editing) {
    return (
      <li className="py-4">
        <OutcomeForm label={`Change ${row.code}`} submit="Save" start={{ code: row.code, description: row.description, ...(row.kind && { kind: row.kind }) }}
          onCancel={() => setEditing(false)}
          onSubmit={async (f) => {
            const changes = {
              ...(f.code !== row.code && { code: f.code }), ...(f.description !== row.description && { description: f.description }),
              ...(f.kind !== row.kind && { kind: f.kind }),
            };
            const saved = Object.keys(changes).length === 0
              || await save(() => coursePlans.changeOutcome(plan.id, list, row.id, changes), `Saved ${f.code}.`);
            if (saved) setEditing(false);
            return saved;
          }} />
      </li>
    );
  }
  return (
    <li className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3 text-sm">
      <div className="min-w-0 flex-1 basis-60">
        <p className="font-semibold text-slate-900">{row.code}{row.kind === "PSO" && <span className="ml-2 text-xs font-normal text-slate-500">PSO</span>}</p>
        <p className="whitespace-pre-line break-words text-slate-600">{row.description}</p>
      </div>
      <div className="flex items-center gap-2">
        {row.questions !== undefined && <span className="mr-2 text-xs text-slate-500">{counted(row.questions, "question")}</span>}
        <button type="button" className={small} aria-label={`Change ${row.code}`} onClick={() => setEditing(true)}>Change</button>
        <ConfirmButton label="Delete" name={`Delete ${row.code}`} title={`Delete ${row.code}?`} confirm={`Delete ${row.code}`}
          onConfirm={() => void save(() => coursePlans.removeOutcome(plan.id, list, row.id), `Deleted ${row.code}.`)}>
          {row.questions !== undefined && (
            <p>{row.questions === 0 ? "No question is mapped to it."
              : <><b>{counted(row.questions, "question")}</b> {row.questions === 1 ? "is" : "are"} mapped to it and will be unmapped.</>}</p>
          )}
          {mapped > 0 && <p>{counted(mapped, "entry", "entries")} in the matrix will be removed with it.</p>}
          <p>Marks and results do not change. This cannot be undone.</p>
        </ConfirmButton>
      </div>
    </li>
  );
}

function Outcomes({ plan, list, rows, save, addLabel, testId }: {
  plan: Plan; list: OutcomeList; rows: Row[]; save: Save; addLabel: string; testId: string;
}) {
  return (
    <>
      {rows.length > 0 && (
        <ul className="mb-4 divide-y divide-slate-100" data-testid={testId}>
          {rows.map((r) => <OutcomeRow key={r.id} plan={plan} list={list} row={r} save={save} />)}
        </ul>
      )}
      <div className={rows.length ? "border-t border-slate-100 pt-4" : ""}>
        <OutcomeForm label={addLabel} submit="Add" start={{ code: "", description: "", ...(list === "programme-outcomes" && { kind: "PO" as const }) }}
          onSubmit={(f) => save(() => coursePlans.addOutcome(plan.id, list, f), `Added ${f.code}.`)} />
      </div>
    </>
  );
}

export function CourseOutcomesCard({ plan, save }: { plan: Plan; save: Save }) {
  return (
    <Card className="mb-6">
      <CardHeader title="Course outcomes (COs)" subtitle="What students should be able to do after the course, as in your syllabus." />
      <CardBody>
        {plan.outcomes.length === 0 && (
          <div className="mb-5"><EmptyState icon={ListChecks} title="No course outcomes yet" description="Add the first one here. Questions are then mapped to it." /></div>
        )}
        <Outcomes plan={plan} list="outcomes" rows={plan.outcomes} save={save} addLabel="Add a course outcome" testId="course-outcomes" />
      </CardBody>
    </Card>
  );
}

export function ProgrammeOutcomesCard({ plan, save }: { plan: Plan; save: Save }) {
  return (
    <Card className="mb-6">
      <CardHeader title="Programme outcomes (POs and PSOs)" subtitle="The outcomes of the whole degree that this course supports. A PSO belongs to one branch of study." />
      <CardBody>
        {plan.programme_outcomes.length === 0 && <p className="mb-4 text-sm text-slate-600">No POs or PSOs yet.</p>}
        <Outcomes plan={plan} list="programme-outcomes" rows={plan.programme_outcomes} save={save} addLabel="Add a PO or PSO" testId="programme-outcomes" />
      </CardBody>
    </Card>
  );
}
