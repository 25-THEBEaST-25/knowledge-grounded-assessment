/**
 * Client for course plans (/course-plans): outcomes, the CO-PO/PSO matrix, the attainment rule, question mapping, CO, PO
 * and PSO attainment, and how the class did. Programmes and courses side by side are in analytics.ts. A plan belongs to one faculty member; to everyone else the server answers 404.
 *
 * Attainment comes from the server as calculated. Nothing here works out a level or a share again, and nothing suggests a
 * value for the rule or a method for POs: that is the college's policy.
 */
import { authedFetch, call, json, patch, WorkflowError } from "./workflowApi";

export interface Subject { id: string; code: string; name: string }
/** As faculty typed it; null: not entered. A plan covers the assessments of its subject with the same term. */
export interface Term { academic_year: string | null; semester: string | null }
export interface PlanRow extends Term { id: string; subject: Subject; outcomes: number; rule_set: boolean }
export interface PlanList { plans: PlanRow[]; subjects_without_plan: Subject[] }

export interface Rule { target_percent: number; level1_percent: number; level2_percent: number; level3_percent: number }
/** `questions`: how many questions of the assessments the plan covers now are mapped to it. */
export interface CourseOutcome { id: string; code: string; description: string; questions: number }
export type ProgrammeKind = "PO" | "PSO";
export interface ProgrammeOutcome { id: string; kind: ProgrammeKind; code: string; description: string }
export type Strength = 1 | 2 | 3;
export interface Mapping { course_outcome_id: string; programme_outcome_id: string; strength: Strength }
export type Method = "weighted_mean" | "scaled_strength";
export interface Plan extends Term {
  id: string; subject: Subject;
  programme_id: string | null;
  /** How PO and PSO attainment is calculated; null until faculty have chosen, and then nothing is. */
  po_method: Method | null;
  /** The account's assessments of the subject that the plan does not cover, because their term is another. */
  left_out: ({ id: string; title: string } & Term)[];
  /** null until faculty have entered it. */
  rule: Rule | null;
  outcomes: CourseOutcome[]; programme_outcomes: ProgrammeOutcome[]; mappings: Mapping[];
}

export interface PlanQuestion { id: string; question: string; text: string; max_marks: number | null; course_outcome_id: string | null }
export interface PlanAssessment { id: string; title: string; questions: PlanQuestion[] }
export interface Questions { assessments: PlanAssessment[] }

/** The figures exist only when the status is `calculated`. Level 0 is then a real level, not a missing one. `undecided`: students
 * left out because nobody decided the marks of one of their answers; null when nothing could be calculated for anybody. */
export type Figures = { questions: number; undecided: number | null; /** Left out: their questions are out of 0. */ no_maximum: number | null } & (
  | { status: "rule_not_set" | "no_questions" | "no_data"; students: null; reached: null; share_percent: null; level: null }
  | { status: "calculated"; students: number; reached: number; share_percent: number; level: 0 | 1 | 2 | 3 }
);
export type OutcomeAttainment = { id: string; code: string; description?: string } & Figures;
export interface AssessmentAttainment {
  id: string; title: string;
  /** Students with an answer sheet; those whose current sheet has a published result. */
  sheets: number; results: number;
  outcomes: OutcomeAttainment[]; unmapped_questions: { id: string; question: string; text: string }[];
}
export interface Attainment { rule: Rule | null; results: number; outcomes: OutcomeAttainment[]; assessments: AssessmentAttainment[] }

export type PoStatus = "calculated" | "method_not_chosen" | "rule_not_set" | "not_mapped" | "no_data";
/** One CO of a PO's sum. `contribution` is level x strength; null when the CO has no level or no method is chosen. */
export interface Contribution {
  id: string; code: string; status: OutcomeAttainment["status"]; level: number | null; strength: Strength; contribution: number | null;
}
/** `value` = `total` / `divisor`. `left_out`: codes of the mapped COs without a level, which are in neither. */
export interface PoAttainment {
  id: string; kind: ProgrammeKind; code: string; description: string; status: PoStatus; value: number | null;
  total: number | null; divisor: number | null; used: number; left_out: string[]; contributions: Contribution[];
}
export interface ProgrammeAttainment { method: Method | null; rule_set: boolean; results: number; outcomes: PoAttainment[] }

/** Of published results of current sheets. No figure is null or 0 by guess: null means there is none. */
export interface Distribution {
  results: number; without_percent: number; unpublished: number;
  /** On the roster of an assessment without an answer sheet in it. */ without_sheet: number;
  mean: number | null; median: number | null; min: number | null; max: number | null;
  bands: { from: number; to: number; count: number }[];
  questions: { id: string; assessment: string; question: string; text: string; answers: number; without_percent: number; mean_percent: number | null }[];
}

