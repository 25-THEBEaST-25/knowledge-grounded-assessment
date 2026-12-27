/* eslint-disable react-hooks/set-state-in-effect -- data is fetched after mount; state is set after awaited calls */
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, UserPlus } from "lucide-react";
import { Card, CardBody, CardHeader } from "./ui/Card";
import { InstructionHistory } from "./InstructionHistory";
import { OneTimeCode } from "./OneTimeCode";
import { accounts, type Delivery } from "../lib/session";
import { wf, type ContentLock, type RosterRow, type StudentAccess } from "../lib/workflowApi";

const input = "mt-1 block w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm";
const small = "rounded-md border border-slate-300 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50";

/** ISO time from the server -> the value of a datetime-local input, in the browser's time zone. */
function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const toDraft = (s: StudentAccess) => ({ instructions: s.instructions, questions_visible: s.questions_visible,
  student_uploads_open: s.student_uploads_open, close: toLocalInput(s.uploads_close_at) });

const UPLOADS: Record<StudentAccess["uploads"], string> = {
  open: "Open: students on the roster can upload their answer sheet once.",
  closed: "Closed: students cannot upload.",
  paused: "Paused: students cannot upload until uploads work again. Their deadline then moves by the time lost, by at least an hour.",
  deadline_passed: "Closed: the deadline has passed.",
  not_ready: "Waiting: uploads open once the materials are approved.",
};

/** A reason that students will read. The server checks it again. */
function ReasonField({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="block text-xs font-medium text-slate-600">{label}
      <textarea className={input} rows={2} maxLength={500} required value={value} onChange={(e) => onChange(e.target.value)} />
      <span className="font-normal text-slate-500">Students will see this. Do not name other students.</span>
    </label>
  );
}

/** The students of one assessment: who is on the roster, what they see, and whether they may upload. Owners change
 * these; graders see them. The server checks every change again. */
