import type { Distribution } from "../lib/coursePlans";
import { counted, percentText } from "../lib/words";
import { Bar } from "./ui/Bar";

const FIGURES = [["mean", "Mean"], ["median", "Median"], ["min", "Lowest"], ["max", "Highest"]] as const;

/** Where the band above starts: 69.96 % is in "60 to <70%" and is not shown as 70%. */
const nextBand = (percent: number) => (Math.floor(percent / 10) + 1) * 10;

/** How many published results are in each band of ten percent, and how each question went. No names. */
export function DistributionView({ of, showAssessment }: { of: Distribution; showAssessment: boolean }) {
  const most = Math.max(...of.bands.map((b) => b.count));
  const left = of.unpublished > 0 && `${counted(of.unpublished, "answer sheet")} without a published result ${of.unpublished === 1 ? "is" : "are"} not counted.`;
  const absent = of.without_sheet > 0 && `${counted(of.without_sheet, "student")} on the roster ${of.without_sheet === 1 ? "has" : "have"} no answer sheet and ${of.without_sheet === 1 ? "is" : "are"} not counted.`;
  if (of.results === 0) return <p className="text-sm text-slate-600">No data: there is no published result yet. {left} {absent}</p>;
  return (
    <div className="space-y-5">
      <p className="text-sm text-slate-600">
        {counted(of.results, "published result")}. {left} {absent} {of.without_percent > 0 && `${counted(of.without_percent, "result")} without a total or a maximum ${of.without_percent === 1 ? "has" : "have"} no percentage.`}
      </p>
      {of.mean !== null && (
        <>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {FIGURES.map(([key, name]) => (
              <div key={key}><dt className="text-xs text-slate-500">{name}</dt><dd className="text-lg font-semibold text-slate-900">{percentText(of[key] ?? 0, nextBand(of[key] ?? 0))}</dd></div>
            ))}
          </dl>
          <table className="w-full max-w-xl text-left text-sm">
            <caption className="mb-1 text-left text-sm font-semibold text-slate-900">Results in each band</caption>
            <thead className="sr-only"><tr><th scope="col">Percent of the marks</th><th scope="col">Results</th></tr></thead>
            <tbody>
              {of.bands.map((b) => (
                <tr key={b.from} title={`${b.from} to ${b.to}%: ${counted(b.count, "result")}`}>
                  <th scope="row" className="w-28 whitespace-nowrap py-1 pr-3 font-normal tabular-nums text-slate-600">{b.to === 100 ? "90 to 100%" : `${b.from} to <${b.to}%`}</th>
                  <td className="py-1"><span className="flex items-center gap-3"><Bar value={b.count} max={most} /><span className="w-8 shrink-0 tabular-nums text-slate-900">{b.count}</span></span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      <table className="w-full max-w-3xl text-left text-sm">
        <caption className="mb-1 text-left text-sm font-semibold text-slate-900">Mean of each question</caption>
        <thead className="text-xs text-slate-500">
          <tr><th scope="col" className="py-1 pr-3 font-medium">Question</th><th scope="col" className="w-1/2 py-1 pr-3 font-medium">Mean</th><th scope="col" className="py-1 text-right font-medium">Answers</th></tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {of.questions.map((q) => (
            <tr key={q.id}>
              <th scope="row" title={q.text} className="break-words py-1.5 pr-3 font-medium text-slate-900">{q.question}{showAssessment && <span className="block text-xs font-normal text-slate-500">{q.assessment}</span>}</th>
              <td className="py-1.5 pr-3">{q.mean_percent === null ? <span className="text-slate-600">No data</span>
                : <span className="flex items-center gap-3"><Bar value={q.mean_percent} max={100} /><span className="w-14 shrink-0 tabular-nums text-slate-900">{percentText(q.mean_percent, nextBand(q.mean_percent))}</span></span>}</td>
              <td className="py-1.5 text-right tabular-nums text-slate-800">{q.answers}{q.without_percent > 0 && <span className="block text-xs text-slate-500">{q.without_percent} without marks</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
