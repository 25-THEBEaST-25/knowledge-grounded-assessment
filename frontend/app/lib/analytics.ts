/**
 * Client for programmes (/programmes) and the caller's course plans side by side (/faculty/course-comparison). Both are over
 * the signed-in account's own plans only: a view across several faculty members does not exist.
 */
import type { Figures, Method, Paged, PoStatus, ProgrammeKind, Subject, Term } from "./coursePlans";
import { saveReport } from "./coursePlans";
import { call, json, patch } from "./workflowApi";

export interface ProgrammeFields { institution: string; department: string; name: string }
export interface Programme extends ProgrammeFields { id: string; plans: number }

interface Course extends Term { plan_id: string; subject: Subject }
export interface ProgrammeOutcomeMean {
  kind: ProgrammeKind; code: string; status: "calculated" | "mixed_methods" | "no_data";
  mean: number | null; /** Courses with a value, and without one. */ used: number; left_out: number;
  /** The plans describe this code in different words: it may not be the same outcome. */
  descriptions_differ: boolean;
  courses: (Course & { description: string; status: PoStatus; value: number | null; left_out: string[] })[];
}
export interface ProgrammeOverview {
  programme: Programme; methods: Method[]; mixed_methods: boolean; terms: Term[];
  courses: (Course & { method: Method | null; rule_set: boolean; results: number })[];
  outcomes: ProgrammeOutcomeMean[];
}

export interface ComparedCourse extends Course {
  programme: string | null; rule_set: boolean; assessments: number; results: number; mean_percent: number | null;
  outcomes: ({ id: string; code: string } & Pick<Figures, "status" | "level" | "share_percent" | "students" | "reached">)[];
}
export interface Comparison extends Paged<ComparedCourse> { /** Every term of the account's plans, to filter by. */ terms: Term[] }

/** An empty part matches every plan. */
export interface TermFilter { academic_year: string; semester: string }
const query = (filter: TermFilter, more: Record<string, string> = {}) =>
  new URLSearchParams({ ...Object.fromEntries(Object.entries(filter).filter(([, v]) => v)), ...more }).toString();

export const analytics = {
  programmes: async () => (await call<{ programmes: Programme[] }>("/programmes")).programmes,
  createProgramme: (fields: ProgrammeFields) => call<Programme>("/programmes", json(fields)),
  changeProgramme: (id: string, fields: Partial<ProgrammeFields>) => call<Programme>(`/programmes/${id}`, patch(fields)),
  removeProgramme: (id: string) => call(`/programmes/${id}`, { method: "DELETE" }),
  overview: (id: string, filter: TermFilter) => call<ProgrammeOverview>(`/programmes/${id}/attainment?${query(filter)}`),
  download: (id: string, filter: TermFilter) => saveReport(`/programmes/${id}/export?${query(filter)}`, "programme-attainment.csv"),
  compare: (filter: TermFilter, page: number) => call<Comparison>(`/faculty/course-comparison?${query(filter, { page: String(page) })}`),
};
