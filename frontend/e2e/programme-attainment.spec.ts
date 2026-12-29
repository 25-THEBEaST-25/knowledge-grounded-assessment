import { readFile } from "node:fs/promises";
import { expect, type Page } from "@playwright/test";
import { addCourseOutcome, addProgrammeOutcome, attained, enterRule, nav, newPlan, publishedWith } from "./course-plan-support";
import { alerts, approvedAssessment, evaluatedSubmission, signInFaculty, signInStudent, test, unique } from "./support";

const said = (page: Page, text: string) => page.getByRole("status").filter({ hasText: text });

/** CO1 (Q1a) and CO2 (Q1b) support PO1 with strengths 3 and 1. Three students get 4, 2 and 1 of 4 for Q1a and everything for
 * Q1b, so with a target of 50% and cut-offs 40/60/80%, CO1 has 2 of 3 students: level 2, and CO2 has 3 of 3: level 3. */
async function planWithResults(page: Page) {
  const quiz = await approvedAssessment(page.request);
  for (const marks of [4, 2, 1]) await publishedWith(page.request, quiz.id, marks);
  await newPlan(page);
  await addCourseOutcome(page, "CO1", "Explain connection set-up");
  await addCourseOutcome(page, "CO2", "Compare flow control schemes");
  await page.getByLabel(`CO of Q1a in ${quiz.title}`).selectOption({ label: "CO1: Explain connection set-up" });
  await page.getByLabel(`CO of Q1b in ${quiz.title}`).selectOption({ label: "CO2: Compare flow control schemes" });
  await enterRule(page, ["50", "40", "60", "80"]);
  await addProgrammeOutcome(page, "PO", "PO1", "Apply engineering knowledge");
  const matrix = page.getByRole("table", { name: "CO to PO and PSO matrix" });
  await matrix.getByLabel("CO1 to PO1").selectOption("3");
  await matrix.getByLabel("CO2 to PO1").selectOption("1");
  await expect(attained(page, "CO1")).toContainText("Level 2");
  await expect(attained(page, "CO2")).toContainText("Level 3");
  return quiz;
}

test("PO attainment appears with the chosen method, and its sum can be done again by hand", async ({ page }) => {
  await signInFaculty(page, "Dr. Programme");
  await planWithResults(page);
  await expect(page.getByText("Choose the method first.")).toBeVisible();
  for (const name of [/Weighted mean/, /Scaled strength/]) await expect(page.getByRole("radio", { name })).not.toBeChecked();
  await expect(page.getByTestId("po-PO1")).toHaveCount(0);

  // With the keyboard: 2 x 3 + 3 x 1 = 9, divided by 3 + 1.
  await page.getByRole("radio", { name: /Weighted mean/ }).focus();
  await page.keyboard.press("Space");
  const po1 = page.getByTestId("po-PO1");
  await expect(po1).toContainText("2.25 of 3");
  await po1.getByText("How PO1 was calculated").click();
  const rows = po1.getByRole("table", { name: "The COs of PO1" }).getByRole("row");
  await expect(rows).toHaveText(["COLevelStrengthLevel × strength", "CO1236", "CO2313"]);
  await expect(po1).toContainText("Sum 9 divided by 4 (the sum of the strengths) = 2.25");

  await page.getByRole("radio", { name: /Scaled strength/ }).check(); // 9 / (3 x 2)
  await expect(po1).toContainText("1.5 of 3");

  // A CO that has no question has no level: named, and in neither side of the sum.
  await addCourseOutcome(page, "CO3", "Design a subnet");
  await page.getByRole("table", { name: "CO to PO and PSO matrix" }).getByLabel("CO3 to PO1").selectOption("2");
  await expect(po1).toContainText("1 CO left out, without a level: CO3.");
  await expect(po1).toContainText("1.5 of 3");
  await page.reload();
  await expect(page.getByRole("radio", { name: /Scaled strength/ })).toBeChecked();
  await expect(po1).toContainText("1.5 of 3");

  await page.getByRole("button", { name: "Clear the method" }).click();
  await expect(page.getByText("Choose the method first.")).toBeVisible();
  await expect(po1).toHaveCount(0);
});

