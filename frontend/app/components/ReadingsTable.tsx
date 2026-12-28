import { Badge } from "./ui/Badge";
import type { CriterionView, ReadingView } from "../lib/workflowApi";

const pct = (n: number) => `${Math.round(n * 100)}%`;

export const statusVariant = (s: string) =>
  s === "SATISFIED"
    ? "live"
    : s === "PARTIAL"
      ? "review"
      : s === "UNCERTAIN"
        ? "neutral"
        : "danger";

/** The two separate AI readings of one answer side by side, one row per rubric criterion. It shows no marks: where the
 * readings differ nobody has proposed any, and a person decides. */
export function ReadingsTable({ criteria, readings, differ }: { criteria: CriterionView[]; readings: ReadingView[]; differ: string[] }) {
  return (
    <div className="overflow-x-auto" role="region" aria-label="Both AI readings, scrollable" tabIndex={0}>
      <table className="w-full text-sm" data-testid="readings">
        <caption className="sr-only">The two AI readings of this answer, by rubric criterion</caption>
        <thead className="text-left font-semibold text-slate-950">
          <tr className="border-b-2 border-slate-300">
            <th scope="col" className="py-3 pr-3">Criterion</th>
            {readings.map((x) => <th scope="col" key={x.reading} className="py-3 pr-3">Reading {x.reading}</th>)}
          </tr>
        </thead>
        <tbody>
          {criteria.map((c) => {
            const differs = differ.includes(c.code);
            return (
              <tr key={c.code} data-testid={`readings-${c.code}`} className={`border-b border-slate-200 align-top ${differs ? "bg-amber-50" : ""}`}>
                <th scope="row" className="py-3 pr-3 text-left font-normal leading-6 text-slate-950">
                  <strong>{c.code}</strong> {c.description} <span className="whitespace-nowrap">(max {c.max_marks})</span>
                  <span className="mt-1 block">
                    {differs ? <Badge variant="review">Readings differ</Badge> : <span className="text-xs text-slate-700">Same in both</span>}
                  </span>
                </th>
                {readings.map((x) => (
                  <td key={x.reading} className="min-w-40 py-3 pr-3 leading-6 text-slate-900">
                    {x.criteria.filter((e) => e.code === c.code).map((e, i) => (
                      <div key={i} className="mb-2">
                        <Badge variant={statusVariant(e.status)}>{e.status}</Badge>{" "}
                        <span className="text-xs text-slate-800">{pct(e.confidence)} confidence</span>
                        {e.text ? (
                          <blockquote className="mt-1 whitespace-pre-wrap border-l-2 border-slate-300 pl-2 text-slate-950">{e.text}</blockquote>
                        ) : (
                          <p className="mt-1 text-slate-600">No words quoted.</p>
                        )}
                        {e.quote_in_answer === false && (
                          <p className="mt-1"><Badge variant="danger">Not found in the answer: check it against the sheet</Badge></p>
                        )}
                        {e.rationale && (
                          <p className="mt-1 text-slate-700">
                            <span className="text-xs font-semibold">AI reasoning (generated, not evidence):</span>{" "}
                            <span className="italic">{e.rationale}</span>
                          </p>
                        )}
                        {e.source_refs.length > 0 && <p className="mt-1 text-xs text-slate-800">Approved sources: {e.source_refs.join(", ")}</p>}
                      </div>
                    ))}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
