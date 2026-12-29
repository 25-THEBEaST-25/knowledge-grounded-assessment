/**
 * Client for the REAL assessment-workflow backend (/assessments, /submissions, /responses).
 *
 * Every request is made as the signed-in account (lib/session.ts): the session cookie, and the CSRF token on writes.
 * The server decides from the account's role and memberships what it may see and do. Nothing here is demo data.
 */
import { accountFetch, AccountError } from "./session";

export class WorkflowError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** A request as the signed-in account. Used here and by the older /handwritten and /materials calls in api.ts.
 * Throws WorkflowError(0) when the backend cannot be reached. */
export async function authedFetch(path: string, init: RequestInit = {}): Promise<Response> {
  try {
    return await accountFetch(path, init);
  } catch (e) {
    if (e instanceof AccountError) {
      throw new WorkflowError(0, "Cannot reach the backend. Check the connection, then try again.");
    }
    throw e;
  }
}

export const NOT_SIGNED_IN = "Not signed in, or your session has ended: sign in again.";

/** FastAPI's list of what is wrong with a request, as text: "criteria 2, max marks: Input should be greater than 0". */
function invalidFields(errors: { loc: (string | number)[]; msg: string }[]): string {
  const field = (loc: (string | number)[]) => loc.slice(1) // without "body"
    .map((part) => (typeof part === "number" ? ` ${part + 1}` : `, ${part.replaceAll("_", " ")}`)).join("").slice(2);
  return `Please check the form. ${errors.map((e) => `${field(e.loc) || "form"}: ${e.msg}`).join("; ")}.`;
}

/** A JSON request. Used here and by coursePlans.ts. */
export async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await authedFetch(path, init);
  if (!res.ok) {
    let detail = "";
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail
        : Array.isArray(body.detail) ? invalidFields(body.detail) : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    const msg =
      res.status === 401 ? NOT_SIGNED_IN
        : res.status === 503 ? detail || "Service unavailable."
          : detail || `Request failed (${res.status}).`;
    throw new WorkflowError(res.status, msg);
  }
  return (await res.json()) as T;
}

export const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export interface Criterion { code?: string; description: string; max_marks: number; partial_credit: boolean }
export interface Item {
  id: string; full_id: string; text: string; max_marks: number | null; approved: boolean; issues: string[];
  /** An answer to it was marked by faculty or the AI: changing its maximum marks needs a reason. */
  marked: boolean;
  model_answer: string | null; rubric: Criterion[] | null;
}
export interface DocRow { id?: string; kind: string; filename: string; approved: boolean; version: number; index_status: string }
/** Why question content is locked, if it is: students were shown it. The server refuses changes with 409.
 * `answered`: shown questions have an answer sheet, so hiding or unpublishing no longer lifts the lock. */