test("how the class did, student by student, and as a file", async ({ page }) => {
  await signInFaculty(page, "Dr. Class");
  const quiz = await planWithResults(page);
  await evaluatedSubmission(page.request, quiz.id, unique("R")); // waits for a person
  await page.reload();
  const bands = page.getByRole("table", { name: "Results in each band" });
  await expect(bands.getByRole("row", { name: /90 to 100% 1/ })).toBeVisible();
  await expect(page.getByText("3 published results. 1 answer sheet without a published result is not counted.")).toBeVisible();
  const mean = page.getByRole("table", { name: "Mean of each question" });
  await expect(mean.getByRole("row", { name: /Q1a/ })).toContainText("58.3%"); // (100 + 50 + 25) / 3
  await page.getByLabel("Show the results of").selectOption(quiz.title);
  await expect(mean.getByRole("row", { name: /Q1a/ })).toContainText("58.3%");

  const table = page.getByRole("table", { name: "Students of this plan" });
  await expect(table.getByRole("row")).toHaveCount(4);
  await page.getByLabel("Sort by").selectOption("Lowest percentage first");
  await expect(table.getByRole("row").nth(1)).toContainText("Not reached");
  await page.getByLabel("Sort by").selectOption("Highest percentage first");
  await expect(table.getByRole("row").nth(1)).toContainText("100%");

  for (const [button, name, inside] of [
    ["Download CO attainment", "co-attainment-CN301.csv", '"Whole plan","CO1","Explain connection set-up","Calculated",2,2,3,66.6667'],
    ["Download PO and PSO attainment", "po-attainment-CN301.csv", '"PO","PO1","Apply engineering knowledge","Method not chosen"'],
    ["Download Student performance", "student-performance-CN301.csv", '"Not reached"'],
  ]) {
    const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: button, exact: true }).click()]);
    expect(file.suggestedFilename()).toBe(name);
    const text = await readFile(await file.path(), "utf8");
    expect(text.startsWith("\ufeff")).toBe(true);
    expect(text).toContain(inside);
    expect(text).toContain("Answer sheets without a published result, not counted: 1");
  }
  await expect(said(page, 'The report "Student performance" was downloaded.')).toBeVisible();

  await page.route("**/export/*", (route) => route.abort());
  await page.getByRole("button", { name: "Download CO attainment" }).click();
  await expect(alerts(page).filter({ hasText: "Cannot reach the backend" })).toBeVisible();
});

test("a plan with a term covers the assessments of that term and names the others", async ({ page }) => {
  await signInFaculty(page, "Dr. Term");
  const quiz = await planWithResults(page);
  const term = page.getByRole("form", { name: "Term of this plan" });
  await term.getByLabel("Academic year").fill("Year A");
  await term.getByLabel("Semester").fill("Semester B");
  await term.getByRole("button", { name: "Save term" }).click();
  const others = page.getByRole("list", { name: "Assessments of another term" });
  await expect(others).toContainText(`${quiz.title}: No term`);
  await expect(attained(page, "CO1")).toContainText("No question is mapped");
  await page.getByRole("button", { name: `Give ${quiz.title} the term of this plan` }).click();
  await expect(others).toHaveCount(0);
  await expect(attained(page, "CO1")).toContainText("Level 2");

  // On the assessment's own page too.
  await page.goto(`/faculty/workflow/${quiz.id}`);
  const own = page.getByRole("form", { name: "Term of this assessment" });
  await expect(own.getByLabel("Academic year")).toHaveValue("Year A");
  await own.getByLabel("Semester").fill("");
  await own.getByRole("button", { name: "Save term" }).click();
  await expect(said(page, "Saved: Year A.")).toBeVisible();

  // The subject is taught again: a second, empty plan.
  await page.goto("/faculty/course-plans");
  const again = page.getByRole("form", { name: "A plan for another term" });
  await again.getByLabel("Academic year").fill("year a");
  await again.getByRole("button", { name: "Create plan" }).click();
  await expect(page.getByText("No course outcomes yet")).toBeVisible();
  await expect(page.getByLabel(`CO of Q1a in ${quiz.title}`)).toBeVisible();
});

