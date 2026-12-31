import { readFile } from "node:fs/promises";
import { expect, type Page } from "@playwright/test";
import { addCourseOutcome, addProgrammeOutcome, attained, enterRule, newPlan, publishedWith } from "./course-plan-support";
import { alerts, approvedAssessment, signInFaculty, test } from "./support";

const said = (page: Page, text: string) => page.getByRole("status").filter({ hasText: text });

/** CO1 is Q1a (of 4) in two quizzes and supports PO1 with strength 2. Target mark 50%, cut-offs 40/60/80%. First quiz: 4, 2 and 1,
 * so 2 of 3 students, level 2. Second: 4 and 1, so 1 of 2 = 50%, level 1. */
async function planWithTwoQuizzes(page: Page) {
  const [first, second] = [await approvedAssessment(page.request), await approvedAssessment(page.request)];
  for (const marks of [4, 2, 1]) await publishedWith(page.request, first.id, marks);
  for (const marks of [4, 1]) await publishedWith(page.request, second.id, marks);
  await newPlan(page);
  await addCourseOutcome(page, "CO1", "Explain connection set-up");
  for (const quiz of [first, second]) await page.getByLabel(`CO of Q1a in ${quiz.title}`).selectOption({ label: "CO1: Explain connection set-up" });
  await enterRule(page, ["50", "40", "60", "80"]);
  await addProgrammeOutcome(page, "PO", "PO1", "Apply engineering knowledge");
  await page.getByRole("table", { name: "CO to PO and PSO matrix" }).getByLabel("CO1 to PO1").selectOption("2");
  await page.getByRole("radio", { name: /Weighted mean/ }).check();
  await expect(attained(page, "CO1")).toContainText("3 of 5 students"); // all marks together: 60%, level 2
  return { first, second };
}

async function saveWeights(page: Page, ...of: [string, string][]) {
  const form = page.getByRole("form", { name: "Assessment weights" });
  for (const [title, weight] of of) await form.getByLabel(`Weight of ${title}`).fill(weight);
  await form.getByRole("button", { name: "Save weights" }).click();
  await expect(said(page, "The weights were saved.")).toBeVisible();
}

async function saveTargets(page: Page, co: string, po: string) {
  const form = page.getByRole("form", { name: "Target levels" });
  await form.getByLabel("Target level for COs").fill(co);
  await form.getByLabel("Target level for POs and PSOs").fill(po);
  await form.getByRole("button", { name: "Save target levels" }).click();
  await expect(said(page, "The target levels were saved.")).toBeVisible();
}

test("weights change how a level is made, a target says what is weak, and the report shows both", async ({ page }) => {
  await signInFaculty(page, "Dr. Weights");
  const { first, second } = await planWithTwoQuizzes(page);

  // Nothing is entered or hinted at, and nothing is judged.
  for (const field of await page.getByRole("form", { name: /Assessment weights|Target levels/ }).getByRole("spinbutton").all()) {
    await expect(field).toHaveValue("");
    await expect(field).not.toHaveAttribute("placeholder", /./);
  }
  await expect(page.getByText("No target level is entered, so no outcome is judged.")).toBeVisible();

  // One of two: no level by a guess.
  await saveWeights(page, [first.title, "30"]);
  await expect(attained(page, "CO1")).toContainText("Weights incomplete");
  await expect(page.getByText("Some assessments have no weight.")).toBeVisible();
  await expect(page.getByTestId("po-PO1")).toContainText("Assessment weights incomplete");

  // (2 x 30 + 1 x 70) / 100 = 1.3, and a target of exactly 1.3 is reached.
  await saveWeights(page, [second.title, "70"]);
  await expect(attained(page, "CO1")).toContainText("Level 1.3");
  await expect(attained(page, "CO1")).not.toContainText("%");
  await page.getByText("How CO1 was calculated from the assessments").click();
  await expect(page.getByText("Sum 130 divided by 100 (the sum of the weights) = 1.3")).toBeVisible();
  await expect(page.getByTestId("po-PO1")).toContainText("1.3 of 3");
  await saveTargets(page, "1.3", "2");
  await expect(attained(page, "CO1")).toContainText("Target 1.3 reached");
  await expect(page.getByTestId("po-PO1")).toContainText("0.7 below the target of 2");
  const weak = page.getByRole("list", { name: "Outcomes below their target" });
  await expect(weak).toContainText("PO1 is at 1.3, 0.7 below its target of 2.");
  await expect(page.getByTestId("weak-CO1")).toHaveCount(0);

  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download PO and PSO attainment" }).click()]);
  expect(await readFile(await file.path(), "utf8")).toContain('"PO1",1.3,2.0,0.7,"No"');

  // A value the server refuses stays in the form, with the reason.
  await page.getByRole("form", { name: "Target levels" }).getByLabel("Target level for COs").fill("0");
  await page.getByRole("button", { name: "Save target levels" }).click();
  await expect(alerts(page).filter({ hasText: "A target level must be above 0 and at most 3" })).toBeVisible();

  await page.getByRole("link", { name: "Open the printable report" }).click();
  const report = page.getByRole("article", { name: "Attainment report" });
  for (const text of ["CN301 Computer Networks", `${first.title}: 30; ${second.title}: 70`, "COs: 1.3 of 3. POs and PSOs: 2 of 3.", " UTC", "PO1 is at 1.3"]) {
    await expect(report).toContainText(text);
  }
  await expect(report.getByRole("table", { name: "CO attainment", exact: true })).toContainText("130 ÷ 100");
  await expect(report.getByRole("table", { name: "PO and PSO attainment" })).toContainText("CO1: 1.3 × 2 = 2.6");

  // Without names until they are asked for.
  await expect(report.getByRole("table", { name: "Students" })).toHaveCount(0);
  await page.getByLabel("Include the student list").check();
  await expect(report.getByRole("table", { name: "Students" }).getByRole("row")).toHaveCount(6);
  await page.getByLabel("Include the student list").uncheck();
  await expect(report.getByRole("table", { name: "Students" })).toHaveCount(0);

  // On paper: the title and the figures, no navigation, nothing cut off at the side.
  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Print or save as PDF" })).toBeHidden();
  await expect(page.getByRole("heading", { level: 1, name: "Attainment report" })).toBeVisible();
  await page.setViewportSize({ width: 688, height: 1000 }); // the width of A4 without its margins
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(688);
  const pdf = await page.pdf({ preferCSSPageSize: true });
  expect(pdf.subarray(0, 5).toString()).toBe("%PDF-");
});

