import { expect, request as newRequest, type APIRequestContext, type Page } from "@playwright/test";
import {
  ADMIN_EMAIL, ADMIN_PASSWORD, alerts, API_URL, approvedAssessment, createAssessment, csrf, evaluatedSubmission, getSubmission, publish, reviewAll, signInFaculty, test, unique,
} from "./support";

const nav = (page: Page) => page.getByRole("navigation", { name: "Main" });
const RULE_FIELDS = ["Target mark", "Level 1 cut-off", "Level 2 cut-off", "Level 3 cut-off"];

async function newPlan(page: Page) {
  await page.goto("/faculty/course-plans");
  await page.getByRole("button", { name: "Create a course plan for CN301" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "CN301 Computer Networks" })).toBeVisible();
}

async function addCourseOutcome(page: Page, code: string, description: string) {
  const form = page.getByRole("form", { name: "Add a course outcome" });
  await form.getByLabel("Code").fill(code);
  await form.getByLabel("Description").fill(description);
  await form.getByRole("button", { name: "Add" }).click();
  await expect(page.getByTestId("course-outcomes").getByRole("listitem").filter({ hasText: description })).toBeVisible();
}

async function addProgrammeOutcome(page: Page, kind: "PO" | "PSO", code: string, description: string) {
  const form = page.getByRole("form", { name: "Add a PO or PSO" });
  await form.getByLabel("Kind").selectOption(kind);
  await form.getByLabel("Code").fill(code);
  await form.getByLabel("Description").fill(description);
  await form.getByRole("button", { name: "Add" }).click();
  await expect(page.getByTestId("programme-outcomes").getByRole("listitem").filter({ hasText: description })).toBeVisible();
}

async function enterRule(page: Page, values: [string, string, string, string]) {
  for (const [i, value] of values.entries()) await page.getByLabel(RULE_FIELDS[i]).fill(value);
  await page.getByRole("button", { name: "Save rule" }).click();
}

/** The admin removes this account from the assessment it owns. */
async function endOwnership(assessmentId: string, userId: string) {
  const admin = await newRequest.newContext();
  const login = await admin.post(`${API_URL}/auth/login`, { data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } });
  const res = await admin.delete(`${API_URL}/assessments/${assessmentId}/members/${userId}`, {
    headers: { "X-CSRF-Token": (await login.json()).csrf_token },
  });
  expect(res.ok(), await res.text()).toBeTruthy();
  await admin.dispose();
}

/** The row of a CO in the attainment table of the whole plan, or of one assessment. */
const attained = (page: Page, code: string, of = "The whole plan") =>
  page.getByRole("table", { name: `CO attainment: ${of}` }).getByRole("row").filter({ has: page.getByRole("rowheader", { name: code }) });

/** A published result whose first question got `marks` of 4, decided by a person. */
async function publishedWith(request: APIRequestContext, assessmentId: string, marks: number) {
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

test("without an assessment there is nothing to plan; with one, its subject can get a course plan", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Plan");
  await page.goto("/faculty/workflow");
  await nav(page).getByRole("link", { name: "Course plans" }).click();
  await expect(page.getByText("Create an assessment first")).toBeVisible();

  await createAssessment(request, unique("Quiz"));
  await page.reload();
  await expect(page.getByText("No course plans yet")).toBeVisible();
  await page.getByRole("button", { name: "Create a course plan for CN301" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "CN301 Computer Networks" })).toBeVisible();

  await nav(page).getByRole("link", { name: "Course plans" }).click();
  await expect(page.getByRole("link", { name: "CN301 Computer Networks" })).toBeVisible();
  await expect(page.getByText("Rule not set")).toBeVisible();
  await expect(page.getByRole("button", { name: /Create a course plan/ })).toHaveCount(0);
});

