/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { use, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Play,
  RefreshCw,
  Upload,
} from "lucide-react";
import { AppShell } from "../../../components/AppShell";
import { AssessmentTermCard } from "../../../components/AssessmentTermCard";
import { SessionBar } from "../../../components/SessionBar";
import { DistributionView } from "../../../components/DistributionView";
import { LoadState } from "../../../components/ui/LoadState";
import { StudentsCard } from "../../../components/StudentsCard";
import { TeamCard } from "../../../components/TeamCard";
import { Card, CardBody, CardHeader } from "../../../components/ui/Card";
import { Badge } from "../../../components/ui/Badge";
import { coursePlans } from "../../../lib/coursePlans";
import { useLoaded } from "../../../lib/useLoaded";
import {
  wf,
  type AssessmentDetail,
  type ContentLock,
  type Criterion,
  type Dashboard,
  type Item,
} from "../../../lib/workflowApi";

const KINDS: [string, string][] = [
  ["question_paper", "Question paper"],
  ["model_answer", "Model answers"],
  ["rubric", "Marking scheme / rubric"],
  ["reference", "Reference notes (optional)"],
];

const ACTIVE = ["PROCESSING", "EVALUATING"];

const inputClass =
  "block w-full min-w-0 rounded-lg border border-slate-400 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-700 shadow-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-100 disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-700";

const fileInputClass =
  "block w-full min-w-0 cursor-pointer rounded-lg border border-slate-300 bg-white text-sm text-slate-800 file:mr-3 file:cursor-pointer file:rounded-l-lg file:border-0 file:border-r file:border-slate-300 file:bg-indigo-50 file:px-3 file:py-2 file:font-medium file:text-indigo-700 hover:file:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-60";

interface ItemProps {
  id: string;
  item: Item;
  lock: ContentLock;
  /** The owner. Graders read the same fields. */
  canEdit: boolean;
  onEdited: (item: string, edited: boolean) => void;
  onSaved: () => void;
}

