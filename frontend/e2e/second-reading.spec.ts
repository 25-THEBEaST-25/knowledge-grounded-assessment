import { expect } from "@playwright/test";
import { answerSheet, approvedAssessment, evaluatedSubmission, getSubmission, GOOD_ANSWERS, reviewUrl, signInFaculty, test, unique } from "./support";

test("two AI readings that differ are shown side by side and a person decides", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Consensus");
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"), answerSheet([`${GOOD_ANSWERS[0]} [readings-differ]`, GOOD_ANSWERS[1]]));
  expect((await getSubmission(request, sid)).result?.ai_total).toBeNull();

  await page.goto(reviewUrl(id, sid));
  await expect(page.getByText(/AI total incomplete\/6/)).toBeVisible();
  await expect(page.getByTestId("readings-differ")).toContainText("its readings differ on C1");
  const table = page.getByTestId("readings");
  await expect(table.getByRole("columnheader", { name: "Reading 1" })).toBeVisible();
  await expect(table.getByRole("columnheader", { name: "Reading 2" })).toBeVisible();
  const differing = page.getByTestId("readings-C1");
  await expect(differing).toContainText("Readings differ");
  await expect(differing.getByRole("cell").nth(0)).toContainText("SATISFIED");
  await expect(differing.getByRole("cell").nth(1)).toContainText("MISSING");
  await expect(page.getByTestId("readings-C2")).toContainText("Same in both");
  await expect(page.getByTestId("no-ai-marks")).toHaveText("No AI marks: the two AI readings differ (out of 4)");
  await expect(page.getByLabel("Final marks")).toHaveValue(""); // no marks are suggested, not even 0
  await expect(page.getByRole("button", { name: "Accept AI marks" })).toBeDisabled();

  // On a phone the table scrolls inside its card; the page itself does not get wider than the screen.
  const desktop = page.viewportSize()!;
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(async () => {
    expect((await page.getByTestId("readings-differ").boundingBox())!.width).toBeLessThan(390);
  }).toPass({ timeout: 5_000 });
  await page.setViewportSize(desktop);

  await page.getByLabel("Final marks").fill("4");
  await page.getByLabel("Review comment").fill("The first reading is right");
  await page.getByRole("button", { name: "Modify" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 4/4")).toBeVisible();
  await expect(page.getByText("AI none → Final 4")).toBeVisible();

  // The other answer: both readings agree, and can still be looked at.
  await page.getByRole("button", { name: /^Q1b/ }).click();
  await expect(page.getByText("AI-proposed marks: 2/2")).toBeVisible();
  await page.getByText("Read twice by the AI: both readings agree on every criterion").click();
  await expect(page.getByTestId("readings-C1")).toContainText("Same in both");
  await expect(page.getByRole("button", { name: "Accept AI marks" })).toBeEnabled();
});

test("a corrected answer is read again, and the page reports a disagreement without calling it a failure", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Reread");
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByText("AI-proposed marks: 4/4")).toBeVisible();

  const text = page.getByLabel("Student answer text");
  const original = await text.inputValue();
  await text.fill(`${original} [readings-differ]`);
  await page.getByRole("button", { name: "Save correction" }).click();
  await page.getByRole("button", { name: "Confirm OCR & evaluate" }).click();
  await expect(page.getByRole("status").filter({ hasText: "The two AI readings differ for Q1a" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(/could not be evaluated automatically/)).toHaveCount(0);
  await expect(page.getByTestId("readings-differ")).toBeVisible();

  await page.getByLabel("Student answer text").fill(original);
  await page.getByRole("button", { name: "Save correction" }).click();
  await expect(page.getByTestId("readings-differ")).toHaveCount(0); // those readings were of another text
  await page.getByRole("button", { name: "Confirm OCR & evaluate" }).click();
  await expect(page.getByText("AI-proposed marks: 4/4")).toBeVisible({ timeout: 20_000 });
  await page.getByText(/^Evaluation runs/).click();
  await expect(page.getByTestId("evaluation-history")).toContainText("readings differed on C1: no AI marks");

  const newest = page.getByTestId("evaluation-history").getByRole("listitem").first();
  await newest.getByText(/^Steps of this run/).click();
  await expect(newest.getByRole("listitem").filter({ hasText: "Second AI reading, asked separately" })).toBeVisible();
  await expect(newest.getByRole("listitem").last()).toHaveText("Recorded the outcome and left the marks to a person");
});
