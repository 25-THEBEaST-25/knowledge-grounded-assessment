"use client";

import { useCallback, useState } from "react";
import Link from "next/link";
import { analytics, type Programme, type ProgrammeFields, type ProgrammeOutcomeMean, type ProgrammeOverview, type TermFilter } from "../../lib/analytics";
import { termText } from "../../lib/coursePlans";
import { useLoaded } from "../../lib/useLoaded";
import { counted } from "../../lib/words";
import { METHODS, NO_VALUE } from "../course-plan/programmeWords";
import { ConfirmButton, input, primary, small } from "../course-plan/shared";
import { Bar } from "../ui/Bar";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { LoadState } from "../ui/LoadState";

const EMPTY: ProgrammeFields = { institution: "", department: "", name: "" };
const FIELDS: [keyof ProgrammeFields, string][] = [["name", "Name of the programme"], ["department", "Department"], ["institution", "Institution"]];

function ProgrammeForm({ label, start, submit, onSubmit, onCancel }: {
  label: string; start: ProgrammeFields; submit: string; onSubmit: (fields: ProgrammeFields) => Promise<boolean>; onCancel?: () => void;
}) {
  const [fields, setFields] = useState(start);
  const [busy, setBusy] = useState(false);
  return (
    <form aria-label={label} className="grid gap-3 md:grid-cols-[repeat(3,minmax(0,1fr))_auto] md:items-end" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      if (await onSubmit(fields) && !onCancel) setFields(EMPTY);
      setBusy(false);
    }}>
      {FIELDS.map(([field, name]) => (
        <label key={field} className="text-sm font-medium text-slate-700">{name}
          <input className={`${input} h-10`} required maxLength={200} value={fields[field]} onChange={(e) => setFields({ ...fields, [field]: e.target.value })} />
        </label>
      ))}
      <span className="flex gap-2">
        <button type="submit" disabled={busy} className={`${primary} h-10`}>{submit}</button>
        {onCancel && <button type="button" className={small} onClick={onCancel}>Cancel</button>}
      </span>
    </form>
  );
}

function Mean({ of, resultsOf }: { of: ProgrammeOutcomeMean; resultsOf: (planId: string) => number }) {
  return (
    <li className="py-4 text-sm" data-testid={`programme-${of.code}`}>
      <div className="grid gap-x-8 gap-y-2 sm:grid-cols-[minmax(0,1fr)_15rem]">
        <div className="min-w-0">
          <p className="font-semibold text-slate-900">{of.code} <span className="text-xs font-normal text-slate-500">{of.kind}</span></p>
          <p className="break-words text-slate-600">{of.courses[0].description}</p>
        </div>
        <div>
          {of.mean !== null ? (
            <><p className="text-slate-600"><b className="text-lg font-semibold tabular-nums text-slate-900">{of.mean}</b> of 3</p><Bar value={of.mean} max={3} /></>
          ) : <p className="text-slate-600">{of.status === "mixed_methods" ? "Not averaged: two methods" : "No data"}</p>}
          <p className="mt-1 text-xs text-slate-500">{counted(of.used, "course")} with a figure{of.left_out > 0 && `, ${of.left_out} left out`}</p>
        </div>
      </div>
      {of.descriptions_differ && <p className="mt-1 text-amber-900">Your plans describe {of.code} in different words. Check that it is the same outcome before you use the mean.</p>}
      <details className="mt-2">
        <summary className="cursor-pointer font-medium text-indigo-700">{of.code} in each course</summary>
        <ul className="mt-2 space-y-1">
          {of.courses.map((c) => (
            <li key={c.plan_id} className="break-words"><Link href={`/faculty/course-plans/${c.plan_id}`} className="underline">{c.subject.code}, {termText(c)}</Link>:{" "}
              {c.status === "calculated" ? <><b>{c.value}</b>, from {counted(resultsOf(c.plan_id), "published result")}</> : `left out. ${NO_VALUE[c.status]}`}{c.status === "calculated" && c.left_out.length > 0 && ` (without ${c.left_out.join(", ")}, which ${c.left_out.length === 1 ? "has" : "have"} no level)`}
            </li>
          ))}
        </ul>
      </details>
    </li>
  );
}