test("from outcomes, mapped questions and a rule to the level a course outcome reached", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Attain");
  const quiz = await approvedAssessment(request);
  await newPlan(page);
  await expect(page.getByText("No course outcomes yet")).toBeVisible();

  await addCourseOutcome(page, "CO1", "Explain connection set-up");
  await addCourseOutcome(page, "CO2", "Compare flow control schemes");
  await page.getByLabel(`CO of Q1a in ${quiz.title}`).selectOption({ label: "CO1: Explain connection set-up" });

  // No rule yet: no level, and nothing that looks like one or suggests a value.
  await expect(attained(page, "CO1")).toContainText("Rule not set");
  for (const field of RULE_FIELDS) {
    await expect(page.getByLabel(field)).toHaveValue("");
    await expect(page.getByLabel(field)).not.toHaveAttribute("placeholder", /./);
  }
  await enterRule(page, ["50", "40", "60", "80"]);
  await expect(attained(page, "CO1")).toContainText("No data yet");
  await expect(attained(page, "CO2")).toContainText("No question is mapped");

  // Three students, of whom two have at least half of the marks; a fourth sheet is not published.
  for (const marks of [4, 2, 1]) await publishedWith(request, quiz.id, marks);
  await evaluatedSubmission(request, quiz.id, unique("R"));
  await page.reload();
  for (const of of ["The whole plan", quiz.title]) {
    await expect(attained(page, "CO1", of)).toContainText("Level 2");
    await expect(attained(page, "CO1", of)).toContainText("2 of 3 students");
    await expect(attained(page, "CO1", of)).toContainText("66.6667%");
  }
  const section = page.getByTestId("assessment-attainment").filter({ hasText: quiz.title });
  await expect(section).toContainText("3 of 4 students with an answer sheet have a published result");
  await expect(section.getByRole("list", { name: "Questions not mapped to a CO" })).toContainText("Q1b");
});

test("students whose marks nobody decided are left out, and the page says how many", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Attain");
  const quiz = await approvedAssessment(request);
  await newPlan(page);
  await addCourseOutcome(page, "CO1", "Explain connection set-up");
  await addCourseOutcome(page, "CO2", "Compare flow control schemes");
  await page.getByLabel(`CO of Q1a in ${quiz.title}`).selectOption({ label: "CO1: Explain connection set-up" });
  await page.getByLabel(`CO of Q1b in ${quiz.title}`).selectOption({ label: "CO2: Compare flow control schemes" });
  await enterRule(page, ["50", "40", "60", "80"]);
  await publishedWith(request, quiz.id, 4);
  await page.reload();
  await expect(attained(page, "CO1")).toContainText("1 of 1 student");
  await expect(page.getByText("left out")).toHaveCount(0);

  // Only an old version could publish such a result, so the server's answer is changed on its way to the page.
  await page.route("**/course-plans/*/attainment", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.outcomes[0].undecided = 2;
    body.outcomes[1] = { ...body.outcomes[1], status: "no_data", students: null, reached: null, share_percent: null, level: null, undecided: 1 };
    await route.fulfill({ response, json: body });
  });
  await page.reload();
  await expect(attained(page, "CO1")).toContainText("1 of 1 student");
  await expect(attained(page, "CO1")).toContainText("2 students left out: nobody decided the marks of one of their answers.");
  await expect(attained(page, "CO2")).toContainText("No data yet");
  await expect(attained(page, "CO2")).toContainText("1 student left out: nobody decided the marks of one of their answers.");
});