test("a subject taught twice shows both terms as bars and in a table, and says when they are not comparable", async ({ page }) => {
  await signInFaculty(page, "Dr. Trend");
  const { first, second } = await planWithTwoQuizzes(page);
  await expect(page.getByText("There is one term so far.")).toBeVisible();
  const term = page.getByRole("form", { name: "Term of this plan" });
  await term.getByLabel("Academic year").fill("Year 1");
  await term.getByRole("button", { name: "Save term" }).click();
  await page.getByRole("button", { name: `Give ${first.title} the term of this plan` }).click();
  await expect(attained(page, "CO1")).toContainText("2 of 3 students");

  // The other quiz is of another year, with another rule: 1 of 2 students and cut-offs 20/30/50 give level 3.
  await page.goto("/faculty/course-plans");
  const again = page.getByRole("form", { name: "A plan for another term" });
  await again.getByLabel("Academic year").fill("Year 2");
  await again.getByRole("button", { name: "Create plan" }).click();
  await page.getByRole("button", { name: `Give ${second.title} the term of this plan` }).click();
  await addCourseOutcome(page, "CO1", "Set up a connection");
  await page.getByLabel(`CO of Q1a in ${second.title}`).selectOption({ label: "CO1: Set up a connection" });
  await enterRule(page, ["50", "20", "30", "50"]);

  await expect(page.getByTestId("trend-CO1").getByRole("listitem")).toHaveText(["Year 12", "Year 23"]); // the term, then its level
  const table = page.getByRole("table", { name: "Attainment in each term, from 0 to 3" });
  await expect(table.getByRole("row", { name: /Year 1/ })).toContainText("levels from 40, 60 and 80%");
  await expect(table.getByRole("row", { name: /Year 2/ })).toContainText("This plan");
  await expect(page.getByTestId("trend-PO1")).toContainText("Not in the plan");
  const note = page.getByRole("note").filter({ hasText: "not directly comparable" }); // the PO card has a note too
  await expect(note).toContainText("These figures are not directly comparable. The terms use different attainment rules.");
  await expect(note).toContainText("Your plans describe CO1 in different words.");
});

test("on a phone neither the plan nor its report scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signInFaculty(page, "Dr. Narrow");
  const { first, second } = await planWithTwoQuizzes(page);
  await saveWeights(page, [first.title, "1"], [second.title, "2"]);
  await saveTargets(page, "3", "3");
  await expect(page.getByTestId("weak-CO1")).toBeVisible();
  await page.getByText("How CO1 was calculated from the assessments").click();
  for (const report of [false, true]) {
    if (report) {
      await page.getByRole("link", { name: "Open the printable report" }).click();
      await page.getByLabel("Include the student list").check();
      await expect(page.getByRole("table", { name: "Students" })).toBeVisible();
    }
    expect(await page.locator("main").evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  }
});

test("another faculty member cannot open the report", async ({ page, browser }) => {
  await signInFaculty(page, "Dr. Mine");
  await approvedAssessment(page.request);
  await newPlan(page);
  const other = await (await browser.newContext()).newPage();
  await signInFaculty(other, "Dr. Other");
  await other.goto(`${new URL(page.url()).pathname}/report`);
  await expect(alerts(other).filter({ hasText: "Course plan not found" })).toBeVisible();
  await expect(other.getByRole("article")).toHaveCount(0);
});
