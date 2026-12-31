/**
 * Client for course plans (/course-plans): outcomes, the CO-PO/PSO matrix, the attainment rule, assessment weights, target
 * levels, question mapping, CO, PO and PSO attainment, weak outcomes, the trend over terms, and how the class did. Programmes and courses side by side are in analytics.ts. A plan belongs to one faculty member; to everyone else the server answers 404.
 *
 * Attainment comes from the server as calculated. Nothing here works out a level or a share again, and nothing suggests a
 * value for the rule, a weight, a target level or a method for POs: that is the college's policy.
 */
import { authedFetch, call, json, patch, WorkflowError } from "./workflowApi";

export interface Subject { id: string; code: string; name: string }
/** As faculty typed it; null: not entered. A plan covers the assessments of its subject with the same term. */
export interface Term { academic_year: string | null; semester: string | null }
export interface PlanRow extends Term { id: string; subject: Subject; outcomes: number; rule_set: boolean }
export interface PlanList { plans: PlanRow[]; subjects_without_plan: Subject[] }

export interface Rule { target_percent: number; level1_percent: number; level2_percent: number; level3_percent: number }
/** The level COs, and POs and PSOs, should reach, up to 3; null: nothing is judged. Not the target mark, which is in the rule. */
export interface Targets { co_target_level: number | null; po_target_level: number | null }
/** `questions`: how many questions of the assessments the plan covers now are mapped to it. */
export interface CourseOutcome { id: string; code: string; description: string; questions: number }
export type ProgrammeKind = "PO" | "PSO";
export interface ProgrammeOutcome { id: string; kind: ProgrammeKind; code: string; description: string }
export type Strength = 1 | 2 | 3;
export interface Mapping { course_outcome_id: string; programme_outcome_id: string; strength: Strength }
export type Method = "weighted_mean" | "scaled_strength";
export interface Plan extends Term, Targets {
  id: string; subject: Subject;
  programme_id: string | null;
  /** How PO and PSO attainment is calculated; null until faculty have chosen, and then nothing is. */
  po_method: Method | null;
  /** The account's assessments of the subject that the plan does not cover, because their term is another. */
  left_out: ({ id: string; title: string } & Term)[];
  /** null until faculty have entered it. */
  rule: Rule | null;
  /** By assessment, of those the plan covers. Empty: all marks count together. */
  weights: Record<string, number>;
  outcomes: CourseOutcome[]; programme_outcomes: ProgrammeOutcome[]; mappings: Mapping[];
}

export interface PlanQuestion { id: string; question: string; text: string; max_marks: number | null; course_outcome_id: string | null }
export interface PlanAssessment { id: string; title: string; questions: PlanQuestion[] }
export interface Questions { assessments: PlanAssessment[] }

/** The figures exist only when the status is `calculated`. With assessment weights the level of the whole plan is a mean of the
 * levels in each assessment: it can be a fraction, and there is no share of students behind it. Level 0 is then a real level, not a missing one. `undecided`: students
 * left out because nobody decided the marks of one of their answers; null when nothing could be calculated for anybody. */
export type Figures = { questions: number; undecided: number | null; /** Left out: their questions are out of 0. */ no_maximum: number | null } & (
  | { status: "rule_not_set" | "no_questions" | "no_data" | "weights_incomplete"; students: null; reached: null; share_percent: null; level: null }
  | { status: "calculated"; students: number; reached: number; share_percent: number; level: 0 | 1 | 2 | 3 }
  | { status: "calculated"; students: null; reached: null; share_percent: null; level: number }
);
export type OutcomeAttainment = { id: string; code: string; description?: string } & Figures;
/** Against the target level. `gap` is target - attainment, negative above it. Both null without a target or without a figure. */
export interface Judged { gap: number | null; met: boolean | null }
/** `total` / `divisor` is the level. `left_out`: titles of the assessments in which the CO has no level, in neither sum. */
export interface WeightedMean {
  total: number | null; divisor: number | null; left_out: string[];
  assessments: { id: string; title: string; weight: number; status: Figures["status"]; level: number | null; product: number | null }[];
}
export type PlanOutcomeAttainment = OutcomeAttainment & Judged & { description: string; weighted: WeightedMean | null };
/** `without`: assessments with a question of a CO and no weight although another has one. No CO has a level until they have. */
export interface Weighting { status: "none" | "incomplete" | "complete"; without: { id: string; title: string }[] }
export interface AssessmentAttainment {
  id: string; title: string; weight: number | null;
  /** Students with an answer sheet; those whose current sheet has a published result. */
  sheets: number; results: number;
  outcomes: OutcomeAttainment[]; unmapped_questions: { id: string; question: string; text: string }[];
}
export interface Attainment {
  rule: Rule | null; results: number; target_level: number | null; weighting: Weighting; outcomes: PlanOutcomeAttainment[]; assessments: AssessmentAttainment[];
}