export interface ContentLock { questions_shown: boolean; results_published: boolean; answered: boolean }
export interface AssessmentDetail {
  id: string; title: string; status: string; subject: string; items: Item[]; documents: DocRow[];
  /** null: not entered. Course plans with the same term count the assessment. */
  academic_year: string | null; semester: string | null;
  /** What this account may do here. The server checks again on every request. */
  my_role: "owner" | "grader" | null; can_publish: boolean; can_manage: boolean;
  content_lock: ContentLock;
  /** `open`: saving new material now pauses the students' uploads until the next approval. */
  student_uploads: StudentAccess["uploads"];
  /** Students have submitted under the instructions: only a correction with a reason changes them. */
  instructions_answered: boolean;
  /** Students were once shown other questions: an answer sheet needs confirmation that it answers the present ones. */
  questions_changed_since_shown: boolean;
}
export interface AssessmentRow {
  id: string; title: string; status: string; subject: string; is_demo: boolean;
  my_role?: "owner" | "grader"; can_publish?: boolean;
}
/** Over the assessments this account owns or grades, current answer sheets only. */
export interface FacultyOverviewNumbers {
  assessments: number;
  /** Not published, and not being read or evaluated right now. Includes `waiting_to_publish`: fully marked. */
  sheets_waiting: number; waiting_to_publish: number;
  results_published: number;
  /** null: no published result to take a mean of. Never shown as 0. */
  mean_percent: number | null;
}
/** The owner's permission for one new answer sheet of a student who already has one. */
export interface OpenReplacement { closes_at: string; state: "open" | "paused"; reason: string; requested: boolean; hidden: boolean }
export interface Dashboard {
  assessment: { id: string; title: string; status: string; subject: string; is_demo: boolean };
  documents: DocRow[];
  submissions: { id: string; roll_no: string; name: string; filename: string; status: string; error: string | null;
    /** Approved questions whose answer was never read from the sheet, e.g. approved after it was read. */
    missing_answers: string[]; replaced_by: string | null; replacement_open: OpenReplacement | null }[];
  submissions_by_status: Record<string, number>;
  question_progress: Record<string, { responses: number; evaluated: number; reviewed: number; needs_review: number }>;
  review_queue: { response_id: string; submission_id: string; roll_no: string; subquestion: string; reasons: string[] }[];
  results: { submission_id: string; roll_no: string; name: string; ai_total: number | null; final_total: number | null; max_total: number; status: string; published: boolean; replaced: boolean }[];
}
export interface CriterionView {
  code: string; description: string; max_marks: number; awarded: number | null; flags: string[];
  /** seen: text describes what the AI saw in a picture, and ocr_quote holds words it took from the read text. Otherwise
   * text claims to be the student's words (quote_in_answer: checked against the answer; null for older evaluations);
   * rationale is model-generated reasoning; source_refs name the approved passages it relied on. */
  evidence: { status: string; text: string; confidence: number; source_refs: string[]; rationale: string; quote_in_answer: boolean | null; seen: boolean; ocr_quote: string } | null;
}
/** One of the two separate AI readings of an answer. A criterion occurs twice if the reading contradicted itself. */
export interface ReadingView {
  reading: number;
  criteria: { code: string; status: string; text: string; rationale: string; confidence: number; source_refs: string[]; quote_in_answer: boolean | null; seen: boolean; ocr_quote: string }[];
}
/** Where an answer was read, and how the sheet it is on was read. Sheets read by earlier versions have no `reading`. */
export interface SheetRegions {
  /** A page, or in a Word document a picture or typed text. */
  regions?: { page?: number; picture?: number; typed?: boolean }[];
  reading?: {
    parts: { kind: "page" | "picture" | "typed"; number: number; method: "ocr" | "typed"; confidence: number | null; problems: string[] }[];
    /** Review reasons about the whole sheet, and about this answer only. An evaluation replaces review_reasons, not these. */
    flags: string[]; answer_flags?: string[];
  };
  /** Text above the first question number, usually a name: in no answer, never sent to the AI. */
  above_first_number?: string;
}
export interface ResponseView {
  id: string; subquestion: string; question_text: string; model_answer: string | null; student_text: string;
  /** No visible model answer: AI marks compare with nothing and cannot be accepted, and the result cannot be published. */
  model_answer_empty: boolean;
  detected: boolean; extraction_edited: boolean; needs_review: boolean; review_reasons: string[];
  region_ref: SheetRegions;
  ocr_confidence: number; mapping_confidence: number; evaluator_confidence: number; overall_confidence: number;
  confidence_band: string; accepted_failed_evaluation: boolean; ai_marks: number | null; max_marks: number; final_marks: number | null; reviewed: boolean;
  /** The latest review no longer counts: the question's maximum changed after it. Its own maximum is null if unknown. */
  review_outdated: { final_marks: number; max_marks: number | null } | null;
  /** "question", "model answer": changed after the AI evaluated this answer. Its marks are kept but cannot be accepted. */
  ai_outdated: string[];
  /** Names the texts on this page. Sent back with a review: 409 if one has changed since. */
  texts_version: string;
  /** "question", "model answer", "answer": changed after a person decided the marks. Publishing waits for a new decision. */
  changed_since_review: string[];
  /** The evaluation ran, but no AI evaluator exists for this type of answer: there are no AI marks. */
  no_evaluator: boolean;
  /** The marks come from comparing the chosen option with the model answer: no AI was asked. */
  by_rules: boolean;
  /** Sums of the answer that do not add up as they were read: to be checked, not a judgement. */
  sums_that_differ: string[];
  /** Both AI readings of the current text; empty if it was read once or not at all. */
  readings: ReadingView[];
  /** The criteria on which they differ. If there are any, there are no AI marks: a person decides. */
  readings_differ: string[];
  /** What the AI's criteria add up to, when that is more than the question's maximum. */
  ai_marks_before_limit: number | null;
  criteria: CriterionView[];
  plan: { id: string; type: string; status: string; tasks: { evaluator: string; status: string; reason: string; attempts: number; error: string | null }[] } | null;
  retrieval: { status: string; sources: { ref: string; source: string; doc_type: string; scope: string; score: number }[] } | null;
  reviews: { reviewer: string; action: string; ai_marks: number | null; final_marks: number; max_marks: number | null; comment: string; at: string }[];
  provenance: {
    model: string; prompt_version: string; prompt_sha256: string; answer_sha256: string; evaluated_at: string;
    retrieval: { status: string; refs: string[] };
  } | null;
  history: { plan_id: string; status: string; current: boolean; at: string; model: string | null; prompt_version: string | null; readings_differ: string[]; errors: string[];
    /** The steps this run took, in order; null for a run from before they were recorded. */
    workflow: { version: number; steps: string[] } | null }[];
}
/** The questions and instructions an answer sheet was uploaded for. Recorded once, never changed. */
export interface SheetTask {
  by_student: boolean; questions_shown: boolean; questions: { id: string; text: string; max_marks: number | null }[];
  instructions: string; instructions_version: string | null; instructions_current: boolean; questions_current: boolean;
}
/** One version of the instructions; `at` and `by` are null if nobody recorded who set the first one. */
export interface InstructionVersion {
  version: number; text: string; version_id: string | null; at: string | null; by: string | null; correction: boolean; reason: string | null;
}
export interface SubmissionView {
  /** null: uploaded before this was recorded. */
  task: SheetTask | null;
  /** The newer sheet that counts instead of this one; the earlier one this sheet replaced. */
  replaced_by: string | null; replaces: string | null; replacement_open: OpenReplacement | null;
  id: string; assessment_id: string; student: { roll_no: string; name: string }; filename: string; status: string; error: string | null;
  ocr_confidence: number | null;
  /** False after any OCR text correction: faculty must confirm again before evaluation. */
  ocr_review_confirmed: boolean;
  missing_answers: string[];
  result: { ai_total: number | null; final_total: number | null; max_total: number; status: string; overall_confidence: number; review_required: boolean; flags: string[]; published: boolean } | null;
  responses: ResponseView[];
}
export interface StudentResult {
  assessment: string; final_total: number; max_total: number;
  questions: { subquestion: string; question_text: string; final_marks: number; max_marks: number; comment: string; criteria: { description: string; max_marks: number }[] }[];
}