test("the analytics page shows a programme and the courses side by side, for their owner only", async ({ page, browser }) => {
  await signInFaculty(page, "Dr. Overview");
  await page.goto("/faculty/workflow");
  await nav(page).getByRole("link", { name: "Analytics" }).click();
  await expect(page.getByText("You have no programme yet.")).toBeVisible();
  await expect(page.getByText("No course plans yet")).toBeVisible();
  const add = page.getByRole("form", { name: "Add a programme" });
  await add.getByLabel("Name of the programme").fill("B.E. Example");
  await add.getByLabel("Department").fill("Example Department");
  await add.getByLabel("Institution").fill("Example College");
  await add.getByRole("button", { name: "Add" }).click();
  await expect(page.getByText("No course plan is in this programme yet.")).toBeVisible();

  await planWithResults(page);
  await page.getByRole("radio", { name: /Weighted mean/ }).check();
  await expect(page.getByTestId("po-PO1")).toContainText("2.25 of 3");
  await page.getByLabel("Programme of this plan").selectOption({ label: "B.E. Example, Example Department, Example College" });
  await expect(said(page, "This plan is part of B.E. Example.")).toBeVisible();

  await nav(page).getByRole("link", { name: "Analytics" }).click();
  const po1 = page.getByTestId("programme-PO1");
  await expect(po1).toContainText("2.25 of 3");
  await expect(po1).toContainText("1 course with a figure");
  const course = page.getByTestId("compared-course");
  await expect(course).toContainText("CN301 Computer Networks");
  await expect(course.getByRole("list")).toHaveText("CO1: level 2 (2 of 3 students)CO2: level 3 (3 of 3 students)");
  await expect(course).toContainText("3 published results in 1 assessment");

  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download the attainment of B.E. Example" }).click()]);
  expect(file.suggestedFilename()).toMatch(/^programme-attainment-.*\.csv$/);
  expect(await readFile(await file.path(), "utf8")).toContain('"PO","PO1","Calculated",2.25,1,0');

  // Refused while a plan belongs to it, and the page says why.
  await page.getByRole("button", { name: "Delete B.E. Example" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Delete the programme" }).click();
  await expect(alerts(page).filter({ hasText: "1 course plan belongs to this programme." })).toBeVisible();

  // A figure that cannot be loaded is an error with a way to try again, not an empty page.
  await page.route("**/faculty/course-comparison*", (route) => route.abort());
  await page.reload();
  await expect(alerts(page).filter({ hasText: "Cannot reach the backend" })).toBeVisible();
  await page.unroute("**/faculty/course-comparison*");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(course).toBeVisible();

  const other = await (await browser.newContext()).newPage();
  await signInFaculty(other, "Dr. Other");
  await other.goto("/faculty/analytics");
  await expect(other.getByText("You have no programme yet.")).toBeVisible();
  await expect(other.getByText("No course plans yet")).toBeVisible();

  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, unique("R"));
  await student.goto("/faculty/analytics");
  await expect(alerts(student).filter({ hasText: "Your account cannot do this." }).first()).toBeVisible();
});

test("on a phone neither page scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signInFaculty(page, "Dr. Small");
  await planWithResults(page);
  await page.getByRole("radio", { name: /Weighted mean/ }).check();
  await page.getByText("How PO1 was calculated").click();
  await expect(page.getByRole("table", { name: "Students of this plan" })).toBeVisible();
  for (const path of ["", "/faculty/analytics"]) {
    if (path) {
      await page.goto(path);
      await expect(page.getByTestId("compared-course")).toBeVisible();
    }
    expect(await page.locator("main").evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  }
});
