/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { use, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, FileUp, Loader2 } from "lucide-react";
import { AppShell } from "../../../components/AppShell";
import { SessionBar } from "../../../components/SessionBar";
import { Card, CardBody, CardHeader } from "../../../components/ui/Card";
import { Badge } from "../../../components/ui/Badge";
import { StudentNotices } from "../../../components/StudentNotices";
import { wf, type MyAssessment, type StudentNotice } from "../../../lib/workflowApi";
import { pauseText, uploadsLabel } from "../../../lib/studentUploads";

const ACCEPT = ".pdf,.docx,.png,.jpg,.jpeg";

/** One assigned assessment: instructions, the questions when the owner shows them, and the student's own upload. */
export default function StudentAssessment({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [a, setA] = useState<MyAssessment | null>(null);
  const [notices, setNotices] = useState<StudentNotice[]>([]);
  const [error, setError] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const lastSheet = a?.submissions[a.submissions.length - 1]?.id;

  const load = useCallback(async () => {
    try {
      const [mine, told] = await Promise.all([wf.myAssessment(id), wf.myNotices()]);
      setA(mine); setNotices(told.filter((n) => n.assessment_id === id)); setError("");
    }
    catch (e) { setError(e instanceof Error ? e.message : "Could not load the assessment."); }
  }, [id]);
  useEffect(() => { void load(); }, [load]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file || !a) return;
    setBusy(true); setError(""); setDone(false);
    try {
      await wf.uploadMine(id, file, a);
      setDone(true);
      setFile(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The upload was refused.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell role="student" title={a?.title ?? "Assessment"} subtitle={a?.subject}>
      <SessionBar role="student" />
      <Link href="/student" className="mb-4 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-700">
        <ArrowLeft size={14} /> Dashboard
      </Link>
      {error && <p role="alert" className="mb-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
      {done && <p role="status" className="mb-4 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">
        Your answer sheet was received. Your faculty will check it and mark it; your result appears here once they publish it.</p>}
      {!a ? (!error && <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={16} className="animate-spin" /> Loading…</p>) : (
        <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
          <div className="space-y-6">
            <StudentNotices notices={notices} withTitle={false} />
            <Card>
              <CardHeader title="Instructions" />
              <CardBody>
                {a.instructions
                  ? <p className="whitespace-pre-line text-sm text-slate-700" data-testid="instructions">{a.instructions}</p>
                  : <p className="text-sm text-slate-500">Your faculty has not added instructions.</p>}
              </CardBody>
            </Card>
            <Card>
              <CardHeader title="Questions" />
              <CardBody>
                {a.questions_available && a.questions?.length ? (
                  <ol className="space-y-3 text-sm" data-testid="questions">
                    {a.questions.map((q) => (
                      <li key={q.id}>
                        <p className="font-medium text-slate-800">{q.id} <span className="font-normal text-slate-500">({q.max_marks ?? "?"} marks)</span></p>
                        <p className="whitespace-pre-line text-slate-700">{q.text}</p>
                      </li>
                    ))}
                  </ol>
                ) : <p className="text-sm text-slate-500">Your faculty has not made the questions available here.</p>}
              </CardBody>
            </Card>
          </div>
          <div className="space-y-6">
            <Card>
              <CardHeader title="Your answer sheet" subtitle={uploadsLabel(a)} />
              <CardBody>
                {a.can_upload ? (
                  <form onSubmit={submit} className="space-y-3">
                    {a.replacement && <p className="text-sm text-slate-700" data-testid="replacement">
                      This sheet will count <b>instead of</b> your earlier one, which is kept. If you send none, the earlier one counts.</p>}
                    <label className="block text-sm text-slate-700">PDF, Word (.docx), PNG or JPEG. You can upload once.
                      <input aria-label="Answer sheet file" className="mt-2 block w-full text-sm" type="file" accept={ACCEPT} required
                        onChange={(e) => setFile(e.target.files?.[0] ?? null)} disabled={busy} />
                    </label>
                    <button type="submit" disabled={!file || busy}
                      className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50">
                      {busy ? <Loader2 size={15} className="animate-spin" /> : <FileUp size={15} />} {busy ? "Uploading…" : "Submit answer sheet"}
                    </button>
                  </form>
                ) : a.submissions.length === 0 || a.replacement ? (
                  <p className="text-sm text-slate-500" data-testid="no-upload">{a.uploads === "paused" || a.replacement ? pauseText(a) : "You cannot upload here at the moment."}</p>
                ) : null}
                {a.submissions.length > 0 && (
                  <ul className="mt-2 divide-y divide-slate-100 text-sm" data-testid="my-submissions">
                    {a.submissions.map((s) => (
                      <li key={s.id} className="py-2">
                        <p className="break-words font-medium text-slate-800">{s.filename}</p>
                        <p className="text-xs text-slate-500">
                          {new Date(s.submitted_at).toLocaleString()} · {s.by_you ? "uploaded by you" : "uploaded by your faculty"}
                        </p>
                        <Badge variant={s.published ? "live" : "neutral"} className="mt-1">{s.status}</Badge>
                        {a.submissions.length > 1 && s.id === lastSheet && <Badge variant="live" className="ml-2 mt-1">Current sheet</Badge>}
                        {s.published && <Link href="/student/workflow" className="ml-2 text-xs font-medium text-indigo-600 hover:underline">See your marks →</Link>}
                      </li>
                    ))}
                  </ul>
                )}
              </CardBody>
            </Card>
          </div>
        </div>
      )}
    </AppShell>
  );
}