/** One published result of the student's current sheet, for GET /students/me/progress. A percentage is null when there is none. */
export interface ProgressResult {
  assessment_id: string; assessment: string; subject: string; submitted_at: string;
  final_total: number | null; max_total: number; percent: number | null;
  questions: { question: string; question_text: string; final_marks: number | null; max_marks: number; percent: number | null }[];
}

export interface RosterRow { roll_no: string; name: string; on_roster: boolean; has_account: boolean; submitted: boolean; replacement?: OpenReplacement }

export interface StudentAccess {
  instructions: string; questions_visible: boolean; student_uploads_open: boolean; uploads_close_at: string | null;
  /** `paused`: open uploads stopped by a change of the faculty; the deadline moves by the time lost. */
  uploads: "open" | "closed" | "paused" | "deadline_passed" | "not_ready";
}
export interface MySubmission { id: string; filename: string; submitted_at: string; by_you: boolean; status: string; published: boolean }
export interface MyAssessment {
  id: string; title: string; subject: string; instructions: string; questions_available: boolean;
  uploads: StudentAccess["uploads"]; uploads_close_at: string | null; can_upload: boolean; submissions: MySubmission[];
  replacement: OpenReplacement | null;
  /** A pause lasts until hidden questions are shown again, not only until an approval. */
  uploads_wait_for_questions: boolean;
  questions?: { id: string; text: string; max_marks: number | null }[];
  /** Names the questions shown, null if none are. Sent back with the answer sheet: 409 if they have changed since. */
  questions_version?: string | null;
  /** The same for the instructions, null if there are none. */
  instructions_version?: string | null;
}

