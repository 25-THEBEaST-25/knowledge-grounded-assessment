import { expect, type Page } from "@playwright/test";
import {
  answerSheet, approvedAssessment, evaluatedSubmission, getSubmission, GOOD_ANSWERS, publish, reviewAll, reviewUrl,
  signInFaculty, signInStudent, test, unique,
} from "./support";

const inTwoHours = (page: Page) => page.evaluate(() => {
  const d = new Date(Date.now() + 2 * 3600_000), p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
});

test("a published result is unpublished, the student sends a new sheet, and only that one is reviewed and published", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Replace");
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(request, id, roll);
  await reviewAll(request, sid);
  await publish(request, sid);
  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);

  // While the result is published a new sheet is refused with the way to go.
  await page.goto(`/faculty/workflow/${id}`);
  const row = page.getByTestId("roster").getByRole("listitem").filter({ hasText: roll });
  await row.getByRole("button", { name: "Allow a new sheet" }).click();
  const form = page.getByRole("form", { name: `New sheet for ${roll}` });
  await form.getByLabel("New sheet until (your time zone)").fill(await inTwoHours(page));
  await expect(form.getByRole("button", { name: "Allow it" })).toBeDisabled(); // no reason yet
  await form.getByLabel(`Reason for ${roll}`).fill("Page 2 was cut off.");
  await form.getByRole("button", { name: "Allow it" }).click();
  await expect(page.getByTestId("students-card").getByRole("alert")).toContainText("Unpublish it with a reason first");

  await page.goto(reviewUrl(id, sid));
  await page.getByTestId("published-lock").getByLabel("Reason for unpublishing").fill("A page is missing");
  await page.getByLabel("Message to the student").fill("Your sheet has a missing page.");
  await page.getByRole("button", { name: "Unpublish to correct" }).click();
  await expect(page.getByText("Unpublished: the student no longer sees this result.")).toBeVisible();

  await page.goto(`/faculty/workflow/${id}`);
  await row.getByRole("button", { name: "Allow a new sheet" }).click();
  await form.getByLabel("New sheet until (your time zone)").fill(await inTwoHours(page));
  await form.getByLabel(`Reason for ${roll}`).fill("Page 2 was cut off.");
  await form.getByRole("button", { name: "Allow it" }).click();
  await expect(row).toContainText("New sheet allowed until");
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByText("This student may still send a new answer sheet")).toBeVisible();
  await expect(page.getByRole("button", { name: "Publish final marks" })).toBeDisabled();

  await student.goto(`/student/assessments/${id}`);
  await expect(student.getByTestId("notices")).toContainText("You may send a new answer sheet.");
  await expect(student.getByTestId("notices")).toContainText("Page 2 was cut off.");
  await expect(student.getByTestId("replacement")).toContainText("instead of your earlier one");
  await student.getByLabel("Answer sheet file").setInputFiles(answerSheet([...GOOD_ANSWERS, "A second page."]));
  await student.getByRole("button", { name: "Submit answer sheet" }).click();
  await expect(student.getByRole("status")).toContainText("was received");
  const sheets = student.getByTestId("my-submissions").getByRole("listitem");
  await expect(sheets.first()).toContainText("Replaced by your newer sheet");
  await expect(sheets.last()).toContainText("Current sheet");
  await expect(student.getByLabel("Answer sheet file")).toHaveCount(0);

  // The first sheet is kept, locked and linked to the current one.
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByTestId("replaced")).toContainText("Replaced.");
  await expect(page.getByRole("button", { name: "Modify" })).toBeDisabled();
  await page.getByTestId("replaced").getByRole("link").click();
  await expect(page.getByTestId("replaces")).toContainText("Current sheet.");
  const current = page.url().split("/").pop()!;
  await expect.poll(async () => (await getSubmission(request, current)).status).toBe("NEEDS_REVIEW");
  await page.reload();
  await page.getByRole("button", { name: "Confirm OCR & evaluate" }).click();
  await expect(page.getByText("Re-evaluation complete.")).toBeVisible({ timeout: 30_000 });
  await reviewAll(request, current);
  await page.reload();
  await page.getByRole("button", { name: "Publish final marks" }).click();
  await expect(page.getByTestId("published-lock")).toBeVisible();
  await student.goto("/student/workflow");
  await expect(student.getByText(title)).toHaveCount(1);
});
