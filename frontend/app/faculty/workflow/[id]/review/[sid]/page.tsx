
/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { use, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { AlertTriangle, Check, Loader2, RefreshCw, Send } from "lucide-react";
import { AppShell } from "../../../../../components/AppShell";
import { SessionBar } from "../../../../../components/SessionBar";
import { Card, CardBody, CardHeader } from "../../../../../components/ui/Card";
import { Badge } from "../../../../../components/ui/Badge";
import { SheetTaskCard } from "../../../../../components/SheetTaskCard";
import { isDraft, NO_DRAFT, useDrafts, type Draft } from "../../../../../lib/drafts";
import { reasonLabel } from "../../../../../lib/reviewReasons";
import { wf, type ResponseView, type SubmissionView } from "../../../../../lib/workflowApi";

const pct = (n: number) => `${Math.round(n * 100)}%`;

const bandVariant = (b: string) =>
  b === "HIGH_CANDIDATE"
    ? "live"
    : b === "REVIEW_RECOMMENDED"
      ? "review"
      : "danger";

const statusVariant = (s: string) =>
  s === "SATISFIED"
    ? "live"
    : s === "PARTIAL"
      ? "review"
      : s === "UNCERTAIN"
        ? "neutral"
        : "danger";

// AI marks exist only after a successful evaluation: a FAILED one (provider error, quota, timeout, malformed output,
// answer or rubric missing) proposes nothing, and a person decides with Modify or Reject.
const hasProposal = (r: ResponseView) => r.plan?.status === "DONE" && r.ai_marks !== null;
const failureReason = (r: ResponseView) =>
  r.plan?.status === "FAILED"
    ? r.plan.tasks.find((t) => t.status === "FAILED" && t.error)?.error ?? "The AI evaluation failed."
    : null;

const RUNNING: Record<string, string> = {
  PROCESSING: "The answer sheet is being processed. This page updates when it finishes.",
  EVALUATING: "This submission is being evaluated. This page updates when the marks are ready.",
};

const fieldClass =
  "min-w-0 rounded-lg border border-slate-400 bg-white px-3 py-2 text-sm text-slate-950 placeholder:text-slate-600 focus:border-indigo-600 focus:outline-none focus:ring-2 focus:ring-indigo-200";

const primaryButton =
  "inline-flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-sm font-semibold text-white transition-colors disabled:cursor-not-allowed disabled:bg-slate-300 disabled:text-slate-700";

function PageImage({ sid, page }: { sid: string; page: number }) {
  const [url, setUrl] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    let alive = true;
    let obj = "";

    wf.pageUrl(sid, page)
      .then((u) => {
        obj = u;
        if (alive) setUrl(u);
      })
      .catch((e) => {
        if (alive) setErr(e instanceof Error ? e.message : "Could not load answer sheet image.");
      });

    return () => {
      alive = false;
      if (obj) URL.revokeObjectURL(obj);
    };
  }, [sid, page]);

  if (err) return <p className="text-sm text-rose-700">{err}</p>;

  return url ? (
    // eslint-disable-next-line @next/next/no-img-element -- a private picture, loaded with the session
    <img
      src={url}
      alt={`Answer sheet page ${page}`}
      className="w-full rounded-lg border border-slate-300"
    />
  ) : (
    <div className="flex items-center gap-2 py-4 text-sm text-slate-700">
      <Loader2 size={18} className="animate-spin" />
      Loading answer sheet…
    </div>
  );
}

