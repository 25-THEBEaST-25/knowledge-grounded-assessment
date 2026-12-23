import { expect } from "@playwright/test";
import {
  answerSheet, approvedAssessment, GOOD_ANSWERS, registerHere, signInFaculty, signInStudent, test, textFile, unique,
} from "./support";

test("an owner opens an assessment to students, who see it and upload their own sheet once", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Roster");
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");

  // The owner sets what students see and adds the roll number to the roster.
  await page.goto(`/faculty/workflow/${id}`);
  const card = page.getByTestId("students-card");
  await expect(card.getByTestId("uploads-state")).toContainText("Closed");
  await card.getByLabel("Instructions for students").fill("Answer every part. Show your working.");
  await card.getByLabel(/Show students the approved questions/).check();
  await card.getByLabel(/Let students upload/).check();
  await card.getByRole("button", { name: "Save student settings" }).click();
  await expect(card.getByTestId("uploads-state")).toContainText("Open");
  await card.getByLabel("Roll numbers to add").fill(`${roll}, Rosa Student`);
  await card.getByRole("button", { name: "Add" }).click();
  await expect(card.getByTestId("roster")).toContainText(roll);
  await expect(card.getByTestId("roster")).toContainText("No account yet");

  // The owner invites that roll number; the code is shown once.
  await card.getByTestId("roster").getByRole("listitem").filter({ hasText: roll }).getByRole("button", { name: "Invite" }).click();
  const code = (await card.getByTestId("code-value").textContent())?.trim() ?? "";
  expect(code.length).toBeGreaterThan(20);

  // The student registers with it and finds the assessment on their dashboard.
  const student = await (await browser.newContext()).newPage();
  await registerHere(student, code, `${unique("rosa")}@e2e.test`.toLowerCase(), "Rosa Student");
  await student.goto("/student");
  await student.getByTestId("my-assessments").getByRole("link", { name: title }).click();
  await expect(student.getByTestId("instructions")).toHaveText("Answer every part. Show your working.");
  await expect(student.getByTestId("questions")).toContainText("Q1a");
  await expect(student.getByTestId("questions")).not.toContainText("SYN-ACK and the client answers"); // no model answer

  // An invalid file is refused with the reason, and does not use up the upload.
  await student.getByLabel("Answer sheet file").setInputFiles(textFile("answers.png", "not an image"));
  await student.getByRole("button", { name: "Submit answer sheet" }).click();
  await expect(student.locator('main [role="alert"]')).toContainText("does not match");

  await student.getByLabel("Answer sheet file").setInputFiles(answerSheet(GOOD_ANSWERS));
  await student.getByRole("button", { name: "Submit answer sheet" }).click();
  await expect(student.getByRole("status")).toContainText("was received");
  await expect(student.getByTestId("my-submissions")).toContainText("uploaded by you");
  await expect(student.getByRole("button", { name: "Submit answer sheet" })).toHaveCount(0); // once only

  // The faculty side sees the sheet, waiting for OCR confirmation as any sheet does.
  await page.reload();
  await expect(card.getByTestId("roster")).toContainText("Sheet received");
  await expect(page.getByText(roll).first()).toBeVisible();
});

test("a student not on the roster cannot open the assessment", async ({ page, request, browser }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const outsider = await (await browser.newContext()).newPage();
  await signInStudent(outsider, unique("R"));
  await outsider.goto(`/student/assessments/${id}`);
  await expect(outsider.locator('main [role="alert"]')).toContainText("not found");
  await outsider.goto("/student");
  await expect(outsider.getByText("No assessments yet")).toBeVisible();
});
