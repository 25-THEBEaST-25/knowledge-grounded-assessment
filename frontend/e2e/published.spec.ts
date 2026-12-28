import { expect } from "@playwright/test";
import {
  approvedAssessment, auditActions, evaluatedSubmission, publish, reviewAll, reviewUrl, signInFaculty, signInStudent,
  unique, test,
} from "./support";

test("a published result is locked; a correction needs an unpublish with a reason, and shows after republishing", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Lock");
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(request, id, roll);
  await reviewAll(request, sid);
  await publish(request, sid);

  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  await student.goto("/student/workflow");
  await expect(student.getByText("Final: 6/6")).toBeVisible();

  // Published: every change is disabled here, and the server refuses it anyway.
  await page.goto(reviewUrl(id, sid));
  const lock = page.getByTestId("published-lock");
  await expect(lock).toContainText("Published: these marks are locked.");
  await expect(page.getByRole("button", { name: "Modify" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Accept AI marks" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Save correction" })).toBeDisabled();

  // Unpublishing needs a reason; then the student sees no result at all.
  const unpublish = lock.getByRole("button", { name: "Unpublish to correct" });
  await expect(unpublish).toBeDisabled();
  await lock.getByLabel("Reason for unpublishing").fill("Q1a was marked against the wrong rubric line");
  await expect(unpublish).toBeDisabled(); // the student is told too
  await lock.getByLabel("Message to the student").fill("We are checking question 1 again.");
  await unpublish.click();
  await expect(page.getByText("Unpublished: the student no longer sees this result.")).toBeVisible();
  await expect(lock).toHaveCount(0);
  await student.reload();
  await expect(student.getByText(title)).toHaveCount(0);

  // The student reads the message, not the reason.
  await student.goto("/student");
  await expect(student.getByTestId("notices")).toContainText("Your faculty has taken your result back to correct it.");
  await expect(student.getByTestId("notices")).toContainText("Message: We are checking question 1 again.");
  await expect(student.getByText("wrong rubric line")).toHaveCount(0);
  await student.goto("/student/workflow");

  // The correction, still hidden from the student until it is published again.
  await page.getByLabel("Review comment").fill("Sequence numbers not mentioned");
  await page.getByLabel("Final marks").fill("3");
  await page.getByRole("button", { name: "Modify" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 3/4")).toBeVisible();
  await student.reload();
  await expect(student.getByText(title)).toHaveCount(0);

  await page.getByRole("button", { name: "Publish final marks" }).click();
  await expect(page.getByTestId("published-lock")).toBeVisible();
  await student.reload();
  await expect(student.getByText("Final: 5/6")).toBeVisible();
  await expect(student.getByText("Faculty comment: Sequence numbers not mentioned")).toBeVisible();

  const actions = await auditActions(request, id);
  expect(actions.filter((a) => a === "result.published")).toHaveLength(1);
  expect(actions.filter((a) => a === "result.unpublished")).toHaveLength(1);
  expect(actions.filter((a) => a === "result.republished")).toHaveLength(1);
});