function ResponsePanel({
  sid,
  r,
  locked,
  draft,
  onDraft,
  onDone,
  onTextSaved,
}: {
  sid: string;
  r: ResponseView;
  /** The result is published: nothing can change until it is unpublished (the server refuses too). */
  locked: boolean;
  /** Kept by the page, so that looking at another answer does not lose it. */
  draft: Draft;
  onDraft: (change: Partial<Draft>) => void;
  onDone: () => void;
  onTextSaved: () => void;
}) {
  const marks = draft.marks ?? String(r.final_marks ?? r.ai_marks ?? ""); // follows a re-evaluation until edited
  const comment = draft.comment;
  const text = draft.textOf === r.student_text && draft.text !== null ? draft.text : r.student_text;
  const [err, setErr] = useState("");
  const [textErr, setTextErr] = useState("");
  const [busy, setBusy] = useState(false);
  const page = r.region_ref.regions?.[0]?.page ?? 1;

  const canAccept = hasProposal(r) && !r.model_answer_empty && r.ai_outdated.length === 0;
  const failed = failureReason(r);

  async function send(action: string) {
    if (action !== "ACCEPT" && !marks.trim()) {
      setErr("Enter the final marks (0 if the answer deserves none).");
      return;
    }
    setBusy(true);
    setErr("");

    try {
      await wf.review(r.id, {
        action,
        comment,
        max_marks: r.max_marks, // what this page shows: the server refuses marks decided out of another maximum
        ai_marks: r.ai_marks, // the same: Accept is refused if the AI proposes other marks by now
        texts_version: r.texts_version, // the same: refused if the question, model answer or answer reads differently by now
        ...(action !== "ACCEPT" ? { final_marks: Number(marks) } : {}),
      });
      onDraft({ marks: null, comment: "" });
      onDone();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Review action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function saveText() {
    setBusy(true);
    setTextErr("");

    try {
      // Saving resets the submission's OCR confirmation on the server. Evaluation is NOT started here:
      // faculty must confirm the corrected text first (banner above the answers).
      await wf.correctText(r.id, text);
      onDraft({ text: null });
      onTextSaved();
    } catch (e) {
      setTextErr(e instanceof Error ? e.message : "Saving the correction failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="space-y-4">
        <Card>
          <CardHeader
            title={`Answer sheet · page ${page}`}
            subtitle="Original upload. The extracted answer region is on this page."
          />
          <CardBody>
            <PageImage sid={sid} page={page} />
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title="Extracted text"
            subtitle={
              r.extraction_edited
                ? "Corrected by faculty"
                : "Review the OCR output and correct any handwriting recognition errors."
            }
            action={
              <div className="flex flex-wrap gap-2">
                <Badge variant="neutral">OCR {pct(r.ocr_confidence)}</Badge>
                <Badge variant="neutral">
                  Mapping {pct(r.mapping_confidence)}
                </Badge>
              </div>
            }
          />
          <CardBody>
            {r.region_ref.above_first_number && (
              <p className="mb-3 break-words text-sm leading-6 text-slate-900" data-testid="above-first-number">
                Above the first question number, in no answer: <q className="whitespace-pre-line">{r.region_ref.above_first_number}</q>. If
                an answer starts there, add it to the student&apos;s answer yourself.
              </p>
            )}
            <label
              htmlFor={`ocr-text-${r.id}`}
              className="mb-2 block text-sm font-semibold text-slate-950"
            >
              Student answer text
            </label>
            <textarea
              id={`ocr-text-${r.id}`}
              rows={6}
              className={`${fieldClass} w-full leading-6`}
              value={text}
              onChange={(e) => onDraft({ text: e.target.value === r.student_text ? null : e.target.value, textOf: r.student_text })}
            />
            <button
              type="button"
              disabled={busy || locked || text === r.student_text}
              onClick={saveText}
              className={`${primaryButton} mt-3 bg-slate-800 hover:bg-slate-700`}
            >
              <RefreshCw size={14} />
              {busy ? "Saving…" : "Save correction"}
            </button>
            <p className="mt-2 text-xs leading-5 text-slate-700">
              Saving a correction resets OCR confirmation. Confirm the OCR again to re-evaluate this answer.
            </p>
            {textErr && (
              <p
                role="alert"
                className="mt-3 rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm leading-6 text-rose-900"
              >
                {textErr}
              </p>
            )}
          </CardBody>
        </Card>
      </div>

      <div className="space-y-4">
        <Card>
          <CardHeader
            title={`${r.subquestion} · ${r.question_text.slice(0, 90)}`}
            action={
              <Badge variant={bandVariant(r.confidence_band)}>
                {r.confidence_band.replace("_", " ")} ·{" "}
                {pct(r.overall_confidence)}
              </Badge>
            }
          />
          <CardBody>
            {r.review_reasons.length > 0 && (
              <div className="mb-4 rounded-lg border border-amber-300 bg-amber-50 p-3">
                <p className="flex flex-wrap items-center gap-2 text-sm font-semibold text-amber-950">
                  <AlertTriangle size={16} />
                  Why review is recommended
                </p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {r.review_reasons.map((reason) => (
                    <span key={reason} title={reason}>
                      <Badge variant="review">{reasonLabel(reason)}</Badge>
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="text-left text-sm font-semibold text-slate-950">
                  <tr className="border-b-2 border-slate-300">
                    <th className="py-3 pr-3">Criterion</th>
                    <th className="py-3 pr-3">Evidence</th>
                    <th className="py-3 text-right">Marks</th>
                  </tr>
                </thead>
                <tbody>
                  {r.criteria.map((c) => (
                    <tr
                      key={c.code}
                      className="border-b border-slate-200 align-top"
                    >
                      <td className="py-3 pr-3 text-sm leading-6 text-slate-950">
                        <strong>{c.code}</strong>{" "}
                        <span>{c.description}</span>
                      </td>
                      <td className="py-3 pr-3 text-sm leading-6 text-slate-900">
                        {c.evidence ? (
                          <>
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge variant={statusVariant(c.evidence.status)}>
                                {c.evidence.status}
                              </Badge>
                              <span className="font-medium text-slate-800">
                                {pct(c.evidence.confidence)} confidence
                              </span>
                            </div>
                            <p className="mt-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Student&apos;s words, as quoted by the AI</p>
                            {c.evidence.text ? (
                              <blockquote className="mt-1 whitespace-pre-wrap border-l-2 border-slate-300 pl-2 text-sm leading-6 text-slate-950" data-testid={`quote-${c.code}`}>
                                {c.evidence.text}
                              </blockquote>
                            ) : (
                              <p className="mt-1 text-sm text-slate-600">None quoted.</p>
                            )}
                            {c.evidence.quote_in_answer === false && (
                              <p className="mt-1" data-testid={`quote-check-${c.code}`}>
                                <Badge variant="danger">Not found in the answer: check it against the sheet</Badge>
                              </p>
                            )}
                            {c.evidence.quote_in_answer === true && (
                              <p className="mt-1 text-xs text-emerald-700" data-testid={`quote-check-${c.code}`}>Found in the answer text</p>
                            )}
                            {c.evidence.rationale && (
                              <>
                                <p className="mt-2 text-xs font-semibold uppercase tracking-wide text-slate-500">AI reasoning (generated, not evidence)</p>
                                <p className="mt-1 text-sm italic leading-6 text-slate-700" data-testid={`rationale-${c.code}`}>{c.evidence.rationale}</p>
                              </>
                            )}
                            {c.evidence.source_refs.length > 0 && (
                              <p className="mt-2 break-words text-xs leading-5 text-slate-800">
                                <strong>Approved sources it relied on:</strong>{" "}
                                {c.evidence.source_refs.join(", ")}
                              </p>
                            )}
                          </>
                        ) : (
                          <span className="font-medium text-slate-800">
                            No evidence available
                          </span>
                        )}

                        {c.flags.map((flag) => (
                          <span key={flag} className="mt-2 mr-1 inline-block">
                            <Badge variant="review">{flag}</Badge>
                          </span>
                        ))}
                      </td>
                      <td className="whitespace-nowrap py-3 text-right font-semibold text-slate-950">
                        {c.awarded ?? "—"}/{c.max_marks}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="mt-4 rounded-lg border border-slate-300 bg-slate-50 p-3">
              {r.ai_marks !== null ? (
                <p className="text-base font-semibold text-slate-950">
                  AI-proposed marks: {r.ai_marks}/{r.max_marks}
                </p>
              ) : (
                <p className="text-base font-semibold text-slate-950" data-testid="no-ai-marks">
                  No AI marks{failed ? ": the AI evaluation failed" : r.no_evaluator ? ": there is no AI evaluator for this type of answer" : " yet"} (out of {r.max_marks})
                </p>
              )}
              {r.ai_marks_before_limit !== null && (
                <p data-testid="ai-marks-limited" className="mt-1 text-sm leading-6 text-amber-900">
                  The criteria add up to {r.ai_marks_before_limit}, more than the question&apos;s {r.max_marks} marks, so the
                  AI proposal is limited to {r.ai_marks}. Check that this is right.
                </p>
              )}
              {r.ai_outdated.length > 0 && (
                <p role="alert" data-testid="ai-outdated" className="mt-1 text-sm leading-6 text-rose-900">
                  The {r.ai_outdated.join(" and the ")} changed after the AI evaluated this answer, so these AI marks cannot be
                  accepted. Evaluate again, or decide the marks yourself with Modify or Reject and a comment.
                </p>
              )}
              {r.changed_since_review.length > 0 && (
                <p data-testid="changed-since-review" className="mt-1 text-sm leading-6 text-amber-900">
                  The {r.changed_since_review.join(" and the ")} changed after these marks were decided. Decide them again
                  before publishing; the marks may stay the same.
                </p>
              )}
              {r.review_outdated && (
                <p role="alert" data-testid="review-outdated" className="mt-1 text-sm leading-6 text-rose-900">
                  Review this answer again. It was given {r.review_outdated.final_marks}
                  {r.review_outdated.max_marks === null ? " marks" : ` out of ${r.review_outdated.max_marks}`}, and the
                  question is now out of {r.max_marks}. The earlier review is kept in the history but no longer counts.
                </p>
              )}
              {r.model_answer_empty && (
                <p role="alert" data-testid="model-answer-empty" className="mt-1 text-sm leading-6 text-rose-900">
                  This question has no model answer, so AI marks were compared with nothing and cannot be accepted. The
                  owner must write it and approve it before this result can be published.
                </p>
              )}
              {r.accepted_failed_evaluation && (
                <p data-testid="accepted-failure" className="mt-1 text-sm leading-6 text-amber-900">
                  These final marks came from accepting an AI evaluation that judged nothing, which earlier versions recorded as 0.
                  Nobody decided them: check the answer and set the marks with Modify and a comment.
                </p>
              )}
              {failed && (
                <p data-testid="ai-failure-reason" className="mt-1 text-sm leading-6 text-rose-900">
                  {failed} Evaluate again, or decide the marks yourself with Modify or Reject and a comment.
                </p>
              )}
              {r.reviewed && (
                <p className="mt-1 text-sm font-semibold text-emerald-900">
                  Faculty-reviewed final marks: {r.final_marks}/{r.max_marks}
                </p>
              )}
            </div>
          </CardBody>
        </Card>

        <Card>
          <CardHeader
            title="Retrieved approved sources"
            action={
              <Badge
                variant={r.retrieval?.status === "USED" ? "live" : "danger"}
              >
                {r.retrieval?.status ?? "NOT RUN"}
              </Badge>
            }
          />
          <CardBody>
            {r.retrieval?.status === "UNAVAILABLE" && (
              <p
                role="alert"
                className="rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm leading-6 text-rose-900"
              >
                Retrieval was unavailable. This evaluation was not grounded in
                retrieved material.
              </p>
            )}

            {r.retrieval?.sources.length ? (
              <ul className="mt-3 space-y-3 text-sm leading-6 text-slate-950">
                {r.retrieval.sources.map((source) => (
                  <li
                    key={source.ref}
                    className="break-words rounded-lg border border-slate-200 bg-white p-3"
                  >
                    <p className="font-semibold text-slate-950">
                      [{source.ref}] {source.source}
                    </p>
                    <p className="mt-1 text-slate-800">
                      Type: {source.doc_type} · Score: {source.score}
                    </p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm leading-6 text-slate-800">
                No retrieved source details are available for this evaluation.
              </p>
            )}

            {r.plan && (
              <div className="mt-4 rounded-lg border border-slate-300 bg-slate-50 p-3">
                <p className="text-sm font-semibold text-slate-950">
                  Evaluation plan
                </p>
                <p className="mt-1 break-words text-sm leading-6 text-slate-900">
                  {r.plan.type} · {r.plan.status} ·{" "}
                  {r.plan.tasks
                    .map(
                      (task) =>
                        `${task.evaluator}: ${task.status}${task.error ? ` (${task.error})` : ""
                        }`,
                    )
                    .join(", ")}
                </p>
                {r.plan.tasks
                  .filter((task) => task.status === "NOT_IMPLEMENTED")
                  .map((task) => (
                    <p
                      key={task.evaluator}
                      className="mt-2 rounded-lg bg-violet-50 p-3 text-sm leading-6 text-violet-950"
                    >
                      {task.reason}
                    </p>
                  ))}
              </div>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Faculty decision" />
          <CardBody>
            <div className="grid gap-3 sm:grid-cols-[100px_minmax(0,1fr)]">
              <label className="block text-sm font-semibold text-slate-950">
                Final marks
                <input
                  type="number"
                  min="0"
                  max={r.max_marks}
                  step="0.5"
                  aria-label="Final marks"
                  className={`${fieldClass} mt-1 w-full`}
                  value={marks}
                  onChange={(e) => onDraft({ marks: e.target.value })}
                />
              </label>

              <label className="block text-sm font-semibold text-slate-950">
                Review comment
                <input
                  className={`${fieldClass} mt-1 w-full`}
                  placeholder="Required when modifying or rejecting"
                  value={comment}
                  onChange={(e) => onDraft({ comment: e.target.value })}
                />
              </label>
            </div>

            <div className="mt-4 flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy || locked || !canAccept}
                onClick={() => send("ACCEPT")}
                className={`${primaryButton} bg-emerald-700 hover:bg-emerald-800`}
              >
                <Check size={15} />
                Accept AI marks
              </button>
              <button
                type="button"
                disabled={busy || locked}
                onClick={() => send("MODIFY")}
                className={`${primaryButton} bg-indigo-700 hover:bg-indigo-800`}
              >
                Modify
              </button>
              <button
                type="button"
                disabled={busy || locked}
                onClick={() => send("REJECT")}
                className={`${primaryButton} bg-rose-700 hover:bg-rose-800`}
              >
                Reject
              </button>
            </div>

            {!canAccept && (
              <p className="mt-2 text-xs leading-5 text-slate-700">
                {r.model_answer_empty && hasProposal(r)
                  ? "These AI marks cannot be accepted: the question has no model answer."
                  : r.ai_outdated.length > 0
                  ? "These AI marks cannot be accepted: they were made before the change above."
                  : r.no_evaluator
                  ? "There are no AI marks to accept: decide the marks yourself with Modify or Reject and a comment."
                  : failed
                  ? "There are no AI marks to accept: the AI evaluation failed. A failure is never 0 marks."
                  : "There are no AI marks to accept until this answer\u2019s current text has been evaluated."}
              </p>
            )}

            {err && (
              <p
                role="alert"
                className="mt-3 rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm leading-6 text-rose-900"
              >
                {err}
              </p>
            )}

            {r.history.length > 0 && (
              <details className="mt-4 border-t border-slate-300 pt-3" data-testid="evaluation-history">
                <summary className="cursor-pointer text-sm font-semibold text-slate-950">
                  Evaluation runs ({r.history.length})
                </summary>
                {r.provenance && (
                  <p className="mt-2 text-xs leading-5 text-slate-700">
                    Current run: model <code>{r.provenance.model}</code>, prompt <code>{r.provenance.prompt_version}</code>,
                    retrieval {r.provenance.retrieval.status}{r.provenance.retrieval.refs.length ? ` (${r.provenance.retrieval.refs.join(", ")})` : ""},
                    at {new Date(r.provenance.evaluated_at).toLocaleString()}. Answer fingerprint <code>{r.provenance.answer_sha256.slice(0, 12)}</code>.
                  </p>
                )}
                <ul className="mt-2 space-y-2 text-xs leading-5 text-slate-800">
                  {r.history.map((h) => (
                    <li key={h.plan_id} className="rounded border border-slate-200 bg-slate-50 p-2">
                      <b>{h.status}</b>{h.current ? " (current)" : " (superseded)"} · {new Date(h.at).toLocaleString()}
                      {h.model && <> · {h.model}</>}{h.prompt_version && <> · {h.prompt_version}</>}
                      {h.errors.map((e, i) => <p key={i} className="text-rose-800">{e}</p>)}
                    </li>
                  ))}
                </ul>
              </details>
            )}

            {r.reviews.length > 0 && (
              <div className="mt-4 border-t border-slate-300 pt-3">
                <h3 className="text-sm font-semibold text-slate-950">
                  Review history
                </h3>
                <ul className="mt-2 space-y-3 text-sm leading-6 text-slate-900">
                  {r.reviews.map((history, i) => (
                    <li
                      key={`${history.reviewer}-${history.action}-${i}`}
                      className="rounded-lg border border-slate-200 bg-slate-50 p-3"
                    >
                      <p>
                        <strong>{history.reviewer}</strong>: {history.action}
                      </p>
                      <p>
                        AI {history.ai_marks ?? "none"} → Final {history.final_marks}
                      </p>
                      {history.comment && (
                        <p className="mt-1 break-words text-slate-800">
                          Comment: {history.comment}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </CardBody>
        </Card>
      </div>
    </div>
  );
}

export default function ReviewPage({
  params,
}: {
  params: Promise<{ id: string; sid: string }>;
}) {
  const { id, sid } = use(params);
  const [sub, setSub] = useState<SubmissionView | null>(null);
  const [active, setActive] = useState(0);
  const [drafts, changeDraft] = useDrafts(sid);
  const [msg, setMsg] = useState("");
  const [alertMsg, setAlertMsg] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [unpublishReason, setUnpublishReason] = useState("");
  const [unpublishMessage, setUnpublishMessage] = useState("");
  // Whether this account may publish here: hidden until known. The server checks again when publishing.
  const [canPublish, setCanPublish] = useState(false);
  const [canUnpublish, setCanUnpublish] = useState(false); // owners only

  // Replies can overtake each other. One that was asked for before what is shown is older, for example from before publishing.
  const asked = useRef(0);
  const newest = useRef(0);
  const look = useCallback(async () => {
    const number = ++asked.current;
    const view = await wf.submission(sid);
    if (number > newest.current) {
      newest.current = number;
      setSub(view);
    }
    return view;
  }, [sid]);

  const load = useCallback(async () => {
    try {
      const view = await look();
      setLoadErr("");
      wf.get(view.assessment_id).then(
        (d) => {
          setCanPublish(d.can_publish);
          setCanUnpublish(d.can_manage);
        },
        () => {
          setCanPublish(false);
          setCanUnpublish(false);
        },
      );
    } catch (e) {
      setLoadErr(e instanceof Error ? e.message : "Failed to load submission.");
    }
  }, [look]);

  useEffect(() => {
    void load();
  }, [load]);

  // A run this page did not start (opened mid-evaluation, or another tab): follow it to the end.
  const following = !!sub && sub.status in RUNNING && !confirming;

  useEffect(() => {
    if (!following) return;

    const timer = setInterval(() => void load(), 3000);
    return () => clearInterval(timer);
  }, [following, load]);

  async function publish() {
    setPublishing(true);
    setMsg("");
    setAlertMsg("");
    try {
      await wf.publish(sid);
      setMsg("Published: the student can now see final marks.");
      await load();
    } catch (e) {
      setAlertMsg(e instanceof Error ? e.message : "Publishing failed.");
    } finally {
      setPublishing(false);
    }
  }

  async function unpublish() {
    setPublishing(true);
    setMsg("");
    setAlertMsg("");
    try {
      await wf.unpublish(sid, unpublishReason.trim(), unpublishMessage.trim());
      setUnpublishReason("");
      setUnpublishMessage("");
      setMsg("Unpublished: the student no longer sees this result. They were told. Make the correction, then publish again.");
      await load();
    } catch (e) {
      setAlertMsg(e instanceof Error ? e.message : "Unpublishing failed.");
    } finally {
      setPublishing(false);
    }
  }

  /** `confirm`: the extracted text first; without it, only answers whose AI marks are missing or outdated are evaluated. */
  async function runEvaluation(confirm: boolean) {
    setConfirming(true);
    setMsg("");
    setAlertMsg("");
    try {
      if (confirm) await wf.confirmOcrReview(sid);
      await wf.evaluate(sid);
    } catch (e) {
      setAlertMsg(
        `Could not start evaluation: ${e instanceof Error ? e.message : "unknown error"}`
      );
      await load();
      setConfirming(false);
      return;
    }

    const running = `${confirm ? "OCR confirmed. " : ""}Evaluation is running…`;
    setMsg(running);
    // Marks show before the run has ended, so a person may have reviewed or even published by then: that message stays.
    const sayAtTheEnd = (text: string) => setMsg((shown) => (shown === running ? text : shown));
    // Evaluation runs in the background. The server set EVALUATING before it accepted the request, so any other
    // status means the run has ended.
    let latest: SubmissionView | null = null;
    for (let i = 0; i < 60; i++) {
      await new Promise((resolve) => setTimeout(resolve, 2000));
      try {
        latest = await look();
      } catch (e) {
        setAlertMsg(e instanceof Error ? e.message : "Failed to reload the submission.");
        break;
      }
      if (latest.status !== "EVALUATING") break;
      latest = null;
    }

    if (!latest) {
      sayAtTheEnd(""); // still running: the page keeps following it
    } else {
      const failed = latest.responses.filter((r) => !hasProposal(r));
      if (failed.length) {
        sayAtTheEnd("");
        setAlertMsg(
          `Evaluation finished, but ${failed.length} answer(s) could not be evaluated automatically ` +
          `(${failed.map((r) => r.subquestion).join(", ")}). Check each answer's evaluation plan below for the ` +
          "reason. They have no AI marks: evaluate them again later, or decide the marks yourself with Modify " +
          "or Reject and a comment. Results cannot be published until every answer is resolved."
        );
      } else {
        sayAtTheEnd("Re-evaluation complete. Review the updated proposed marks.");
      }
    }
    setConfirming(false);
  }

  const res = sub?.result;
  const cur = sub?.responses[active];
  const outdated = !sub || res?.published || sub.replaced_by ? [] : sub.responses.filter((r) => r.ai_outdated.length > 0).map((r) => r.subquestion);
  const needsConfirmation =
    !!sub && !sub.replaced_by && sub.responses.length > 0 && !sub.ocr_review_confirmed;

  return (
    <AppShell
      role="faculty"
      title={
        sub
          ? `Review · ${sub.student.roll_no} ${sub.student.name}`
          : "Review submission"
      }
      subtitle={
        res
          ? `AI total ${res.ai_total ?? "incomplete"}/${res.max_total} · Final ${res.final_total ?? "pending review"
          } · ${res.status}${res.published ? " · PUBLISHED" : ""}`
          : "Review extracted answers, evidence, and proposed marks."
      }
      action={
        <div className="flex flex-wrap items-center gap-3">
          <Link
            href={`/faculty/workflow/${id}`}
            className="rounded-lg px-2 py-2 text-sm font-semibold text-indigo-800 underline decoration-indigo-300 underline-offset-4 hover:bg-indigo-50"
          >
            ← Assessment
          </Link>
          {canPublish ? (
            <button
              type="button"
              disabled={publishing || res?.status !== "FINAL" || res?.published || !!sub?.replaced_by || !!sub?.replacement_open}
              onClick={publish}
              className={`${primaryButton} bg-emerald-700 hover:bg-emerald-800`}
            >
              <Send size={14} />
              Publish final marks
            </button>
          ) : (
            <span className="text-xs text-slate-500" data-testid="no-publish">The owner has not given you the right to publish.</span>
          )}
        </div>
      }
    >
      <SessionBar role="faculty" />

      {msg && (
        <p
          role="status"
          className="mb-4 rounded-lg border border-sky-300 bg-sky-50 p-3 text-sm font-medium leading-6 text-sky-950"
        >
          {msg}
        </p>
      )}

      {following && sub && (
        <p
          role="status"
          className="mb-4 flex items-center gap-2 rounded-lg border border-sky-300 bg-sky-50 p-3 text-sm font-medium leading-6 text-sky-950"
        >
          <Loader2 size={16} className="animate-spin" />
          {RUNNING[sub.status]}
        </p>
      )}

      {loadErr && (
        <p
          role="alert"
          className="mb-4 rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm leading-6 text-rose-900"
        >
          {loadErr}
        </p>
      )}

      {sub?.status === "FAILED" && (
        <p
          role="alert"
          className="mb-4 rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm leading-6 text-rose-900"
        >
          Processing failed: {sub.error}
        </p>
      )}

      {alertMsg && (
        <p
          role="alert"
          className="mb-4 rounded-lg border border-rose-300 bg-rose-50 p-3 text-sm leading-6 text-rose-900"
        >
          {alertMsg}
        </p>
      )}

      {res?.published && (
        <div
          data-testid="published-lock"
          className="mb-4 rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-sm leading-6 text-emerald-950"
        >
          <p className="font-medium">Published: these marks are locked.</p>
          {canUnpublish ? (
            <>
              <p>
                To correct them, unpublish the result. The student gets your message and sees no result until you publish
                again. The reason stays in the audit log; the student does not see it.
              </p>
              <div className="mt-2 flex flex-wrap items-end gap-2">
                <label className="min-w-64 flex-1 text-sm font-medium">
                  Reason for unpublishing
                  <input
                    className={`${fieldClass} mt-1 w-full`}
                    maxLength={500}
                    value={unpublishReason}
                    onChange={(e) => setUnpublishReason(e.target.value)}
                    placeholder="e.g. Q1a was marked against the wrong rubric line"
                  />
                </label>
                <label className="min-w-64 flex-1 text-sm font-medium">
                  Message to the student
                  <input
                    className={`${fieldClass} mt-1 w-full`}
                    maxLength={500}
                    value={unpublishMessage}
                    onChange={(e) => setUnpublishMessage(e.target.value)}
                    placeholder="e.g. We are checking the marks of question 1 again"
                  />
                </label>
                <button
                  type="button"
                  disabled={publishing || !unpublishReason.trim() || !unpublishMessage.trim()}
                  onClick={unpublish}
                  className={`${primaryButton} bg-amber-700 hover:bg-amber-800`}
                >
                  Unpublish to correct
                </button>
              </div>
            </>
          ) : (
            <p>Only the owner of the assessment can unpublish it for a correction.</p>
          )}
        </div>
      )}

      {needsConfirmation && sub?.status === "NEEDS_REVIEW" && (
        <div
          role="status"
          className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm leading-6 text-amber-950"
        >
          <span className="flex items-center gap-2">
            <AlertTriangle size={16} />
            OCR confirmation required. Check the extracted text of every answer, then confirm it to
            start evaluation.
          </span>
          <button
            type="button"
            disabled={confirming}
            onClick={() => runEvaluation(true)}
            className={`${primaryButton} bg-indigo-700 hover:bg-indigo-800`}
          >
            {confirming ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
            {confirming ? "Evaluating…" : "Confirm OCR & evaluate"}
          </button>
        </div>
      )}

      {outdated.length > 0 && !needsConfirmation && (
        <div role="status" className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm leading-6 text-amber-950">
          <span className="flex items-center gap-2">
            <AlertTriangle size={16} />
            The AI marks of {outdated.join(", ")} were made before the question or its model answer changed.
          </span>
          <button type="button" disabled={confirming || following} onClick={() => runEvaluation(false)} className={`${primaryButton} bg-indigo-700 hover:bg-indigo-800`}>
            {confirming ? <Loader2 size={14} className="animate-spin" /> : <RefreshCw size={14} />}
            {confirming ? "Evaluating…" : "Evaluate again"}
          </button>
        </div>
      )}

      {needsConfirmation && sub?.status === "FINAL" && (
        <p
          role="alert"
          className="mb-4 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm leading-6 text-amber-950"
        >
          The extracted text was corrected after every answer had been reviewed. Automatic re-evaluation is
          not available for a fully reviewed submission; use Modify to adjust the marks if needed.
        </p>
      )}

      {sub?.replaced_by && (
        <p data-testid="replaced" className="mb-4 rounded-lg border border-slate-400 bg-slate-100 p-3 text-sm leading-6 text-slate-950">
          <strong>Replaced.</strong> The student has sent a newer answer sheet. This one is kept as it is and cannot be changed or
          published. <Link className="font-semibold text-indigo-800 underline" href={`/faculty/workflow/${id}/review/${sub.replaced_by}`}>Open
          the current sheet</Link>
        </p>
      )}
      {sub?.replaces && (
        <p data-testid="replaces" className="mb-4 rounded-lg border border-slate-300 bg-slate-50 p-3 text-sm leading-6 text-slate-900">
          <strong>{sub.replaced_by ? "This sheet replaced an earlier one." : "Current sheet."}</strong>{" "}
          <Link className="font-semibold text-indigo-800 underline" href={`/faculty/workflow/${id}/review/${sub.replaces}`}>Open the
          sheet it replaced</Link>, with its marks and reviews.
        </p>
      )}
      {sub?.replacement_open && (
        <p role="status" className="mb-4 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm leading-6 text-amber-950">
          This student may still send a new answer sheet ({sub.replacement_open.state === "paused" ? "paused" :
            `until ${new Date(sub.replacement_open.closes_at).toLocaleString()}`}). Until then this one cannot be published. The owner
          can withdraw the permission on the assessment page.
        </p>
      )}

      {sub && <SheetTaskCard sub={sub} />}

      <div className="mb-5 flex flex-wrap gap-2">
        {sub?.responses.map((response, i) => (
          <button
            type="button"
            key={response.id}
            aria-pressed={i === active}
            onClick={() => setActive(i)}
            className={`rounded-lg border px-4 py-2 text-sm font-semibold transition-colors ${i === active
                ? "border-indigo-700 bg-indigo-100 text-indigo-950"
                : "border-slate-300 bg-white text-slate-900 hover:bg-slate-100"
              }`}
          >
            {response.subquestion}{" "}
            {response.reviewed ? "✓" : response.needs_review ? "⚠" : ""}
            {isDraft(drafts[response.id]) && <span className="ml-1 text-xs font-medium text-amber-800">not sent</span>}
          </button>
        ))}
      </div>

      {cur ? (
        <ResponsePanel
          key={cur.id + cur.student_text + cur.reviews.length}
          sid={sid}
          r={cur}
          locked={!!res?.published || !!sub?.replaced_by}
          draft={drafts[cur.id] ?? NO_DRAFT}
          onDraft={(change) => changeDraft(cur.id, change)}
          onDone={() => {
            setMsg("");
            void load();
          }}
          onTextSaved={() => {
            setAlertMsg("");
            setMsg("Correction saved. OCR confirmation is required again before this answer is re-evaluated.");
            void load();
          }}
        />
      ) : sub ? (
        <div className="rounded-xl border border-slate-300 bg-white p-6 text-sm text-slate-800">
          No answer responses are available for this submission yet.
        </div>
      ) : loadErr ? null : (
        <div className="flex items-center gap-3 py-8 text-sm font-medium text-slate-800">
          <Loader2 size={20} className="animate-spin" />
          Loading submission…
        </div>
      )}
    </AppShell>
  );
}