/** What a student was told about a change by faculty. `reason` is plain text written by faculty. */
export interface StudentNotice {
  id: string; assessment_id: string; assessment: string; kind: string; reason: string | null; at: string;
  details: { from?: string; to?: string; requested?: boolean; replacement_withdrawn?: boolean; submitted?: boolean; deadline?: string | null; moved?: boolean; deadline_moves?: boolean };
}

export const patch = (body: unknown): RequestInit => ({ ...json(body), method: "PATCH" });

export const wf = {
  list: () => call<AssessmentRow[]>("/assessments"),
  facultyOverview: () => call<FacultyOverviewNumbers>("/faculty/overview"),
  create: (b: { subject_code: string; subject_name: string; title: string }) => call<{ id: string }>("/assessments", json(b)),
  get: (id: string) => call<AssessmentDetail>(`/assessments/${id}`),
  upload: (id: string, kind: string, file: File) => {
    const f = new FormData(); f.append("kind", kind); f.append("file", file);
    return call<{ duplicate: boolean; items: number; problems?: string[] }>(`/assessments/${id}/documents`, { method: "POST", body: f });
  },
  editItem: (id: string, sq: string, b: { text?: string; max_marks?: number; marks_reason?: string; model_answer?: string; criteria?: Criterion[] }) =>
    call(`/assessments/${id}/subquestions/${sq}`, { ...json(b), method: "PATCH" }),
  approve: (id: string) => call<{ approved_items: number; issues: { full_id: string; issues: string[]; note?: string }[]; rag: { status: string; chunks: number; detail?: string }; not_read?: { filename: string; problems: string[] }[] }>(`/assessments/${id}/approve`, { method: "POST" }),
  submit: (id: string, roll: string, name: string, file: File, answersCurrentQuestions = false) => {
    const f = new FormData(); f.append("roll_no", roll); f.append("student_name", name); f.append("file", file);
    if (answersCurrentQuestions) f.append("answers_current_questions", "true");
    return call<{ submission_id: string; duplicate: boolean }>(`/assessments/${id}/submissions`, { method: "POST", body: f });
  },
  process: (sid: string, force = false) => call(`/submissions/${sid}/process?force=${force}`, { method: "POST" }),
  evaluate: (sid: string, force = false) => call(`/submissions/${sid}/evaluate?force=${force}`, { method: "POST" }),
  confirmOcrReview: (sid: string) =>
    call<{ confirmed: boolean; submission_id: string }>(
      `/submissions/${sid}/confirm-ocr`,
      { method: "POST" },
    ),
  dashboard: (id: string) => call<Dashboard>(`/assessments/${id}/dashboard`),
  submission: (sid: string) => call<SubmissionView>(`/submissions/${sid}`),
  review: (rid: string, b: { action: string; final_marks?: number; comment?: string; max_marks?: number; ai_marks?: number | null; texts_version?: string }) => call<ResponseView>(`/responses/${rid}/review`, json(b)),
  correctText: (rid: string, text: string) => call(`/responses/${rid}/text`, { ...json({ text }), method: "PATCH" }),
  publish: (sid: string) => call(`/submissions/${sid}/publish`, { method: "POST" }),
  /** Withdraw a published result for a correction; the reason is recorded in the audit log. */
  unpublish: (sid: string, reason: string, message: string) => call(`/submissions/${sid}/unpublish`, json({ reason, message })),
  pageUrl: async (sid: string, page: number): Promise<string> => {
    const res = await authedFetch(`/submissions/${sid}/page/${page}`);
    if (!res.ok) throw new WorkflowError(res.status, "Could not load the answer-sheet page.");
    return URL.createObjectURL(await res.blob());
  },
  /** The answer sheet as it was uploaded. */
  originalUrl: async (sid: string): Promise<string> => {
    const res = await authedFetch(`/submissions/${sid}/file`);
    if (!res.ok) throw new WorkflowError(res.status, "Could not download the original answer sheet.");
    return URL.createObjectURL(await res.blob());
  },
  myResults: () => call<StudentResult[]>("/students/me/results"),
  /** The student's own published results in date order of their answer sheets (services/attainment.py). */
  myProgress: () => call<{ results: ProgressResult[] }>("/students/me/progress"),
  // Students: assigned assessments and their own upload (services/student_portal.py)
  myAssessments: () => call<MyAssessment[]>("/students/me/assessments"),
  myNotices: () => call<StudentNotice[]>("/students/me/notices"),
  myAssessment: (id: string) => call<MyAssessment>(`/students/me/assessments/${id}`),
  uploadMine: (id: string, file: File, seen: Pick<MyAssessment, "questions_version" | "instructions_version">) => {
    const f = new FormData(); f.append("file", file);
    f.append("questions_version", seen.questions_version ?? "");
    f.append("instructions_version", seen.instructions_version ?? "");
    return call<{ submission_id: string; status: string }>(`/students/me/assessments/${id}/submissions`, { method: "POST", body: f });
  },
  // Owners: roster and what students see
  roster: (id: string) => call<RosterRow[]>(`/assessments/${id}/students`),
  addToRoster: (id: string, students: { roll_no: string; name?: string }[]) =>
    call<{ added: string[]; already_on_roster: string[] }>(`/assessments/${id}/students`, json({ students })),
  /** The student reads the reason. */
  removeFromRoster: (id: string, roll: string, reason: string) =>
    call(`/assessments/${id}/students/${encodeURIComponent(roll)}`, { ...json({ reason }), method: "DELETE" }),
  instructions: (id: string) => call<InstructionVersion[]>(`/assessments/${id}/instructions`),
  /** Students read the reason and both texts. `until`: those who answered may send a new sheet until then; null: they may not. */
  correctInstructions: (id: string, instructions: string, reason: string, until: string | null) =>
    call<{ versions: InstructionVersion[]; replacements: { permitted?: string[]; already_permitted?: string[]; published_before?: string[] } }>(
      `/assessments/${id}/instructions/corrections`, json({ instructions, reason, replacements_until: until })),
  permitReplacement: (id: string, roll: string, body: { reason: string; closes_at: string; requested: boolean }) =>
    call<RosterRow[]>(`/assessments/${id}/students/${encodeURIComponent(roll)}/replacement`, json(body)),
  withdrawReplacement: (id: string, roll: string, reason: string) =>
    call<RosterRow[]>(`/assessments/${id}/students/${encodeURIComponent(roll)}/replacement`, { ...json({ reason }), method: "DELETE" }),
  studentAccess: (id: string) => call<StudentAccess>(`/assessments/${id}/student-access`),
  /** `hide_reason`: needed to hide questions students see; they read it. */
  setStudentAccess: (id: string, b: Partial<Omit<StudentAccess, "uploads">> & { hide_reason?: string }) =>
    call<StudentAccess>(`/assessments/${id}/student-access`, patch(b)),
};