export function StudentsCard({ assessmentId, owner, lock, answered, uploads, onSaved }: {
  assessmentId: string; owner: boolean; lock: ContentLock;
  /** Students have submitted under the instructions. */
  answered: boolean;
  uploads: StudentAccess["uploads"]; onSaved: () => void;
}) {
  const [rows, setRows] = useState<RosterRow[] | null>(null);
  const [settings, setSettings] = useState<StudentAccess | null>(null);
  const [draft, setDraft] = useState({ instructions: "", questions_visible: false, student_uploads_open: false, close: "" });
  const [hideReason, setHideReason] = useState("");
  const [correction, setCorrection] = useState<{ text: string; reason: string } | null>(null);
  const [removal, setRemoval] = useState<{ roll: string; reason: string } | null>(null);
  const [entries, setEntries] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState<{ code: string; label: string; delivery?: Delivery } | null>(null);

  const saved = useRef<ReturnType<typeof toDraft> | null>(null); // what the form was last filled with

  /** `keepEdits`: something else changed (an approval, a pause), so what is being typed here stays. */
  const load = useCallback(async (keepEdits = false) => {
    try {
      const [r, s] = await Promise.all([wf.roster(assessmentId), wf.studentAccess(assessmentId)]);
      const now = toDraft(s), before = saved.current;
      saved.current = now;
      setRows(r);
      setSettings(s);
      setDraft((d) => !keepEdits || !before ? now : {
        instructions: d.instructions === before.instructions ? now.instructions : d.instructions,
        questions_visible: d.questions_visible === before.questions_visible ? now.questions_visible : d.questions_visible,
        student_uploads_open: d.student_uploads_open === before.student_uploads_open ? now.student_uploads_open : d.student_uploads_open,
        close: d.close === before.close ? now.close : d.close,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load the students.");
    }
  }, [assessmentId]);
  useEffect(() => { void load(true); }, [load, uploads]); // an approval opens uploads again and may move the deadline

  async function run(fn: () => Promise<unknown>, done: string) {
    setBusy(true); setError(""); setNote("");
    try { await fn(); setNote(done); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "The request was refused."); }
    finally { setBusy(false); }
  }

  // The instructions are part of what students were shown; hiding the questions in the same save withdraws them,
  // unless students have answered.
  const instructionsLocked = lock.results_published || lock.answered || answered || (lock.questions_shown && draft.questions_visible);
  const hiding = lock.questions_shown && !!settings?.questions_visible && !draft.questions_visible;
  // Only what was changed here: a page opened earlier must not write back a setting that has changed since.
  const saveSettings = () => settings && run(() => wf.setStudentAccess(assessmentId, {
    ...(draft.instructions !== settings.instructions && { instructions: draft.instructions }),
    ...(draft.questions_visible !== settings.questions_visible && { questions_visible: draft.questions_visible }),
    ...(draft.student_uploads_open !== settings.student_uploads_open && { student_uploads_open: draft.student_uploads_open }),
    ...(draft.close !== toLocalInput(settings.uploads_close_at) && {
      uploads_close_at: draft.close ? new Date(draft.close).toISOString() : null }),
    ...(hiding && { hide_reason: hideReason }),
  }).then(() => { setHideReason(""); onSaved(); }), "Saved.");

  const addEntries = () => {
    const list = entries.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
      const [roll, ...name] = l.split(",");
      return { roll_no: roll.trim(), name: name.join(",").trim() };
    });
    if (!list.length) { setError("Enter at least one roll number."); return; }
    void run(async () => {
      const out = await wf.addToRoster(assessmentId, list);
      setEntries("");
      if (out.already_on_roster.length) setNote(`Already on the roster: ${out.already_on_roster.join(", ")}`);
    }, `Added ${list.length === 1 ? "1 roll number" : `${list.length} roll numbers`}.`);
  };

  const invite = (roll: string) => run(async () => {
    const inv = await accounts.createInvite({ role: "student", roll_no: roll, assessment_id: assessmentId });
    setCode({ code: inv.code ?? "", label: `Invitation for roll number ${inv.roll_no}`, delivery: inv.delivery });
  }, "Invitation created: give the code to the student.");

  return (
    <Card className="mb-6" data-testid="students-card">
      <CardHeader
        title="Students"
        subtitle={owner
          ? "Who takes this assessment, what they see and whether they may upload their own answer sheet."
          : "Who takes this assessment. Only the owner changes this."}
      />
      <CardBody>
        {error && <p role="alert" className="mb-3 rounded-lg bg-rose-50 p-2 text-sm text-rose-700">{error}</p>}
        {note && <p role="status" className="mb-3 rounded-lg bg-emerald-50 p-2 text-sm text-emerald-800">{note}</p>}
        {code && <div className="mb-3"><OneTimeCode code={code.code} page="register" label={code.label} delivery={code.delivery} /></div>}
        {rows === null || settings === null ? (
          error ? null : <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={14} className="animate-spin" /> Loading…</p>
        ) : (
          <div className="grid gap-6 lg:grid-cols-2">
            <section aria-label="What students see">
              <p className="mb-2 text-sm text-slate-700" data-testid="uploads-state">{UPLOADS[settings.uploads]}</p>
              <fieldset disabled={!owner || busy} className="space-y-3">
                <label className="block text-xs font-medium text-slate-600">Instructions for students
                  <textarea className={input} rows={3} maxLength={5000} value={draft.instructions} disabled={instructionsLocked}
                    onChange={(e) => setDraft({ ...draft, instructions: e.target.value })} />
                </label>
                {owner && instructionsLocked && !lock.results_published && !correction && (
                  <p className="text-xs text-slate-600">
                    {answered || lock.answered ? "Locked: students have answered under them. " : "Locked while students see the questions. "}
                    <button type="button" className="font-medium text-indigo-700 underline"
                      onClick={() => setCorrection({ text: settings.instructions, reason: "" })}>Correct the instructions</button>
                  </p>
                )}
                {correction && (
                  <div role="group" aria-label="Correct the instructions" className="space-y-2 rounded-lg bg-slate-50 p-3">
                    <p className="text-xs text-slate-700">Every student is told and reads both texts. Answer sheets and marks stay as
                      they are; each sheet keeps the instructions it was written for.</p>
                    <label className="block text-xs font-medium text-slate-600">Corrected instructions
                      <textarea className={input} rows={3} maxLength={5000} value={correction.text}
                        onChange={(e) => setCorrection({ ...correction, text: e.target.value })} />
                    </label>
                    <ReasonField label="Reason for the correction" value={correction.reason}
                      onChange={(reason) => setCorrection({ ...correction, reason })} />
                    <span className="flex gap-2">
                      <button type="button" className={small}
                        disabled={!correction.reason.trim() || !correction.text.trim() || correction.text.trim() === settings.instructions}
                        onClick={() => void run(() => wf.correctInstructions(assessmentId, correction.text, correction.reason)
                          .then(() => { setCorrection(null); onSaved(); }), "The instructions were corrected and the students told.")}>
                        Save the correction</button>
                      <button type="button" className={small} onClick={() => setCorrection(null)}>Cancel</button>
                    </span>
                  </div>
                )}
                <label className="flex items-center gap-2 text-sm text-slate-700">
                  <input type="checkbox" checked={draft.questions_visible}
                    onChange={(e) => setDraft({ ...draft, questions_visible: e.target.checked })} />
                  Show students the approved questions and their marks
                </label>
                <p className="-mt-2 pl-6 text-xs text-slate-500">Students never see the answers you uploaded, the rubric or reference material.</p>
                {hiding && <ReasonField label="Reason for hiding the questions" value={hideReason} onChange={setHideReason} />}
                <label className="flex items-center gap-2 text-sm text-slate-700">
                  <input type="checkbox" checked={draft.student_uploads_open}
                    onChange={(e) => setDraft({ ...draft, student_uploads_open: e.target.checked })} />
                  Let students upload their own answer sheet
                </label>
                <label className="block text-xs font-medium text-slate-600">Upload deadline (optional, your time zone)
                  <input className={input} type="datetime-local" value={draft.close}
                    onChange={(e) => setDraft({ ...draft, close: e.target.value })} />
                </label>
                {owner && <button type="button" className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                  disabled={hiding && !hideReason.trim()} onClick={() => void saveSettings()}>Save student settings</button>}
              </fieldset>
              <div className="mt-3"><InstructionHistory assessmentId={assessmentId} refresh={settings} /></div>
            </section>

            <section aria-label="Roster">
              {owner && (
                <div className="mb-3">
                  <label className="block text-xs font-medium text-slate-600">Add to the roster: one per line, “roll number, name”
                    <textarea aria-label="Roll numbers to add" className={input} rows={3} value={entries} placeholder={"R001, Asha Rao\nR002"}
                      onChange={(e) => setEntries(e.target.value)} disabled={busy} />
                  </label>
                  <button type="button" className={`${small} mt-2 inline-flex items-center gap-1`} disabled={busy} onClick={addEntries}>
                    <UserPlus size={13} /> Add
                  </button>
                </div>
              )}
              {rows.length === 0 ? (
                <p className="text-sm text-slate-500">No students yet. Add roll numbers, or upload answer sheets.</p>
              ) : (
                <ul className="divide-y divide-slate-100 text-sm" data-testid="roster">
                  {rows.map((r) => (
                    <li key={r.roll_no} className="flex flex-wrap items-center justify-between gap-2 py-2">
                      <span><b>{r.roll_no}</b> {r.name !== r.roll_no && <span className="text-slate-600">{r.name}</span>}</span>
                      <span className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                        <span>{r.has_account ? "Has an account" : "No account yet"}</span>
                        <span>· {r.submitted ? "Sheet received" : "No sheet yet"}</span>
                        {owner && !r.has_account && <button type="button" className={small} disabled={busy} onClick={() => void invite(r.roll_no)}>Invite</button>}
                        {owner && r.on_roster && <button type="button" className={small} disabled={busy}
                          onClick={() => setRemoval({ roll: r.roll_no, reason: "" })}>Remove</button>}
                      </span>
                      {removal?.roll === r.roll_no && (
                        <form className="w-full space-y-2 rounded-lg bg-slate-50 p-3" aria-label={`Remove ${r.roll_no}`}
                          onSubmit={(e) => {
                            e.preventDefault();
                            void run(() => wf.removeFromRoster(assessmentId, r.roll_no, removal.reason).then(() => setRemoval(null)),
                              `Removed ${r.roll_no} from the roster.${r.submitted ? " Their sheet, marks and result stay." : ""}`);
                          }}>
                          <p className="text-xs text-slate-700">{r.submitted
                            ? "The answer sheet, its marks and the result stay, and the student can still see them."
                            : "The student can no longer open this assessment or upload an answer sheet."}</p>
                          <ReasonField label={`Reason for removing ${r.roll_no}`} value={removal.reason}
                            onChange={(reason) => setRemoval({ roll: r.roll_no, reason })} />
                          <span className="flex gap-2">
                            <button type="submit" className={small} disabled={busy || !removal.reason.trim()}>Remove {r.roll_no}</button>
                            <button type="button" className={small} disabled={busy} onClick={() => setRemoval(null)}>Cancel</button>
                          </span>
                        </form>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        )}
      </CardBody>
    </Card>
  );
}
