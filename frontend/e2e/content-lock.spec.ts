import { expect } from "@playwright/test";
import {
  API_URL, approvedAssessment, auditActions, csrf, evaluatedSubmission, extractedSubmission, publish, reviewAll, signInFaculty, test, textFile, unique,
} from "./support";

test("published questions are locked on the page and by the server; hiding them allows a correction", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Content");
  const { id } = await approvedAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  const item = page.locator("details").filter({ hasText: "Q1a" });
  const banner = page.getByTestId("content-lock");
  const question = item.getByLabel(/^Question/);
  const students = page.getByTestId("students-card");
  const showQuestions = students.getByLabel("Show students the approved questions and their marks");

  await item.locator("summary").click();
  await expect(question).toBeEnabled();
  await expect(banner).toHaveCount(0);

  await showQuestions.check();
  await students.getByRole("button", { name: "Save student settings" }).click();
  await expect(banner).toContainText("Published: the questions are locked.");
  await expect(question).toBeDisabled();
  await expect(item.getByLabel("Maximum marks")).toBeDisabled();
  await expect(page.locator("#file-question_paper")).toBeDisabled();
  await expect(students.getByLabel("Instructions for students")).toBeDisabled();
  await expect(page.locator("#file-reference")).toBeEnabled();

  // The page still saves what is permitted, although it sends the locked fields along unchanged.
  await item.getByLabel("Model answer").fill("SYN, then SYN-ACK, then ACK.");
  await item.getByRole("button", { name: /^Save/ }).click();
  await expect(item.getByText("needs approval")).toBeVisible();

  // The server refuses without the page's help.
  const refused = await request.post(`${API_URL}/assessments/${id}/documents`, {
    headers: await csrf(request),
    multipart: { kind: "question_paper", file: textFile("new.txt", "Q1(a) Explain UDP. [10 marks]\n") },
  });
  expect(refused.status()).toBe(409);
  expect((await refused.json()).detail).toContain("its questions are shown to students");

  await showQuestions.uncheck();
  await students.getByLabel("Reason for hiding the questions").fill("A question was wrong.");
  await students.getByRole("button", { name: "Save student settings" }).click();
  await expect(banner).toHaveCount(0);
  await expect(question).toBeEnabled();
});

test("a published result locks the questions and the rubric", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Result");
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  await reviewAll(request, sid);
  await publish(request, sid);
  await page.goto(`/faculty/workflow/${id}`);
  await expect(page.getByTestId("content-lock")).toContainText("unpublish every published result");
  await expect(page.locator("#file-question_paper")).toBeDisabled();
  await expect(page.locator("#file-rubric")).toBeDisabled();
  await page.locator("details summary").first().click();
  await expect(page.getByLabel("Criterion 1 description").first()).toBeDisabled();
});

test("hiding answered questions does not unlock them, and an unchanged save keeps the approval", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Answered");
  const { id } = await approvedAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  const item = page.locator("details").filter({ hasText: "Q1a" });
  const students = page.getByTestId("students-card");
  const showQuestions = students.getByLabel("Show students the approved questions and their marks");
  const saveSettings = students.getByRole("button", { name: "Save student settings" });
  const banner = page.getByTestId("content-lock");

  await item.locator("summary").click();
  const saved = page.waitForResponse((r) => r.request().method() === "PATCH" && r.url().includes("/subquestions/"));
  await item.getByRole("button", { name: /^Save/ }).click();
  expect(await (await saved).json()).toEqual({ ok: true, changed: false });
  await expect(item.getByText("approved", { exact: true })).toBeVisible();
  expect(await auditActions(request, id)).not.toContain("subquestion.edited");

  await showQuestions.check();
  await saveSettings.click();
  await expect(banner).toContainText("stop showing the questions to students");
  await extractedSubmission(request, id, unique("R"));

  await showQuestions.uncheck();
  await students.getByLabel("Reason for hiding the questions").fill("A question was wrong.");
  await saveSettings.click();
  await expect(banner).toContainText("Students have answered them");
  await expect(item.getByLabel(/^Question/)).toBeDisabled();
  await expect(page.locator("#file-question_paper")).toBeDisabled();
  await expect(students.getByLabel("Instructions for students")).toBeDisabled();
});
