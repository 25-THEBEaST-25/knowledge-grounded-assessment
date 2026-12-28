"use client";

import { useId, useState } from "react";
import type { Term } from "../lib/coursePlans";
import { input, small } from "./course-plan/shared";

/** The academic year and semester as faculty write them. No calendar and no example values: both are the college's. */
export function TermForm({ term, label, onSave }: { term: Term; label: string; onSave: (term: Term) => Promise<unknown> }) {
  const [draft, setDraft] = useState({ academic_year: term.academic_year ?? "", semester: term.semester ?? "" });
  const [busy, setBusy] = useState(false);
  const hint = useId();
  const unchanged = draft.academic_year === (term.academic_year ?? "") && draft.semester === (term.semester ?? "");
  return (
    <form aria-label={label} autoComplete="off" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      await onSave({ academic_year: draft.academic_year.trim() || null, semester: draft.semester.trim() || null });
      setBusy(false);
    }}>
      <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end">
        <label className="text-sm font-medium text-slate-700">Academic year
          <input className={input} maxLength={30} aria-describedby={hint} value={draft.academic_year} onChange={(e) => setDraft({ ...draft, academic_year: e.target.value })} />
        </label>
        <label className="text-sm font-medium text-slate-700">Semester
          <input className={input} maxLength={30} aria-describedby={hint} value={draft.semester} onChange={(e) => setDraft({ ...draft, semester: e.target.value })} />
        </label>
        <button type="submit" disabled={busy || unchanged} className={`${small} h-10 justify-self-start`}>Save term</button>
      </div>
      <p id={hint} className="mt-1 text-xs text-slate-500">
        Write a term the same way everywhere: a plan covers the assessments with the same academic year and semester. Capitals and spaces do not matter. Leave both empty for no term.
      </p>
    </form>
  );
}
