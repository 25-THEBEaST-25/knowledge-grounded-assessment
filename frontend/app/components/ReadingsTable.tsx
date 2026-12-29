import { Badge } from "./ui/Badge";
import type { CriterionView, ReadingView } from "../lib/workflowApi";

const pct = (n: number) => `${Math.round(n * 100)}%`;

const statusVariant = (s: string) =>
  s === "SATISFIED"
    ? "live"
    : s === "PARTIAL"
      ? "review"
      : s === "UNCERTAIN"
        ? "neutral"
        : "danger";

const label = "mt-2 text-xs font-semibold uppercase tracking-wide text-slate-500";

/** What one reading says about one criterion: status, the student's words, the model's reasoning and its sources, which must
 * not be confused. `testId`: the criterion's code, where the page shows it once. `byRules`: no AI was asked (a choice question). */
export function JudgedEvidence({ evidence: e, testId, byRules = false }: { evidence: Omit<ReadingView["criteria"][number], "code">; testId?: string; byRules?: boolean }) {
  const id = (what: string) => testId && `${what}-${testId}`;
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={statusVariant(e.status)}>{e.status}</Badge>
        {!byRules && <span className="font-medium text-slate-800">{pct(e.confidence)} confidence</span>}
      </div>
      <p className={label}>{e.seen ? "What the AI says it sees in the picture" : byRules ? "The student's answer, as it was read" : "Student's words, as quoted by the AI"}</p>
      {e.seen ? (
        <p className="mt-1 text-sm leading-6 text-slate-950" data-testid={id("seen")}>
          {e.text || "Nothing visible concerns this criterion."} <span className="text-slate-700">Check it against the sheet.</span>
        </p>
      ) : e.text ? (
        <blockquote className="mt-1 whitespace-pre-wrap border-l-2 border-slate-300 pl-2 text-sm leading-6 text-slate-950" data-testid={id("quote")}>{e.text}</blockquote>
      ) : (
        <p className="mt-1 text-sm text-slate-600">None quoted.</p>
      )}
      {e.quote_in_answer === false && (
        <p className="mt-1" data-testid={id("quote-check")}><Badge variant="danger">Not found in the answer: check it against the sheet</Badge></p>
      )}
      {e.quote_in_answer === true && !byRules && <p className="mt-1 text-xs text-emerald-700" data-testid={id("quote-check")}>Found in the answer text</p>}
      {e.rationale && (
        <>
          <p className={label}>{byRules ? "Compared by fixed rules" : "AI reasoning (generated, not evidence)"}</p>
          <p className="mt-1 text-sm italic leading-6 text-slate-700" data-testid={id("rationale")}>{e.rationale}</p>
        </>
      )}
      {e.source_refs.length > 0 && (
        <p className="mt-2 break-words text-xs leading-5 text-slate-800"><strong>Approved sources it relied on:</strong> {e.source_refs.join(", ")}</p>
      )}
    </>
  );
}

/** The two separate AI readings of one answer side by side, one row per rubric criterion. It shows no marks: where the
 * readings differ nobody has proposed any, and a person decides. */
export function ReadingsTable({ criteria, readings, differ }: { criteria: CriterionView[]; readings: ReadingView[]; differ: string[] }) {
  return (
    <div className="relative overflow-x-auto" role="region" aria-label="Both AI readings, scrollable" tabIndex={0}>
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
                      <div key={i} className="mb-3"><JudgedEvidence evidence={e} /></div>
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
