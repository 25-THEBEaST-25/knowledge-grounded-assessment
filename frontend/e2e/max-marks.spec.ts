import { expect } from "@playwright/test";
import {
  approvedAssessment, auditActions, evaluatedSubmission, publish, reviewAll, reviewUrl, signInFaculty, signInStudent,
  unique, test,
} from "./support";

test("lowering the maximum of a marked question needs a reason and a new review before publishing", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Max");
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(request, id, roll);
  await reviewAll(request, sid);

  // The owner lowers Q1a from 4 to 3: the page asks for a reason before it can be saved.
  await page.goto(`/faculty/workflow/${id}`);
  const question = page.locator("details").filter({ hasText: "Q1a" });
  await question.locator("summary").click();
  await expect(question.getByLabel("Reason for changing the maximum marks")).toHaveCount(0);
  await question.getByLabel("Maximum marks", { exact: true }).fill("3");
  const save = question.getByRole("button", { name: "Save (requires re-approval)" });
  await expect(save).toBeDisabled();
  await question.getByLabel("Reason for changing the maximum marks").fill("The printed paper says 3 marks");
  await save.click();
  await expect(question.getByLabel("Reason for changing the maximum marks")).toHaveCount(0);
  await page.getByRole("button", { name: /Approve/ }).click();
  await expect(page.getByText(/Approved 2 item/)).toBeVisible();

  // The earlier 4 out of 4 no longer counts, and the result cannot be published.
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByTestId("review-outdated")).toContainText("It was given 4 out of 4, and the question is now out of 3");
  await expect(page.getByTestId("ai-marks-limited")).toContainText("limited to 3");
  await expect(page.getByRole("button", { name: "Publish final marks" })).toBeDisabled();

  await page.getByLabel("Review comment").fill("Sequence numbers missing");
  await page.getByLabel("Final marks").fill("2");
  await page.getByRole("button", { name: "Modify" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 2/3")).toBeVisible();
  await expect(page.getByTestId("review-outdated")).toHaveCount(0);
  await publish(request, sid);

  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  await student.goto("/student/workflow");
  await expect(student.getByText("Final: 4/5")).toBeVisible();
  expect(await auditActions(request, id)).toContain("subquestion.max_marks_changed");
});

test("a question that cannot be saved says which field is wrong and why", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Max");
  const { id } = await approvedAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  const question = page.locator("details").filter({ hasText: "Q1a" });
  await question.locator("summary").click();
  await question.getByLabel("Criterion 2 marks").fill("0");
  await question.getByLabel("Criterion 3 description").fill("x");
  await question.getByRole("button", { name: "Save (requires re-approval)" }).click();
  await expect(question).toContainText("criteria 2, max marks: Input should be greater than 0");
  await expect(question).toContainText("criteria 3, description: String should have at least 3 characters");
});