function Overview({ of, filtered }: { of: ProgrammeOverview; filtered: boolean }) {
  if (of.courses.length === 0) {
    return <p className="text-sm text-slate-600">{filtered && of.programme.plans > 0 ? "No course plan of this programme is in this term." : "No course plan is in this programme yet. Choose the programme on the page of a course plan."}</p>;
  }
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-600">
        {counted(of.courses.length, "course plan")} of yours. Each figure is the mean over the courses that have one; every course counts the same.
        {of.methods.length === 1 && ` Method: ${METHODS[of.methods[0]].name}.`}
      </p>
      {of.mixed_methods && (
        <p role="note" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
          <b>No means are shown.</b> These courses use different methods ({of.methods.map((x) => METHODS[x].name).join(" and ")}), and the two give different
          figures for the same class. Choose one method in all of them to see the means.
        </p>
      )}
      {of.outcomes.length === 0 ? <p className="text-sm text-slate-600">These course plans have no POs or PSOs yet.</p>
        : <ul aria-label="POs and PSOs of the programme" className="divide-y divide-slate-100 border-t border-slate-100">{of.outcomes.map((o) => <Mean key={o.kind + o.code} of={o} resultsOf={(id) => of.courses.find((c) => c.plan_id === id)?.results ?? 0} />)}</ul>}
    </div>
  );
}

type Act = (write: () => Promise<unknown>, done: string, reload?: boolean) => Promise<boolean>;

function OneProgramme({ of, filter, act }: { of: Programme; filter: TermFilter; act: Act }) {
  const [editing, setEditing] = useState(false);
  const { data, error, reload } = useLoaded(useCallback(() => analytics.overview(of.id, filter), [of.id, filter]));
  return (
    <section aria-label={of.name} className="space-y-4">
      {editing ? (
        <ProgrammeForm label={`Change ${of.name}`} submit="Save" start={{ institution: of.institution, department: of.department, name: of.name }} onCancel={() => setEditing(false)}
          onSubmit={async (fields) => {
            const saved = await act(() => analytics.changeProgramme(of.id, fields), "The programme was saved.");
            if (saved) setEditing(false);
            return saved;
          }} />
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="min-w-0 break-words text-sm text-slate-700"><b className="font-semibold text-slate-900">{of.name}</b>, {of.department}, {of.institution}</p>
          <span className="flex flex-wrap gap-2">
            <button type="button" className={small} aria-label={`Download the attainment of ${of.name}`}
              onClick={() => void act(() => analytics.download(of.id, filter), "The report was downloaded.", false)}>Download CSV</button>
            <button type="button" className={small} aria-label={`Change ${of.name}`} onClick={() => setEditing(true)}>Change</button>
            <ConfirmButton label="Delete" name={`Delete ${of.name}`} title={`Delete ${of.name}?`} confirm="Delete the programme"
              onConfirm={() => void act(() => analytics.removeProgramme(of.id), "The programme was deleted.")}>
              <p>This is only possible while no course plan belongs to it. Course plans, marks and results do not change.</p>
            </ConfirmButton>
          </span>
        </div>
      )}
      {data ? <Overview of={data} filtered={!!(filter.academic_year || filter.semester)} /> : <LoadState what="the programme" error={error} retry={() => void reload()} />}
    </section>
  );
}

/** PO and PSO attainment over the account's own course plans of one programme. */
export function ProgrammeCard({ programmes, filter, changed }: { programmes: Programme[]; filter: TermFilter; changed: () => void }) {
  const [chosen, setChosen] = useState("");
  const [message, setMessage] = useState<{ text: string; refused: boolean } | null>(null);
  const shown = programmes.find((p) => p.id === chosen) ?? programmes[0];
  async function act(write: () => Promise<unknown>, done: string, reload = true): Promise<boolean> {
    setMessage(null);
    try {
      await write();
      setMessage({ text: done, refused: false });
      if (reload) changed();
      return true;
    } catch (e) {
      setMessage({ text: e instanceof Error ? e.message : "The change was refused.", refused: true });
      return false;
    }
  }
  return (
    <Card className="mb-6">
      <CardHeader title="PO and PSO attainment of a programme" subtitle="Over your own course plans of it. Direct attainment only: from assessments, without surveys." />
      <CardBody className="space-y-5">
        {programmes.length > 1 && (
          <label className="block max-w-xl text-sm font-medium text-slate-700">Programme
            <select className={input} value={shown.id} onChange={(e) => setChosen(e.target.value)}>
              {programmes.map((p) => <option key={p.id} value={p.id}>{p.name}, {p.department}, {p.institution}</option>)}
            </select>
          </label>
        )}
        {shown ? <OneProgramme key={shown.id} of={shown} filter={filter} act={act} />
          : <p className="text-sm text-slate-600">You have no programme yet. Add the degree programme your courses belong to, then choose it on the page of each course plan.</p>}
        <p role={message?.refused ? "alert" : "status"} className={`text-sm ${message?.refused ? "text-rose-700" : "text-emerald-800"}`}>{message?.text}</p>
        <div className="border-t border-slate-100 pt-4">
          <h3 className="mb-2 text-sm font-semibold text-slate-900">Add a programme</h3>
          <ProgrammeForm label="Add a programme" submit="Add" start={EMPTY} onSubmit={(fields) => act(async () => setChosen((await analytics.createProgramme(fields)).id), `Added ${fields.name}.`)} />
        </div>
      </CardBody>
    </Card>
  );
}
