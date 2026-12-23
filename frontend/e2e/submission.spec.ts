import { expect, type Page } from "@playwright/test";
import {
  answerSheet, approvedAssessment, createAssessment, extractedSubmission, getSubmission, GOOD_ANSWERS, signInFaculty,
  unique,
  test,
} from "./support";

test.beforeEach(({ page }) => signInFaculty(page));

// A submission's row: not the roll number's line in the Students card's roster.
const row = (page: Page, roll: string) => page.locator('li:not([data-testid="roster"] > li)').filter({ hasText: roll });

async function uploadSheet(page: Page, roll: string, sheet: ReturnType<typeof answerSheet>) {
  await page.getByLabel("Student roll number").fill(roll);
  await page.getByLabel("Student name").fill("Asha");
  await page.getByLabel("Choose answer sheet").setInputFiles(sheet);
}

test("submissions are locked until the materials are approved", async ({ page, request }) => {
  const { id } = await createAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  await page.getByLabel("Student roll number").fill("R001");
  await expect(page.getByText("Approve the assessment materials before uploading submissions.")).toBeVisible();
  await expect(page.getByLabel("Choose answer sheet")).toBeDisabled();
});

test("an uploaded sheet is processed, then evaluated only after OCR confirmation", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  await page.goto(`/faculty/workflow/${id}`);
  await expect(page.getByLabel("Choose answer sheet")).toBeDisabled(); // no roll number yet
  await uploadSheet(page, roll, answerSheet(GOOD_ANSWERS));

  await expect(row(page, roll)).toContainText("PROCESSING");
  await expect(row(page, roll).getByRole("link", { name: "Open review" })).toHaveCount(0);
  await expect(row(page, roll)).toContainText("NEEDS_REVIEW"); // the page polls by itself
  await expect(page.getByText("No evaluation results yet.")).toBeVisible(); // nothing is marked before confirmation

  await row(page, roll).getByRole("button", { name: "Confirm OCR & evaluate" }).click();
  await expect(row(page, roll)).toContainText("EVALUATING");
  await expect(row(page, roll)).toContainText("NEEDS_REVIEW");
  await expect(page.getByRole("row").filter({ hasText: roll })).toContainText("6/6");
  await expect(page.getByText("2 answer(s) awaiting faculty review")).toBeVisible();
});

test("the same sheet uploaded twice is not processed again", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  const sheet = answerSheet(GOOD_ANSWERS);
  await extractedSubmission(request, id, roll, sheet);
  let processed = 0;
  page.on("request", (r) => {
    if (r.url().includes("/process")) processed++;
  });
  await page.goto(`/faculty/workflow/${id}`);
  await uploadSheet(page, roll, sheet);
  await expect(page.getByText("The same file has already been uploaded for this student.")).toBeVisible();
  await expect(row(page, roll)).toHaveCount(1);
  expect(processed).toBe(0);
});

test("a file whose content is not an image is refused", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  await page.goto(`/faculty/workflow/${id}`);
  await uploadSheet(page, roll, { ...answerSheet([]), buffer: Buffer.from("not an image") });
  await expect(page.getByText("File content does not match its extension.")).toBeVisible();
  await expect(page.getByText("No student submissions yet.")).toBeVisible();
});

test("an OCR failure is shown and can be retried once per click", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  await page.goto(`/faculty/workflow/${id}`);
  await uploadSheet(page, roll, answerSheet(GOOD_ANSWERS, { failures: 1 }));
  await expect(row(page, roll)).toContainText("FAILED");
  await expect(row(page, roll)).toContainText("OCR engine unavailable (simulated).");

  // Hold the retry request so that the second click lands while it is in flight.
  let retries = 0;
  await page.route("**/process?force=true", async (route) => {
    retries++;
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.continue();
  });
  await row(page, roll).getByRole("button", { name: "Retry" }).dblclick();
  await expect(row(page, roll)).toContainText("NEEDS_REVIEW");
  await expect(page.getByText("already being processed")).toHaveCount(0);
  expect(retries).toBe(1);
});

test("a sheet whose processing could not start is still listed, with a retry", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  await page.route("**/process?force=false", (route) => route.abort());
  await page.goto(`/faculty/workflow/${id}`);
  await uploadSheet(page, roll, answerSheet(GOOD_ANSWERS));
  await expect(page.getByText("Cannot reach the backend")).toBeVisible();
  await expect(row(page, roll)).toContainText("UPLOADED");
  await row(page, roll).getByRole("button", { name: "Retry" }).click();
  await expect(row(page, roll)).toContainText("NEEDS_REVIEW");
});

test("an answer missing from the sheet is flagged, not invented", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"), answerSheet([GOOD_ANSWERS[0]]));
  await page.goto(`/faculty/workflow/${id}/review/${sid}`);
  await page.getByRole("button", { name: /^Q1b/ }).click();
  await expect(page.getByText("No answer was found on the sheet for this question")).toBeVisible();
  await expect(page.getByLabel("Student answer text")).toHaveValue("");
  expect((await getSubmission(request, sid)).result).toBeNull();
});
