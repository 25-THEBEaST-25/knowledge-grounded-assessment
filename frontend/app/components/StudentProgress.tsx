/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronRight } from "lucide-react";
import { Card, CardBody, CardHeader } from "./ui/Card";
import { wf, type ProgressResult } from "../lib/workflowApi";

const percentText = (percent: number | null) => (percent === null ? "No percentage" : `${Math.round(percent * 10) / 10}%`);
const marksText = (marks: number | null, max: number) => (marks === null ? "No marks recorded" : `${marks} of ${max} marks`);

/**
 * A name, its marks and percentage, and a bar as long as the percentage. The bar repeats the text beside it, so it is
 * hidden from screen readers, has one colour whatever the marks (a colour would be a verdict), and is left out when
 * there is no percentage: an empty bar would say 0.
 */
function MarksRow({ name, detail, marks, max, percent }: {
  name: React.ReactNode; detail: React.ReactNode; marks: number | null; max: number; percent: number | null;
}) {
  return (
    <span className="grid min-w-0 flex-1 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 sm:grid-cols-[minmax(0,1fr)_12rem_7rem]">
      <span className="min-w-0 break-words">
        <span className="block font-medium text-slate-800">{name}</span>
        <span className="block text-xs text-slate-500">{detail}</span>
      </span>
      <span className="text-right sm:col-start-3 sm:row-start-1">
        <span className="block font-semibold tabular-nums text-slate-900">{percentText(percent)}</span>
        <span className="block text-xs tabular-nums text-slate-500">{marksText(marks, max)}</span>
      </span>
      {percent !== null && (
        <span aria-hidden className="col-span-2 block h-2 rounded-r bg-indigo-100 sm:col-span-1 sm:col-start-2 sm:row-start-1 forced-colors:border-b">
          <span className="block h-full rounded-r bg-indigo-600 forced-colors:bg-[CanvasText] forced-colors:forced-color-adjust-none" style={{ width: `${Math.min(100, Math.max(0, percent))}%` }} />
        </span>
      )}
    </span>
  );
}

/** The student's own published results as percentages, oldest answer sheet first, each opening to its questions. Only current
 * sheets count: a result published for an earlier sheet can still be listed elsewhere on the page, so the texts say which. */
export function StudentProgress() {
  const [rows, setRows] = useState<ProgressResult[] | null>(null);
  const [err, setErr] = useState("");
  const section = useRef<HTMLElement>(null);
  const load = useCallback(async () => {
    try { setRows((await wf.myProgress()).results); setErr(""); return true; }
    catch (e) { setErr(e instanceof Error ? e.message : "Unknown error."); return false; }
  }, []);
  useEffect(() => { void load(); }, [load]);
  /** The button disappears when it worked: keep the keyboard here rather than at the top of the page. */
  async function retry() { if (await load()) section.current?.focus(); }

  return (
    <section ref={section} tabIndex={-1} aria-label="My progress" className="mt-6 rounded-2xl focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600">
      <Card>
        <CardHeader title="My progress" subtitle={rows?.length ? "The published results of your current answer sheets as percentages, in the order the sheets were uploaded. Open one to see each question. A full bar is full marks." : undefined} />
        <CardBody>
          {err && (
            <div className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">
              <p role="alert">Your progress could not be loaded. The rest of this page is not affected. ({err})</p>
              <button type="button" onClick={() => void retry()} className="mt-2 font-medium underline">Try again</button>
            </div>
          )}
          {!rows && !err && <p className="text-sm text-slate-500">Loading…</p>}
          {rows?.length === 0 && <p className="text-sm text-slate-600">Percentages appear here when the result of your current answer sheet is published.</p>}
          {!!rows?.length && <ol className="divide-y divide-slate-100 text-sm">
            {rows.map((r) => (
              <li key={r.assessment_id} data-testid="progress-assessment">
                <details className="group" open={rows.length === 1}>
                  <summary className="-mx-2 flex cursor-pointer list-none items-center gap-3 rounded-lg px-2 py-3 focus-visible:outline-2 focus-visible:outline-indigo-600 [&::-webkit-details-marker]:hidden">
                    <ChevronRight size={16} aria-hidden className="shrink-0 text-slate-500 group-open:rotate-90" />
                    <MarksRow name={r.assessment} detail={`${r.subject} · uploaded ${new Date(r.submitted_at).toLocaleDateString()}`}
                      marks={r.final_total} max={r.max_total} percent={r.percent} />
                  </summary>
                  <ul className="mb-3 divide-y divide-slate-100 border-t border-slate-100 pl-7">
                    {r.questions.map((q) => (
                      <li key={q.question} className="flex py-3">
                        <MarksRow name={q.question} detail={q.question_text} marks={q.final_marks} max={q.max_marks} percent={q.percent} />
                      </li>
                    ))}
                  </ul>
                </details>
              </li>
            ))}
          </ol>}
        </CardBody>
      </Card>
    </section>
  );
}