function ItemFields({ id, item, lock, canEdit, onEdited, onSaved }: ItemProps) {
  const locked = lock.questions_shown || lock.results_published || lock.answered;
  const [text, setText] = useState(item.text);
  const [marks, setMarks] = useState(item.max_marks?.toString() ?? "");
  const [marksReason, setMarksReason] = useState("");
  const needsReason = item.marked && marks.trim() !== "" && Number(marks) !== item.max_marks;
  const [answer, setAnswer] = useState(item.model_answer ?? "");
  const [crit, setCrit] = useState<Criterion[]>(item.rubric ?? []);
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  const edited = text !== item.text || marks !== (item.max_marks?.toString() ?? "") || answer !== (item.model_answer ?? "")
    || JSON.stringify(crit) !== JSON.stringify(item.rubric ?? []);
  useEffect(() => {
    onEdited(item.id, edited);
    return () => onEdited(item.id, false);
  }, [item.id, edited, onEdited]);

  async function save() {
    setSaving(true);
    try {
      await wf.editItem(id, item.id, {
        text,
        model_answer: answer,
        ...(marks.trim() ? { max_marks: Number(marks) } : {}),
        ...(needsReason ? { marks_reason: marksReason } : {}),
        // Only a changed rubric: the server refuses to replace one that graded answers use, even by the same one.
        ...(crit.length && JSON.stringify(crit) !== JSON.stringify(item.rubric) ? { criteria: crit } : {}),
      });
      setErr("");
      onSaved();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  const setC = (i: number, patch: Partial<Criterion>) =>
    setCrit(crit.map((c, j) => (j === i ? { ...c, ...patch } : c)));

  return (
    <fieldset disabled={!canEdit} className="mt-3 min-w-0 space-y-3">
      <legend className="sr-only">{item.full_id}</legend>
      <label className="block text-sm font-medium text-slate-700">
        Question
        <textarea
          rows={2}
          className={inputClass}
          disabled={locked}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </label>

      <label className="block text-sm font-medium text-slate-700">
        Maximum marks
        <input
          type="number"
          min="0"
          className={`${inputClass} mt-1 w-32`}
          disabled={locked}
          value={marks}
          onChange={(e) => setMarks(e.target.value)}
        />
      </label>

      {needsReason && (
        <label className="block rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm font-medium text-amber-950">
          Reason for changing the maximum marks
          <span className="mt-1 block font-normal">
            Answers to this question are already marked. After this change they must be reviewed again before a result
            can be published. Earlier marks stay in the history.
          </span>
          <input
            type="text"
            maxLength={500}
            className={`${inputClass} mt-2`}
            value={marksReason}
            onChange={(e) => setMarksReason(e.target.value)}
          />
        </label>
      )}

      <label className="block text-sm font-medium text-slate-700">
        Model answer
        <textarea
          rows={3}
          className={inputClass}
          value={answer}
          onChange={(e) => setAnswer(e.target.value)}
        />
      </label>

      <fieldset disabled={lock.results_published}>
        <p className="text-sm font-medium text-slate-700">
          Rubric criteria{" "}
          {crit.length === 0 && (
            <span className="text-rose-700">
              (none — this question cannot be auto-graded)
            </span>
          )}
        </p>

        {crit.map((c, i) => (
          <div
            key={i}
            className="mt-2 grid grid-cols-1 items-center gap-2 sm:grid-cols-[minmax(0,1fr)_90px_auto_auto]"
          >
            <input
              aria-label={`Criterion ${i + 1} description`}
              className={inputClass}
              value={c.description}
              onChange={(e) => setC(i, { description: e.target.value })}
            />
            <input
              aria-label={`Criterion ${i + 1} marks`}
              type="number"
              min="0"
              className={inputClass}
              value={c.max_marks}
              onChange={(e) =>
                setC(i, { max_marks: Number(e.target.value) || 0 })
              }
            />
            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={c.partial_credit}
                onChange={(e) =>
                  setC(i, { partial_credit: e.target.checked })
                }
              />
              Partial credit
            </label>
            <button
              type="button"
              className="text-sm font-medium text-rose-700 hover:text-rose-800"
              onClick={() =>
                setCrit(crit.filter((_, j) => j !== i))
              }
            >
              Remove
            </button>
          </div>
        ))}

        <button
          type="button"
          className="mt-3 rounded-lg border border-indigo-200 px-3 py-2 text-sm font-medium text-indigo-700 hover:bg-indigo-50"
          onClick={() =>
            setCrit([
              ...crit,
              { description: "", max_marks: 1, partial_credit: false },
            ])
          }
        >
          + Add criterion
        </button>
      </fieldset>

      {err && <p role="alert" className="text-sm text-rose-700">{err}</p>}

      {canEdit && <button
        type="button"
        disabled={saving || (needsReason && !marksReason.trim())}
        onClick={save}
        className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50"
      >
        {saving ? "Saving…" : "Save (requires re-approval)"}
      </button>}
      {edited && <span className="ml-3 text-sm text-amber-800">Not saved yet</span>}
    </fieldset>
  );
}

function ItemEditor({ item, ...rest }: ItemProps) {
  return (
    <details className="rounded-xl border border-slate-200 bg-white p-3">
      <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-sm font-medium text-slate-800">
        {item.full_id}
        <Badge variant={item.approved ? "live" : "neutral"}>
          {item.approved ? "approved" : "needs approval"}
        </Badge>
        {item.issues.map((issue) => (
          <Badge key={issue} variant="danger">
            {issue}
          </Badge>
        ))}
      </summary>

      {/* Restart the form whenever the saved content changes (e.g. model answers uploaded later): stale fields
          would overwrite it on the next save. */}
      <ItemFields
        key={JSON.stringify([item.text, item.max_marks, item.model_answer, item.rubric])}
        item={item}
        {...rest}
      />
    </details>
  );
}

/** How the class did, read when somebody opens it. */
function Distribution({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  return (
    <Card className="mt-6">
      <CardHeader title="Distribution of results" subtitle="Published results only, in percent of the marks. No names." />
      <CardBody>
        <details onToggle={(e) => setOpen(e.currentTarget.open)}>
          <summary className="cursor-pointer text-sm font-medium text-indigo-700">Show the distribution</summary>
          {open && <div className="mt-4"><LoadedDistribution id={id} /></div>}
        </details>
      </CardBody>
    </Card>
  );
}

function LoadedDistribution({ id }: { id: string }) {
  const { data, error, reload } = useLoaded(useCallback(() => coursePlans.assessmentDistribution(id), [id]));
  return data ? <DistributionView of={data} showAssessment={false} /> : <LoadState what="the distribution" error={error} retry={() => void reload()} />;
}

export default function AssessmentHub({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);

  const [detail, setDetail] = useState<AssessmentDetail | null>(null);
  const [dash, setDash] = useState<Dashboard | null>(null);
  const [msg, setMsg] = useState(""); // what was done
  const [refused, setRefused] = useState(""); // what was not
  const shown = useRef<HTMLDivElement>(null);
  const [edited, setEdited] = useState<string[]>([]); // questions with unsaved changes
  const onEdited = useCallback((item: string, yes: boolean) =>
    setEdited((all) => (all.includes(item) === yes ? all : yes ? [...all, item] : all.filter((x) => x !== item))), []);
  const [loadErr, setLoadErr] = useState("");
  const [busy, setBusy] = useState("");
  const [roll, setRoll] = useState("");
  const [name, setName] = useState("");
  const [answersCurrent, setAnswersCurrent] = useState(false);

  // Replies can overtake each other: one that was asked for before what is shown is older.
  const asked = useRef(0);
  const newest = useRef(0);
  const load = useCallback(async () => {
    const number = ++asked.current;
    try {
      const [d, b] = await Promise.all([wf.get(id), wf.dashboard(id)]);
      if (number < newest.current) return;
      newest.current = number;
      setDetail(d);
      setDash(b);
      setLoadErr("");
    } catch (e) {
      if (number > newest.current) setLoadErr(e instanceof Error ? e.message : "Failed to load assessment");
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  const processing = dash?.submissions.some((s) =>
    ACTIVE.includes(s.status)
  );

  useEffect(() => {
    if (!processing) return;

    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, [processing, load]);

  async function act(label: string, fn: () => Promise<unknown>) {
    setBusy(label);
    setMsg("");
    setRefused("");

    try {
      await fn();
    } catch (e) {
      setRefused(e instanceof Error ? e.message : "Operation failed");
    } finally {
      await load(); // also after a failure: an earlier step may have succeeded (uploaded, but not processed)
      setBusy("");
    }
  }

  // The buttons are far below the place where the page says what happened.
  useEffect(() => { if (msg || refused) shown.current?.scrollIntoView({ block: "nearest" }); }, [msg, refused]);

  const approved = detail?.status === "MATERIALS_APPROVED";
  const manage = detail?.can_manage ?? false;
  const mustConfirm = detail?.questions_changed_since_shown ?? false;
  const sheetReady = approved && !!roll.trim() && !busy && manage && (!mustConfirm || answersCurrent);
  const resultsPublished = detail?.content_lock.results_published ?? false;
  const answered = detail?.content_lock.answered ?? false;
  const contentLocked = resultsPublished || answered || (detail?.content_lock.questions_shown ?? false);

  return (
    <AppShell
      role="faculty"
      title={detail?.title ?? "Assessment"}
      subtitle={detail ? `${detail.subject} · ${detail.status}` : ""}
      action={
        <Link
          href="/faculty/workflow"
          className="text-sm font-medium text-indigo-700 hover:underline"
        >
          ← All assessments
        </Link>
      }
    >
      <SessionBar role="faculty" />

      {detail && <TeamCard assessmentId={id} owner={detail.my_role === "owner"} canPublish={detail.can_publish} />}
      {detail && <StudentsCard assessmentId={id} owner={detail.my_role === "owner"} lock={detail.content_lock}
        answered={detail.instructions_answered} uploads={detail.student_uploads} sheets={dash?.submissions.length} onSaved={() => void load()} />}

      {detail && <AssessmentTermCard assessmentId={id} term={detail} owner={detail.my_role === "owner"} onSaved={() => void load()} />}

      {detail && contentLocked && (
        <p role="note" className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" data-testid="content-lock">
          <b>Published: the questions are locked.</b> Students have been shown them, so their text, maximum marks and
          the instructions cannot be changed{detail.content_lock.results_published ? ", nor the rubric" : ""}.{" "}
          {answered
            ? "Students have answered them, so hiding or unpublishing does not lift this: if a question was wrong, decide the affected marks in the review."
            : `To correct them, first ${[
              detail.content_lock.results_published && "unpublish every published result",
              detail.content_lock.questions_shown && "stop showing the questions to students",
            ].filter(Boolean).join(" and ")}.`}
        </p>
      )}

      {detail && !detail.can_manage && (
        <p role="note" className="mb-4 rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-600" data-testid="grader-note">
          You grade this assessment. Only its owner uploads materials and answer sheets and approves them.
        </p>
      )}

      {loadErr && (
        <p
          role="alert"
          className="mb-4 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700"
        >
          {loadErr}
        </p>
      )}

      <div ref={shown} className="scroll-m-4">
        {msg && <p role="status" className="mb-4 break-words rounded-lg border border-sky-300 bg-sky-50 p-3 text-sm text-sky-950">{msg}</p>}
        {refused && <p role="alert" className="mb-4 break-words rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm text-rose-900">{refused}</p>}
      </div>

      {manage && (detail?.student_uploads === "open" || detail?.student_uploads === "paused") && (
        <p role="note" className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" data-testid="uploads-warning">
          {detail.student_uploads === "open" ? (
            <><b>Students can upload now.</b> Uploading material or saving a question pauses their uploads until you approve
              the materials again. They are told, and a deadline moves by the time lost, by at least an hour.</>
          ) : (
            <><b>Student uploads are paused.</b> They open again when the materials are approved and hidden questions are
              shown again. A deadline then moves by the time lost, by at least an hour.</>
          )}
        </p>
      )}

      {/* 1. Assessment materials */}
      <Card className="mb-6">
        <CardHeader
          title="1 · Materials"
          subtitle="Upload a question paper, model answers and rubric. Text PDFs/DOCX/TXT are supported; scanned PDFs may use OCR."
        />

        <CardBody>
          <div className="grid gap-4 md:grid-cols-2">
            {KINDS.map(([kind, label]) => (
              <div
                key={kind}
                className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-4"
              >
                <label
                  htmlFor={`file-${kind}`}
                  className="mb-2 block text-sm font-semibold text-slate-800"
                >
                  {label}
                </label>

                <input
                  id={`file-${kind}`}
                  type="file"
                  accept=".pdf,.docx,.txt"
                  disabled={!!busy || !manage || (kind === "question_paper" && contentLocked)
                    || (kind === "rubric" && resultsPublished)}
                  className={fileInputClass}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) {
                      void act(`up-${kind}`, async () => {
                        const result = await wf.upload(id, kind, file);
                        setMsg(
                          result.duplicate
                            ? "Duplicate file ignored."
                            : [`Parsed ${result.items} item(s) from ${file.name}.`, ...(result.problems?.length
                              ? ["Check the document:", ...result.problems] : [])].join(" ")
                        );
                      });
                    }
                    e.target.value = "";
                  }}
                />
              </div>
            ))}
          </div>

          <div className="mt-4 rounded-lg bg-slate-50 p-3">
            <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-700">
              Uploaded materials
            </p>
            {!detail?.documents.length ? (
              <p className="text-sm text-slate-700">
                No materials uploaded yet.
              </p>
            ) : (
              <ul className="space-y-2 text-sm text-slate-700">
                {detail.documents.map((doc) => (
                  <li
                    key={`${doc.kind}-${doc.filename}-${doc.version}`}
                    className="break-words rounded-lg border border-slate-200 bg-white p-3"
                  >
                    <span className="font-medium">{doc.kind}</span>
                    {" · "}
                    {doc.filename} · v{doc.version}
                    {" · "}
                    {doc.approved ? "Approved" : "Pending approval"}
                    {" · "}
                    RAG: {doc.index_status}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </CardBody>
      </Card>

      {/* 2. Review and approve materials */}
      <Card className="mb-6">
        <CardHeader
          title="2 · Review & approve extracted questions"
          subtitle="Check the extracted questions, model answers and rubric. Correct errors before approval."
          action={
            <button
              type="button"
              disabled={!!busy || !detail?.items.length || !manage || edited.length > 0}
              onClick={() =>
                act("approve", async () => {
                  const result = await wf.approve(id);
                  setMsg(
                    `Approved ${result.approved_items} item(s). RAG: ${result.rag.status}${result.rag.detail ? ` (${result.rag.detail})` : ""
                    }.${result.issues.length
                      ? ` Attention: ${result.issues
                        .map(
                          (item) =>
                            `${item.full_id}: ${item.issues.join(", ")}`
                        )
                        .join("; ")}`
                      : ""
                    }${(result.not_read ?? []).map((d) => ` ${d.filename}: ${d.problems.join(" ")}`).join("")}`
                  );
                })
              }
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-emerald-700 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {busy === "approve" ? (
                <Loader2 size={16} className="animate-spin" />
              ) : (
                <CheckCircle2 size={16} />
              )}
              Approve materials
            </button>
          }
        />

        <CardBody>
          <div className="space-y-3">
            {edited.length > 0 && (
              <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" data-testid="unsaved-questions">
                Save your changes to {detail?.items.filter((i) => edited.includes(i.id)).map((i) => i.full_id).join(", ")} first: approving would approve the
                text as it was before them.
              </p>
            )}
            {detail?.items.map((item) => (
              <ItemEditor
                key={item.id}
                id={id}
                item={item}
                lock={detail.content_lock}
                canEdit={detail.can_manage}
                onEdited={onEdited}
                onSaved={load}
              />
            ))}

            {detail && detail.items.length === 0 && (
              <p className="rounded-lg bg-slate-50 p-4 text-sm text-slate-700">
                Upload a question paper and model answers to begin.
              </p>
            )}
          </div>
        </CardBody>
      </Card>

      {/* 3. Student answer-sheet submissions */}
      <Card className="mb-6">
        <CardHeader
          title="3 · Student submissions"
          subtitle={
            approved
              ? "Upload a student's PDF, PNG, JPG or Word (.docx) answer sheet."
              : "Approve the assessment materials before uploading submissions."
          }
        />

        <CardBody>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_auto]">
            <label className="block text-sm font-medium text-slate-700">
              Student roll number
              <input
                placeholder="e.g. 23CS001"
                aria-label="Student roll number"
                className={`${inputClass} mt-1`}
                value={roll}
                onChange={(e) => setRoll(e.target.value)}
              />
            </label>

            <label className="block text-sm font-medium text-slate-700">
              Student name
              <input
                placeholder="e.g. Student Name"
                aria-label="Student name"
                className={`${inputClass} mt-1`}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </label>

            <div className="flex items-end">
              <label
                className={`inline-flex min-h-10 w-full items-center has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-indigo-700 justify-center gap-2 rounded-lg border border-indigo-700 bg-indigo-600 px-4 py-2 text-sm font-semibold text-white ${sheetReady
                  ? "cursor-pointer hover:bg-indigo-700"
                  : "cursor-not-allowed opacity-50"
                  }`}
              >
                {busy === "submit" ? (
                  <Loader2 size={16} className="animate-spin" />
                ) : (
                  <Upload size={16} />
                )}
                Choose answer sheet
                <input
                  type="file"
                  accept=".pdf,.docx,.png,.jpg,.jpeg"
                  className="sr-only"
                  disabled={!sheetReady}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) {
                      void act("submit", async () => {
                        const submission = await wf.submit(id, roll, name, file, mustConfirm && answersCurrent);
                        setAnswersCurrent(false); // each sheet is confirmed by itself
                        if (!submission.duplicate) {
                          await wf.process(submission.submission_id);
                        } else {
                          setMsg("The same file has already been uploaded for this student.");
                        }
                      });
                    }
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
          </div>

          {mustConfirm && manage && (
            <label className="mt-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              <input type="checkbox" className="mt-1" checked={answersCurrent} disabled={!!busy}
                onChange={(e) => setAnswersCurrent(e.target.checked)} />
              <span>
                This answer sheet was written for the questions as they are now. (They were changed after students had
                seen them; a sheet for the earlier questions belongs in a separate assessment.)
              </span>
            </label>
          )}

          <p className="mt-3 text-xs text-slate-700">
            First review the extracted text. AI evaluation should only proceed
            after faculty confirms the OCR results.
          </p>

          <ul className="mt-4 divide-y divide-slate-200 text-sm">
            {dash?.submissions.map((submission) => (
              <li
                key={submission.id}
                className="flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between"
              >
                <div className="min-w-0">
                  <p className="font-medium text-slate-800">
                    {submission.roll_no} · {submission.name}
                  </p>
                  <p className="break-words text-xs text-slate-700">
                    {submission.filename}
                  </p>
                  {submission.error && (
                    <p className="mt-1 text-xs text-rose-700">
                      {submission.error}
                    </p>
                  )}
                  {submission.missing_answers.length > 0 && (
                    <p className="mt-1 text-xs text-amber-800">
                      Never read from this sheet: {submission.missing_answers.join(", ")}. Reading adds only the
                      missing answers; the others, their marks and reviews stay as they are.
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {ACTIVE.includes(submission.status) && (
                    <Loader2
                      size={15}
                      className="animate-spin text-slate-700"
                    />
                  )}

                  <Badge
                    variant={
                      submission.status === "FAILED"
                        ? "danger"
                        : submission.status === "FINAL"
                          ? "live"
                          : submission.status === "NEEDS_REVIEW"
                            ? "review"
                            : "neutral"
                    }
                  >
                    {submission.status}
                  </Badge>
                  {submission.replaced_by && <Badge variant="neutral">Replaced</Badge>}
                  {submission.replacement_open && <Badge variant="review">A new sheet may come</Badge>}

                  {!submission.replaced_by && (submission.status === "FAILED" ||
                    submission.status === "UPLOADED") && (
                      <button
                        type="button"
                        disabled={!!busy}
                        className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
                        onClick={() =>
                          act("retry", () => wf.process(submission.id, true))
                        }
                      >
                        <RefreshCw size={12} />
                        Retry
                      </button>
                    )}

                  {submission.missing_answers.length > 0 && !ACTIVE.includes(submission.status) && (
                    <button
                      type="button"
                      disabled={!!busy}
                      className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-3 py-2 text-xs font-medium text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
                      onClick={() => act("read-missing", () => wf.process(submission.id))}
                    >
                      <RefreshCw size={12} />
                      Read missing answers
                    </button>
                  )}

                  {submission.status === "NEEDS_REVIEW" && (
                    <button
                      type="button"
                      disabled={!!busy}
                      className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                      onClick={() =>
                        act("confirm-ocr", async () => {
                          await wf.confirmOcrReview(submission.id);
                          await wf.evaluate(submission.id);
                        })
                      }
                    >
                      <Play size={13} />
                      Confirm OCR & evaluate
                    </button>
                  )}

                  {!["UPLOADED", "PROCESSING", "FAILED"].includes(
                    submission.status
                  ) && (
                      <Link
                        className="rounded-md border border-slate-300 px-3 py-2 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
                        href={`/faculty/workflow/${id}/review/${submission.id}`}
                      >
                        Open review
                      </Link>
                    )}
                </div>
              </li>
            ))}
          </ul>

          {dash && dash.submissions.length === 0 && (
            <p className="mt-3 rounded-lg bg-slate-50 p-4 text-sm text-slate-700">
              No student submissions yet.
            </p>
          )}
        </CardBody>
      </Card>

      {/* Progress and marks */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader title="Question-wise progress" />
          <CardBody>
            <div className="relative overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-600">
                  <tr>
                    <th className="py-2 pr-3">Question</th>
                    <th className="py-2 pr-3">Answers</th>
                    <th className="py-2 pr-3">Evaluated</th>
                    <th className="py-2">Reviewed</th>
                  </tr>
                </thead>
                <tbody>
                  {dash &&
                    Object.entries(dash.question_progress)
                      .sort()
                      .map(([question, progress]) => (
                        <tr
                          key={question}
                          className="border-t border-slate-100"
                        >
                          <td className="py-2 pr-3">{question}</td>
                          <td className="py-2 pr-3">{progress.responses}</td>
                          <td className="py-2 pr-3">{progress.evaluated}</td>
                          <td className="py-2">{progress.reviewed}</td>
                        </tr>
                      ))}
                </tbody>
              </table>
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="AI-proposed vs faculty-approved marks" />
          <CardBody>
            <div className="relative overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-600">
                  <tr>
                    <th className="py-2 pr-3">Student</th>
                    <th className="py-2 pr-3">AI marks</th>
                    <th className="py-2 pr-3">Final marks</th>
                    <th className="py-2">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {dash?.results.map((result) => (
                    <tr
                      key={result.submission_id}
                      className="border-t border-slate-100"
                    >
                      <td className="py-2 pr-3">{result.roll_no}</td>
                      <td className="py-2 pr-3">
                        {result.ai_total ?? "—"}/{result.max_total}
                      </td>
                      <td className="py-2 pr-3">
                        {result.final_total ?? "—"}
                      </td>
                      <td className="py-2">
                        <Badge
                          variant={
                            result.published
                              ? "live"
                              : result.status === "FINAL"
                                ? "local"
                                : "review"
                          }
                        >
                          {result.published ? "PUBLISHED" : result.replaced ? "REPLACED" : result.status}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {dash && dash.review_queue.length > 0 && (
              <p className="mt-3 flex items-center gap-2 text-xs text-amber-800">
                <AlertTriangle size={14} />
                {dash.review_queue.length} answer(s) awaiting faculty review
              </p>
            )}

            {dash && dash.results.length === 0 && (
              <p className="mt-3 text-sm text-slate-700">
                No evaluation results yet.
              </p>
            )}
          </CardBody>
        </Card>
      </div>
      {detail && <Distribution id={id} />}
    </AppShell>
  );
}
