import Link from "next/link";
import { Layers } from "lucide-react";
import type { ComparedCourse, Comparison } from "../../lib/analytics";
import { termText } from "../../lib/coursePlans";
import { counted, percentText } from "../../lib/words";
import { Badge } from "../ui/Badge";
import { Bar } from "../ui/Bar";
import { Card, CardBody, CardHeader } from "../ui/Card";
import { EmptyState } from "../ui/EmptyState";
import { Pages } from "../ui/Pages";

const WHY = { rule_not_set: "rule not set", no_questions: "no question mapped", no_data: "no data", weights_incomplete: "assessment weights incomplete" };

function Course({ of }: { of: ComparedCourse }) {
  return (
    <li className="grid gap-x-8 gap-y-3 py-4 text-sm md:grid-cols-[minmax(0,1fr)_15rem]" data-testid="compared-course">
      <div className="min-w-0">
        <Link href={`/faculty/course-plans/${of.plan_id}`} className="break-words font-medium text-indigo-700 hover:underline">{of.subject.code} {of.subject.name}</Link>
        <p className="text-slate-600">{termText(of)}{of.programme && `, ${of.programme}`}</p>
        <ul aria-label={`CO levels of ${of.subject.code}, ${termText(of)}`} className="mt-2 flex flex-wrap gap-2">
          {of.outcomes.map((o) => (
            <li key={o.id}><Badge variant={o.status !== "calculated" ? "neutral" : o.level === 0 ? "danger" : "live"}>{o.code}: {o.status === "calculated" ? `level ${o.level} (${o.students === null ? "weighted mean of its assessments" : `${o.reached} of ${counted(o.students, "student")}`})` : WHY[o.status]}</Badge></li>
          ))}
          {of.outcomes.length === 0 && <li className="text-slate-500">No course outcomes yet</li>}
        </ul>
      </div>
      <div>
        <p className="text-xs text-slate-500">Mean of the published results</p>
        {of.mean_percent === null ? <p className="text-slate-600">No data</p> : (
          <p className="flex items-center gap-3"><Bar value={of.mean_percent} max={100} /><b className="w-14 shrink-0 font-semibold tabular-nums text-slate-900">{percentText(of.mean_percent)}</b></p>
        )}
        <p className="text-xs text-slate-500">{counted(of.results, "published result")} in {counted(of.assessments, "assessment")}</p>
      </div>
    </li>
  );
}

export function ComparisonCard({ of, filtered, onPage }: { of: Comparison; filtered: boolean; onPage: (page: number) => void }) {
  return (
    <Card className="mb-6">
      <CardHeader title="Your courses side by side" subtitle="Each course plan has its own papers and its own rule, so a difference between two courses is not by itself a difference between two classes." />
      <CardBody>
        {of.total === 0 ? (
          <EmptyState icon={Layers} title={filtered ? "No course plan in this term" : "No course plans yet"}
            description={filtered ? "Choose another year or semester above." : "A course plan holds the outcomes of a subject you teach."}
            action={filtered ? undefined : <Link href="/faculty/course-plans" className="text-sm font-medium text-indigo-700 hover:underline">Go to course plans</Link>} />
        ) : <ul aria-label="Your courses" className="divide-y divide-slate-100">{of.rows.map((c) => <Course key={c.plan_id} of={c} />)}</ul>}
        <Pages page={of.page} size={of.page_size} total={of.total} onPage={onPage} what="courses" />
      </CardBody>
    </Card>
  );
}