export interface Paged<T> { total: number; page: number; page_size: number; rows: T[] }
export interface StudentRow {
  roll_no: string; name: string; results: number; marks: number | null; max_marks: number | null; percent: number | null;
  /** `reached`: null when it cannot be said. `undecided`: nobody decided the marks of one of the answers. */
  outcomes: { id: string; code: string; percent: number | null; undecided: boolean; reached: boolean | null }[];
}
export interface StudentPage extends Paged<StudentRow> { rule_set: boolean; target_percent: number | null; unpublished: number; outcomes: { id: string; code: string }[] }
export type StudentSort = "roll_no" | "name" | "percent";
export type Report = "co-attainment" | "po-attainment" | "student-performance";

export type OutcomeFields = { code: string; description: string; kind?: ProgrammeKind };
/** The two lists of outcomes have the same routes under different names. */
export type OutcomeList = "outcomes" | "programme-outcomes";

/** "2026-27, Semester 5"; "No term" when nothing was entered. */
export const termText = (t: Term) => [t.academic_year, t.semester].filter(Boolean).join(", ") || "No term";

const del: RequestInit = { method: "DELETE" };

export const coursePlans = {
  list: () => call<PlanList>("/course-plans"),
  create: (subjectId: string, term?: Term) => call<Plan>("/course-plans", json({ subject_id: subjectId, ...term })),
  get: (id: string) => call<Plan>(`/course-plans/${id}`),
  remove: (id: string) => call(`/course-plans/${id}`, del),
  setTerm: (id: string, term: Term) => call<Plan>(`/course-plans/${id}/term`, patch(term)),
  setProgramme: (id: string, programmeId: string | null) => call<Plan>(`/course-plans/${id}/programme`, patch({ programme_id: programmeId })),
  setMethod: (id: string, method: Method | null) => call<Plan>(`/course-plans/${id}/method`, patch({ method })),
  setRule: (id: string, rule: Rule) => call<Plan>(`/course-plans/${id}/rule`, patch(rule)),
  clearRule: (id: string) => call<Plan>(`/course-plans/${id}/rule`, del),
  addOutcome: (id: string, list: OutcomeList, fields: OutcomeFields) => call<Plan>(`/course-plans/${id}/${list}`, json(fields)),
  changeOutcome: (id: string, list: OutcomeList, outcomeId: string, fields: Partial<OutcomeFields>) =>
    call<Plan>(`/course-plans/${id}/${list}/${outcomeId}`, patch(fields)),
  removeOutcome: (id: string, list: OutcomeList, outcomeId: string) => call<Plan>(`/course-plans/${id}/${list}/${outcomeId}`, del),
  /** One cell of the matrix; null empties it. */
  setMapping: (id: string, courseOutcomeId: string, programmeOutcomeId: string, strength: Strength | null) =>
    call<Plan>(`/course-plans/${id}/mappings`,
      patch({ course_outcome_id: courseOutcomeId, programme_outcome_id: programmeOutcomeId, strength })),
  questions: (id: string) => call<Questions>(`/course-plans/${id}/questions`),
  /** null: the question assesses no CO of this plan. */
  mapQuestion: (id: string, questionId: string, courseOutcomeId: string | null) =>
    call<Questions>(`/course-plans/${id}/questions/${questionId}`, patch({ course_outcome_id: courseOutcomeId })),
  attainment: (id: string) => call<Attainment>(`/course-plans/${id}/attainment`),
  programmeAttainment: (id: string) => call<ProgrammeAttainment>(`/course-plans/${id}/programme-attainment`),
  distribution: (id: string) => call<Distribution>(`/course-plans/${id}/distribution`),
  assessmentDistribution: (id: string) => call<Distribution>(`/assessments/${id}/distribution`),
  students: (id: string, sort: StudentSort, order: "asc" | "desc", page: number) =>
    call<StudentPage>(`/course-plans/${id}/students?sort=${sort}&order=${order}&page=${page}&page_size=25`),
  setAssessmentTerm: (assessmentId: string, term: Term) => call<Term>(`/assessments/${assessmentId}/term`, patch(term)),
  /** Saves the CSV file under the name the server gave it. */
  download: async (id: string, report: Report) => {
    await saveReport(`/course-plans/${id}/export/${report}`, `${report}.csv`);
  },
};

export async function saveReport(path: string, otherwise: string) {
  const res = await authedFetch(path);
  if (!res.ok) throw new WorkflowError(res.status, "The report could not be made. Nothing was downloaded; try again.");
  const url = URL.createObjectURL(await res.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? otherwise;
  link.click();
  URL.revokeObjectURL(url);
}
