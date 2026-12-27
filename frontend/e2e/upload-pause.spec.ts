import { expect } from "@playwright/test";
import {
  answerSheet, API_URL, approvedAssessment, csrf, GOOD_ANSWERS, signInFaculty, signInStudent, test, unique,
} from "./support";

test("a change of the marking material pauses uploads, and the approval opens them with a later deadline", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Pause");
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  const close = new Date(Date.now() + 2 * 3600_000);
  close.setSeconds(0, 0);
  for (const [method, path, data] of [
    ["POST", "/students", { students: [{ roll_no: roll }] }],
    ["PATCH", "/student-access", { questions_visible: true, student_uploads_open: true, uploads_close_at: close.toISOString() }],
  ] as const) {
    const res = await request.fetch(`${API_URL}/assessments/${id}${path}`, { method, headers: await csrf(request), data });
    expect(res.ok(), await res.text()).toBeTruthy();
  }
  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  await student.goto(`/student/assessments/${id}`);
  await expect(student.getByLabel("Answer sheet file")).toBeVisible();

  // The owner is warned before saving; text being typed in the settings survives the change of state.
  await page.goto(`/faculty/workflow/${id}`);
  const warning = page.getByTestId("uploads-warning");
  const card = page.getByTestId("students-card");
  await expect(warning).toContainText("Students can upload now.");
  await expect(card.getByTestId("uploads-state")).toContainText("Open");
  const item = page.locator("details").filter({ hasText: "Q1a" });
  await item.locator("summary").click();
  await item.getByLabel("Model answer").fill("SYN, then SYN-ACK, then ACK.");
  await item.getByRole("button", { name: /^Save/ }).click();
  await expect(warning).toContainText("Student uploads are paused.");
  await expect(card.getByTestId("uploads-state")).toContainText("Paused");

  // A page that is still open is refused with the reason; the questions stay readable.
  await student.getByLabel("Answer sheet file").setInputFiles(answerSheet(GOOD_ANSWERS));
  await student.getByRole("button", { name: "Submit answer sheet" }).click();
  await expect(student.locator('main [role="alert"]')).toContainText("Uploads are paused while your faculty updates the marking material");
  await student.reload();
  await expect(student.getByTestId("questions")).toContainText("Q1a");
  await expect(student.getByTestId("no-upload")).toContainText("Your deadline will be moved by the time lost.");
  await expect(student.getByTestId("notices")).toContainText("Uploads are paused");

  await page.getByRole("button", { name: "Approve materials" }).click();
  await expect(warning).toContainText("Students can upload now.");
  const later = new Date(close.getTime() + 3600_000); // at least an hour
  const local = await page.evaluate((iso) => {
    const d = new Date(iso), p = (n: number) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
  }, later.toISOString());
  await expect(card.getByLabel(/Upload deadline/)).toHaveValue(local);
  await student.reload();
  await expect(student.getByTestId("notices")).toContainText("Uploads are open again. Your new deadline is");
  await student.getByLabel("Answer sheet file").setInputFiles(answerSheet(GOOD_ANSWERS));
  await student.getByRole("button", { name: "Submit answer sheet" }).click();
  await expect(student.getByRole("status")).toContainText("was received");
});
