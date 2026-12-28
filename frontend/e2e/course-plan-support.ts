import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { API_URL, csrf, evaluatedSubmission, getSubmission, publish, reviewAll, unique } from "./support";

export const nav = (page: Page) => page.getByRole("navigation", { name: "Main" });
export const RULE_FIELDS = ["Target mark", "Level 1 cut-off", "Level 2 cut-off", "Level 3 cut-off"];

export async function newPlan(page: Page) {
  await page.goto("/faculty/course-plans");
  await page.getByRole("button", { name: "Create a course plan for CN301" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "CN301 Computer Networks" })).toBeVisible();
}

export async function addCourseOutcome(page: Page, code: string, description: string) {
  const form = page.getByRole("form", { name: "Add a course outcome" });
  await form.getByLabel("Code").fill(code);
  await form.getByLabel("Description").fill(description);
  await form.getByRole("button", { name: "Add" }).click();
  await expect(page.getByTestId("course-outcomes").getByRole("listitem").filter({ hasText: description })).toBeVisible();
}

export async function addProgrammeOutcome(page: Page, kind: "PO" | "PSO", code: string, description: string) {
  const form = page.getByRole("form", { name: "Add a PO or PSO" });
  await form.getByLabel("Kind").selectOption(kind);
  await form.getByLabel("Code").fill(code);
  await form.getByLabel("Description").fill(description);
  await form.getByRole("button", { name: "Add" }).click();
  await expect(page.getByTestId("programme-outcomes").getByRole("listitem").filter({ hasText: description })).toBeVisible();
}

export async function enterRule(page: Page, values: [string, string, string, string]) {
  for (const [i, value] of values.entries()) await page.getByLabel(RULE_FIELDS[i]).fill(value);
  await page.getByRole("button", { name: "Save rule" }).click();
}

/** The admin removes this account from the assessment it owns. */
/** The row of a CO in the attainment table of the whole plan, or of one assessment. */
export const attained = (page: Page, code: string, of = "The whole plan") =>
  page.getByRole("table", { name: `CO attainment: ${of}` }).getByRole("row").filter({ has: page.getByRole("rowheader", { name: code }) });

/** A published result whose first question got `marks` of 4, decided by a person. */
export async function publishedWith(request: APIRequestContext, assessmentId: string, marks: number) {
  const sid = await evaluatedSubmission(request, assessmentId, unique("R"));
  await reviewAll(request, sid);
  if (marks !== 4) { // 4 is what the fake evaluator proposes: accepted above
    const [first] = (await getSubmission(request, sid)).responses;
    const res = await request.post(`${API_URL}/responses/${first.id}/review`, {
      headers: await csrf(request), data: { action: "MODIFY", final_marks: marks, comment: "Checked by hand" },
    });
    expect(res.ok(), await res.text()).toBeTruthy();
  }
  await publish(request, sid);
}