test("the CO to PO and PSO matrix is kept as entered, and no PO attainment is claimed", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Matrix");
  await createAssessment(request);
  await newPlan(page);
  await expect(page.getByText("The matrix needs at least one CO and one PO or PSO")).toBeVisible();
  await addCourseOutcome(page, "CO1", "Explain connection set-up");
  await addProgrammeOutcome(page, "PO", "PO1", "Apply engineering knowledge");
  await addProgrammeOutcome(page, "PSO", "PSO1", "Design networks");

  const matrix = page.getByRole("table", { name: "CO to PO and PSO matrix" });
  await matrix.getByLabel("CO1 to PO1").selectOption("3");
  await matrix.getByLabel("CO1 to PSO1").selectOption("1");
  await expect(page.getByRole("status").filter({ hasText: "CO1 to PSO1: strength 1" })).toBeVisible();
  await page.reload();
  await expect(matrix.getByLabel("CO1 to PO1")).toHaveValue("3");
  await expect(matrix.getByLabel("CO1 to PSO1")).toHaveValue("1");
  await matrix.getByLabel("CO1 to PO1").selectOption({ label: "–" });
  await expect(page.getByRole("status").filter({ hasText: "CO1 to PO1: not mapped" })).toBeVisible();
  await page.reload();
  await expect(matrix.getByLabel("CO1 to PO1")).toHaveValue("");

  await expect(page.getByText("PO and PSO attainment is not calculated.")).toBeVisible();
  await expect(page.getByText("is your college's decision")).toBeVisible();
});

test("an outcome can be corrected, a code is used once, and deleting a CO says how many questions it unmaps", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Outcome");
  const quiz = await approvedAssessment(request);
  await newPlan(page);
  await addCourseOutcome(page, "CO1", "Explain conection set-up");
  await page.getByRole("button", { name: "Change CO1" }).click();
  const change = page.getByRole("form", { name: "Change CO1" });
  await change.getByLabel("Description").fill("Explain connection set-up");
  await change.getByRole("button", { name: "Save" }).click();
  await expect(change).toHaveCount(0);

  // Refused, and what was typed stays to be corrected.
  const add = page.getByRole("form", { name: "Add a course outcome" });
  await add.getByLabel("Code").fill("co1");
  await add.getByLabel("Description").fill("Another outcome");
  await add.getByRole("button", { name: "Add" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "This plan already has CO1" })).toBeVisible();
  await expect(add.getByLabel("Description")).toHaveValue("Another outcome");

  for (const q of ["Q1a", "Q1b"]) {
    await page.getByLabel(`CO of ${q} in ${quiz.title}`).selectOption({ label: "CO1: Explain connection set-up" });
  }
  await expect(page.getByTestId("course-outcomes")).toContainText("2 questions");
  const dialog = page.getByRole("dialog", { name: "Delete CO1?" });
  await page.getByRole("button", { name: "Delete CO1" }).click();
  await expect(dialog).toContainText("2 questions are mapped to it and will be unmapped");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByTestId("course-outcomes")).toContainText("CO1");

  await page.getByRole("button", { name: "Delete CO1" }).click();
  await dialog.getByRole("button", { name: "Delete CO1" }).click();
  await expect(page.getByText("No course outcomes yet")).toBeVisible();
  await expect(page.getByLabel(`CO of Q1a in ${quiz.title}`)).toHaveValue("");
});

test("level 0 is a level: it does not look like missing data or a missing rule", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Zero");
  const quiz = await approvedAssessment(request);
  await publishedWith(request, quiz.id, 1);
  await newPlan(page);
  await addCourseOutcome(page, "CO1", "Explain connection set-up");
  await page.getByLabel(`CO of Q1a in ${quiz.title}`).selectOption({ label: "CO1: Explain connection set-up" });
  await expect(attained(page, "CO1")).toContainText("Rule not set");
  await expect(attained(page, "CO1")).not.toContainText("Level");

  // Refused as a whole when the cut-offs do not rise.
  await enterRule(page, ["50", "60", "40", "80"]);
  await expect(page.getByRole("alert").filter({ hasText: "The cut-offs must rise from level 1 to level 3" })).toBeVisible();
  await expect(attained(page, "CO1")).toContainText("Rule not set");

  await enterRule(page, ["50", "40", "60", "80"]);
  await expect(attained(page, "CO1")).toContainText("Level 0");
  await expect(attained(page, "CO1")).toContainText("Below the level 1 cut-off");
  await expect(attained(page, "CO1")).toContainText("0 of 1 student");
  await expect(attained(page, "CO1")).not.toContainText("No data");

  await page.getByRole("button", { name: "Clear the rule" }).click();
  await page.getByRole("button", { name: "Clear all four values" }).click();
  await expect(attained(page, "CO1")).toContainText("Rule not set");
  for (const field of RULE_FIELDS) await expect(page.getByLabel(field)).toHaveValue("");
});

