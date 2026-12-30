import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";
import { addCourseOutcome, addProgrammeOutcome, enterRule, newPlan, publishedWith } from "./course-plan-support";
import { ADMIN_EMAIL, ADMIN_PASSWORD, API_URL, approvedAssessment, csrf, evaluatedSubmission, publish, reviewAll, reviewUrl, signInFaculty, signInStudent, test, unique } from "./support";

/** What a program can find of WCAG 2.2 A and AA: names, roles, contrast, structure. It finds roughly the simpler half of all barriers and
 * replaces no test with a screen reader. */
async function check(page: Page, url: string, ready: string | RegExp) {
  if (!page.url().endsWith(url)) await page.goto(url);
  await expect(page.getByRole("heading", { name: ready }).first()).toBeVisible();
  await expect(page.getByText(/^Loading/)).toHaveCount(0); // the lists have arrived, not only the heading
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  expect.soft(violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).slice(0, 4).join(" | ")}`), url).toEqual([]);
}

test("pages without an account", async ({ page }) => {
  await check(page, "/", /./);
  await check(page, "/login", /./);
  await check(page, "/register", /./);
  await check(page, "/reset-password", /./);
  await check(page, "/roadmap", /./);
});

test("pages of the admin", async ({ page }) => {
  await page.request.post(`${API_URL}/auth/login`, { data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } });
  await check(page, "/admin", /./);
  await check(page, "/account", /./);
});

test("pages of faculty", async ({ page }) => {
  test.setTimeout(120_000);
  await signInFaculty(page, "Dr. Access");
  const quiz = await approvedAssessment(page.request);
  await publishedWith(page.request, quiz.id, 2);
  const open = await evaluatedSubmission(page.request, quiz.id, unique("R"));
  await check(page, "/faculty/workflow", /./);
  await check(page, `/faculty/workflow/${quiz.id}`, quiz.title);
  await check(page, reviewUrl(quiz.id, open), /./);
  await check(page, "/faculty/analytics", /./);
  await check(page, "/faculty/evaluate", "Answer Evaluation");
  await check(page, "/faculty/course-plans", /./);
  await newPlan(page);
  await addCourseOutcome(page, "CO1", "Explain connection set-up");
  await page.getByLabel(`CO of Q1a in ${quiz.title}`).selectOption({ label: "CO1: Explain connection set-up" });
  await enterRule(page, ["50", "40", "60", "80"]);
  await addProgrammeOutcome(page, "PO", "PO1", "Apply engineering knowledge");
  const plan = new URL(page.url()).pathname;
  await check(page, plan, /CN301/);
  await check(page, `${plan}/report`, /./);
});

test("pages of a student", async ({ page }) => {
  const roll = unique("A");
  await signInFaculty(page, "Dr. Access");
  const quiz = await approvedAssessment(page.request);
  const headers = await csrf(page.request);
  expect((await page.request.post(`${API_URL}/assessments/${quiz.id}/students`, { headers, data: { students: [{ roll_no: roll }] } })).ok()).toBeTruthy();
  expect((await page.request.patch(`${API_URL}/assessments/${quiz.id}/student-access`, { headers, data: { questions_visible: true, student_uploads_open: true } })).ok()).toBeTruthy();
  const sid = await evaluatedSubmission(page.request, quiz.id, roll);
  await reviewAll(page.request, sid);
  await publish(page.request, sid);
  await signInStudent(page, roll, "Asha");
  await check(page, "/student", /./);
  await check(page, `/student/assessments/${quiz.id}`, /./);
  await check(page, "/student/workflow", /./);
});
