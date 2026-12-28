/**
 * Client for course plans (/course-plans): outcomes, the CO-PO/PSO matrix, the attainment rule, question mapping and CO
 * attainment. A plan belongs to one faculty member; to everyone else the server answers 404.
 *
 * Attainment comes from the server as calculated. Nothing here works out a level or a share again, and nothing suggests a
 * value for the rule: that is the college's policy.
 */
import { call, json, patch } from "./workflowApi";

export interface Subject { id: string; code: string; name: string }
export interface PlanRow { id: string; subject: Subject; outcomes: number; rule_set: boolean }
export interface PlanList { plans: PlanRow[]; subjects_without_plan: Subject[] }

export interface Rule { target_percent: number; level1_percent: number; level2_percent: number; level3_percent: number }
/** `questions`: how many questions of the assessments the plan covers now are mapped to it. */
export interface CourseOutcome { id: string; code: string; description: string; questions: number }
export type ProgrammeKind = "PO" | "PSO";
export interface ProgrammeOutcome { id: string; kind: ProgrammeKind; code: string; description: string }
export type Strength = 1 | 2 | 3;
export interface Mapping { course_outcome_id: string; programme_outcome_id: string; strength: Strength }
export interface Plan {
  id: string; subject: Subject;
  /** null until faculty have entered it. */
  rule: Rule | null;
  outcomes: CourseOutcome[]; programme_outcomes: ProgrammeOutcome[]; mappings: Mapping[];
}

export interface PlanQuestion { id: string; question: string; text: string; max_marks: number | null; course_outcome_id: string | null }
export interface PlanAssessment { id: string; title: string; questions: PlanQuestion[] }
export interface Questions { assessments: PlanAssessment[] }

/** The figures exist only when the status is `calculated`. Level 0 is then a real level, not a missing one. `undecided`: students
 * left out because nobody decided the marks of one of their answers; null when nothing could be calculated for anybody. */
export type Figures = { questions: number; undecided: number | null } & (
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

export type OutcomeFields = { code: string; description: string; kind?: ProgrammeKind };
/** The two lists of outcomes have the same routes under different names. */
export type OutcomeList = "outcomes" | "programme-outcomes";

const del: RequestInit = { method: "DELETE" };

export const coursePlans = {
  list: () => call<PlanList>("/course-plans"),
  create: (subjectId: string) => call<Plan>("/course-plans", json({ subject_id: subjectId })),
  get: (id: string) => call<Plan>(`/course-plans/${id}`),
  remove: (id: string) => call(`/course-plans/${id}`, del),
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
};