test("choices made quickly one after the other are all kept", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Quick");
  const quiz = await approvedAssessment(request);
  await newPlan(page);
  await addCourseOutcome(page, "CO1", "Explain connection set-up");
  await addCourseOutcome(page, "CO2", "Compare flow control schemes");
  await page.route("**/course-plans/*/questions/*", async (route) => { // a slow connection
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.continue();
  });
  const [first, second] = ["Q1a", "Q1b"].map((q) => page.getByLabel(`CO of ${q} in ${quiz.title}`));
  await first.selectOption({ label: "CO1: Explain connection set-up" });
  await second.selectOption({ label: "CO1: Explain connection set-up" });
  await first.selectOption({ label: "CO2: Compare flow control schemes" });
  await expect(page.getByRole("status").filter({ hasText: "Q1a is mapped to CO2" })).toBeVisible();
  await expect(attained(page, "CO1").getByRole("cell").last()).toHaveText("1");
  await expect(attained(page, "CO2").getByRole("cell").last()).toHaveText("1");
  await page.reload();
  await expect(first.locator("option:checked")).toHaveText("CO2: Compare flow control schemes");
  await expect(second.locator("option:checked")).toHaveText("CO1: Explain connection set-up");
});

test("another faculty member cannot open a course plan", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Mine");
  await createAssessment(request);
  await newPlan(page);
  await addCourseOutcome(page, "CO1", "Explain connection set-up");

  const other = await (await browser.newContext()).newPage();
  await signInFaculty(other, "Dr. Other");
  await createAssessment(other.request); // teaches the same subject
  await other.goto(new URL(page.url()).pathname);
  await expect(alerts(other).filter({ hasText: "Course plan not found" })).toBeVisible();
  await expect(other.getByText("Explain connection set-up")).toHaveCount(0);
  await expect(other.getByText("CN301")).toHaveCount(0);
  await expect(other.getByRole("form")).toHaveCount(0);
  await other.goto("/faculty/course-plans");
  await expect(other.getByText("No course plans yet")).toBeVisible();
});

test("a plan without assessments or questions says so, and can be deleted", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Empty");
  const quiz = await createAssessment(request);
  await newPlan(page);
  await expect(page.getByText("No question paper has been read for this assessment yet.").first()).toBeVisible();

  // The admin ends the ownership: the plan stays, and covers nothing.
  const me = await (await request.get(`${API_URL}/auth/me`)).json();
  await endOwnership(quiz.id, me.user.id);
  await page.reload();
  await expect(page.getByText("No assessments in this plan now")).toBeVisible();

  await page.getByRole("button", { name: "Delete this course plan" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete the plan" }).click();
  await expect(page).toHaveURL(/\/faculty\/course-plans$/);
  await expect(page.getByText("Create an assessment first")).toBeVisible();
});

test("on a phone the page does not scroll sideways", async ({ page, request }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signInFaculty(page, "Dr. Phone");
  const quiz = await approvedAssessment(request);
  await publishedWith(request, quiz.id, 1);
  await newPlan(page);
  await addCourseOutcome(page, "CO1", "Explain connection set-up");
  for (const n of [1, 2, 3, 4, 5, 6]) await addProgrammeOutcome(page, "PO", `PO${n}`, `Programme outcome number ${n}`);
  await enterRule(page, ["50", "40", "60", "80"]);
  await expect(page.getByRole("table", { name: "CO to PO and PSO matrix" })).toBeVisible();
  // The matrix scrolls inside its card; neither the page nor its main part does.
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  expect(await page.locator("main").evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
});
