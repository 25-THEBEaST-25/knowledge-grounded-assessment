/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { BookOpen, ClipboardList, GraduationCap, Loader2 } from "lucide-react";
import { AppShell } from "../components/AppShell";
import { SessionBar } from "../components/SessionBar";
import { Card, CardBody, CardHeader } from "../components/ui/Card";
import { EmptyState } from "../components/ui/EmptyState";
import { StatTile } from "../components/ui/StatTile";
import { StudentNotices } from "../components/StudentNotices";
import { StudentProgress } from "../components/StudentProgress";
import { wf, type MyAssessment, type StudentNotice, type StudentResult } from "../lib/workflowApi";
import { uploadsLabel } from "../lib/studentUploads";
import { useAccount } from "../lib/session";

/** The student's own published results, from the server. Nothing here is computed from AI proposals. */
export default function StudentDashboard() {
  const { me, loading } = useAccount();
  const [rows, setRows] = useState<StudentResult[] | null>(null);
  const [assigned, setAssigned] = useState<MyAssessment[] | null>(null);
  const [notices, setNotices] = useState<StudentNotice[]>([]);
  const [err, setErr] = useState("");
  const load = useCallback(async () => {
    try {
      const [results, mine, told] = await Promise.all([wf.myResults(), wf.myAssessments(), wf.myNotices()]);
      setRows(results); setAssigned(mine); setNotices(told); setErr("");
    } catch (e) { setRows(null); setErr(e instanceof Error ? e.message : "Failed to load your dashboard."); }
  }, []);
  useEffect(() => { if (me?.role === "student") void load(); }, [load, me]);

  const totals = rows?.reduce((a, r) => ({ got: a.got + r.final_total, max: a.max + r.max_total }), { got: 0, max: 0 });

  return (
    <AppShell role="student" title="Dashboard" subtitle="Your assessments and published results. Marks appear only after your faculty has reviewed and published them.">
      <SessionBar role="student" />
      {err && <p role="alert" className="mb-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{err}</p>}
      {loading || (me?.role === "student" && rows === null && !err) ? (
        <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading…</p>
      ) : rows && assigned && (
        <>
          <div className="mb-6 grid gap-4 sm:grid-cols-3">
            <StatTile label="Assessments" value={assigned.length} icon={ClipboardList} tone="slate" />
            <StatTile label="Published results" value={rows.length} icon={GraduationCap} tone="indigo" />
            <StatTile label="Marks across them" value={totals && totals.max ? `${totals.got}/${totals.max}` : "—"} icon={BookOpen} tone="emerald" />
          </div>
          <StudentNotices notices={notices} />
          <Card className="mb-6">
            <CardHeader title="My assessments" subtitle="Assessments your faculty has assigned you." />
            <CardBody>
              {assigned.length === 0 ? (
                <EmptyState icon={ClipboardList} title="No assessments yet" description="An assessment appears here once your faculty adds your roll number to it." />
              ) : (
                <ul className="divide-y divide-slate-100 text-sm" data-testid="my-assessments">
                  {assigned.map((a) => (
                    <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 py-3">
                      <Link href={`/student/assessments/${a.id}`} className="font-medium text-indigo-700 hover:underline">{a.title}</Link>
                      <span className="text-xs text-slate-500">
                        {a.subject} · {a.submissions.length ? a.submissions[a.submissions.length - 1].status : `Uploads: ${uploadsLabel(a)}`}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </CardBody>
          </Card>
          <Card>
            <CardHeader title="Recent results" action={<Link href="/student/workflow" className="text-sm font-medium text-indigo-600 hover:underline">All results →</Link>} />
            <CardBody>
              {rows.length === 0 ? (
                <EmptyState icon={BookOpen} title="No published results yet" description="AI-proposed marks are never shown until faculty finalise them." />
              ) : (
                <ul className="divide-y divide-slate-100 text-sm" data-testid="dashboard-results">
                  {rows.map((r, i) => (
                    <li key={i} className="flex items-center justify-between py-3">
                      <span className="font-medium text-slate-800">{r.assessment}</span>
                      <span className="text-slate-600">{r.final_total}/{r.max_total}</span>
                    </li>
                  ))}
                </ul>
              )}
            </CardBody>
          </Card>
          <StudentProgress />
        </>
      )}
    </AppShell>
  );
}