export type PoStatus = "calculated" | "weights_incomplete" | "method_not_chosen" | "rule_not_set" | "not_mapped" | "no_data";
/** One CO of a PO's sum. `contribution` is level x strength; null when the CO has no level or no method is chosen. */
export interface Contribution {
  id: string; code: string; status: OutcomeAttainment["status"]; level: number | null; strength: Strength; contribution: number | null;
}
/** `value` = `total` / `divisor`. `left_out`: codes of the mapped COs without a level, which are in neither. */
export interface PoAttainment extends Judged {
  id: string; kind: ProgrammeKind; code: string; description: string; status: PoStatus; value: number | null;
  total: number | null; divisor: number | null; used: number; left_out: string[]; contributions: Contribution[];
}
export interface ProgrammeAttainment { method: Method | null; rule_set: boolean; results: number; target_level: number | null; weighting: Weighting; outcomes: PoAttainment[] }

export type OutcomeKind = "CO" | ProgrammeKind;
/** Below its target. What the published results show about it, not why: for a CO its questions with the lowest means and its
 * level in each assessment, for a PO or PSO the COs in it. `highest_possible`: under scaled strength, if all those COs were at 3. */
export interface WeakOutcome {
  id: string; kind: OutcomeKind; code: string; description: string; value: number; target: number; gap: number;
  questions: { id: string; assessment: string; question: string; text: string; mean_percent: number; answers: number }[];
  assessments: { id: string; title: string; level: number; reached: number; students: number; share_percent: number }[];
  cos: { id: string; code: string; level: number; strength: Strength }[]; highest_possible: number | null;
}
export interface WeakOutcomes extends Targets {
  /** Outcomes with a target and a figure. */ judged: number;
  without_figure: { kind: OutcomeKind; code: string; status: PoStatus | Figures["status"] }[]; weak: WeakOutcome[];
}

/** One course plan of the subject. */
export interface TrendTerm extends Term {
  plan_id: string; current: boolean; first_sheet_at: string | null; results: number; rule: Rule | null; method: Method | null;
  weighting: Weighting["status"]; weights: { assessment: string; weight: number }[];
}
export type TrendStatus = PoStatus | Figures["status"] | "not_in_plan";
export interface TrendOutcome {
  kind: OutcomeKind; code: string; descriptions_differ: boolean; /** The COs or strengths behind a PO are not the same. */ mapping_differs: boolean;
  /** One for each term, in the same order. */ values: { status: TrendStatus; value: number | null; description: string | null }[];
}
/** `differs`: what is not the same in the terms that have a figure, so that their figures are not on one scale. */
export interface Trend { terms: TrendTerm[]; differs: { rule: boolean; weights: boolean; method: boolean }; outcomes: TrendOutcome[] }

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
interface OfClass { rule_set: boolean; /** The plan has assessment weights. */ weighted: boolean; target_percent: number | null; unpublished: number; outcomes: { id: string; code: string }[] }
export interface StudentPage extends Paged<StudentRow>, OfClass {}
export type StudentSort = "roll_no" | "name" | "percent";
export type Report = "co-attainment" | "po-attainment" | "student-performance";

/** Everything on the printable page, read at one moment. */
export interface PlanReport extends Term {
  made_at: string; subject: Subject; programme: { name: string; department: string; institution: string } | null;
  attainment: Attainment; programme_attainment: ProgrammeAttainment; weak_outcomes: WeakOutcomes; distribution: Distribution;
  /** What is not in the figures, a line for each. */ missing: string[];
  /** Only when asked for, and then recorded. */ students: (OfClass & { students: StudentRow[] }) | null;
}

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
  /** null removes the weight of an assessment; those not named keep theirs. */
  setWeights: (id: string, weights: Record<string, number | null>) => call<Plan>(`/course-plans/${id}/weights`, patch({ weights })),
  clearWeights: (id: string) => call<Plan>(`/course-plans/${id}/weights`, del),
  setTargets: (id: string, targets: Targets) => call<Plan>(`/course-plans/${id}/targets`, patch(targets)),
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
  weakOutcomes: (id: string) => call<WeakOutcomes>(`/course-plans/${id}/weak-outcomes`),
  trend: (id: string) => call<Trend>(`/course-plans/${id}/trend`),
  /** With the students it names them, and the server records that it was made. */
  report: (id: string, students: boolean) => call<PlanReport>(`/course-plans/${id}/report${students ? "?students=true" : ""}`),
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
