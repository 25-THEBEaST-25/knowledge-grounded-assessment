"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ClipboardList, FileClock, GraduationCap, Percent } from "lucide-react";
import { StatTile } from "./ui/StatTile";
import { wf, type FacultyOverviewNumbers } from "../lib/workflowApi";
import { percentText } from "../lib/words";

/** What the signed-in faculty member's assessments add up to, counted by the server: when the page opens, when the
 * person returns to its tab, and when `changes` does. If that fails, only this section says so. */
export function FacultyOverview({ changes }: { changes: number }) {
  const [numbers, setNumbers] = useState<FacultyOverviewNumbers | "loading" | "failed">("loading");
  const asked = useRef(0);
  const load = useCallback(async () => {
    const mine = ++asked.current;
    const answer = await wf.facultyOverview().catch(() => "failed" as const);
    if (mine === asked.current) setNumbers(answer); // a slow earlier answer never replaces a later one
  }, []);
  useEffect(() => { void load(); }, [load, changes]);
  useEffect(() => {
    const returned = () => { if (document.visibilityState === "visible") void load(); };
    document.addEventListener("visibilitychange", returned);
    return () => document.removeEventListener("visibilitychange", returned);
  }, [load]);

  return (
    <section aria-labelledby="your-numbers" className="mb-6">
      <h2 id="your-numbers" className="mb-3 text-base font-semibold text-slate-900">Your numbers</h2>
      {numbers === "failed" ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <p role="status">These numbers could not be loaded. The rest of the page does not need them.</p>
          <button type="button" onClick={() => void load()} className="font-semibold text-indigo-700 underline">Try again</button>
        </div>
      ) : (
        <Cards numbers={numbers === "loading" ? null : numbers} />
      )}
    </section>
  );
}

/** null: still loading. The cards keep their place, so the form below does not move under the pointer. */
function Cards({ numbers }: { numbers: FacultyOverviewNumbers | null }) {
  const value = (of: (n: FacultyOverviewNumbers) => React.ReactNode) =>
    numbers ? of(numbers) : <><span aria-hidden="true">…</span><span className="sr-only">Loading</span></>;
  return (
    <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
      <StatTile label="Assessments" icon={ClipboardList} tone="slate" value={value((n) => n.assessments)}
        hint="The ones you own or grade. The other numbers here are about these." />
      <StatTile label="Answer sheets waiting" icon={FileClock} tone="amber" value={value((n) => n.sheets_waiting)}
        hint={<>Current sheets that are not published and need a person next. {numbers
          ? `Includes sheets that only need publishing: ${numbers.waiting_to_publish}.` : "Includes sheets that only need publishing."}</>} />
      <StatTile label="Published results" icon={GraduationCap} tone="indigo" value={value((n) => n.results_published || "None yet")}
        hint="Of students' current answer sheets. Students can see them now." />
      <StatTile label="Average of published results" icon={Percent} tone="emerald" value={value(average)}
        hint="The mean of the percentages of those results. Every result counts the same." />
    </div>
  );
}

function average(n: FacultyOverviewNumbers) {
  if (n.mean_percent !== null) return percentText(n.mean_percent);
  // A published result without a total or a maximum has no percentage: then there are results, but no mean.
  return n.results_published ? "Not available" : <span className="block text-base leading-snug">No results to average yet</span>;
}
