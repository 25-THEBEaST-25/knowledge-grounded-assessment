import { expect } from "@playwright/test";
import {
  answerSheet, API_URL, approvedAssessment, csrf, GOOD_ANSWERS, signInFaculty, signInStudent, test, unique,
} from "./support";

test("answered instructions are corrected with a reason, students are told, and the sheet keeps what it was written for", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Instruct");
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  for (const [method, path, data] of [
    ["POST", "/students", { students: [{ roll_no: roll }] }],
    ["PATCH", "/student-access", { questions_visible: true, student_uploads_open: true, instructions: "Answer any two." }],
  ] as const) {
    const res = await request.fetch(`${API_URL}/assessments/${id}${path}`, { method, headers: await csrf(request), data });
    expect(res.ok(), await res.text()).toBeTruthy();
  }
  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  await student.goto(`/student/assessments/${id}`);
  await student.getByLabel("Answer sheet file").setInputFiles(answerSheet(GOOD_ANSWERS));
  await student.getByRole("button", { name: "Submit answer sheet" }).click();
  await expect(student.getByRole("status")).toContainText("was received");

  // The owner cannot simply change them; a correction needs a reason.
  await page.goto(`/faculty/workflow/${id}`);
  const card = page.getByTestId("students-card");
  await expect(card).toContainText("Locked: students have answered under them.");
  await card.getByRole("button", { name: "Correct the instructions" }).click();
  const form = card.getByRole("group", { name: "Correct the instructions" });
  await form.getByLabel("Corrected instructions").fill("Answer all questions.");
  await expect(form.getByRole("button", { name: "Save the correction" })).toBeDisabled();
  await form.getByLabel("Reason for the correction").fill("All parts count.");
  await expect(form.getByRole("button", { name: "Save the correction" })).toBeDisabled(); // new sheets: undecided
  await form.getByLabel("No, their sheet counts").check();
  await form.getByRole("button", { name: "Save the correction" }).click();
  await expect(card).toContainText("The instructions were corrected and the students told.");
  await card.getByText("All 2 versions of the instructions").click();
  await expect(card.getByTestId("instruction-history")).toContainText("Reason: All parts count.");

  await student.reload();
  const notices = student.getByTestId("notices");
  await expect(notices).toContainText("Before: Answer any two.");
  await expect(notices).toContainText("Now: Answer all questions.");
  await expect(notices).toContainText("All parts count.");

  // The person who marks sees both versions, and which one this sheet was written for.
  const subs = await (await request.get(`${API_URL}/assessments/${id}/dashboard`)).json();
  await page.goto(`/faculty/workflow/${id}/review/${subs.submissions[0].id}`);
  const task = page.getByTestId("sheet-task");
  await expect(task).toContainText("Shown to the student when they uploaded this sheet");
  await expect(task).toContainText("Instructions: Answer any two.");
  await expect(task.getByRole("alert")).toContainText("changed after this sheet was uploaded");
  await task.getByText("All 2 versions of the instructions").click();
  await expect(task.getByTestId("instruction-history")).toContainText("Version 1 (original) · this sheet");
});
