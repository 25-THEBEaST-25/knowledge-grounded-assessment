import { expect } from "@playwright/test";
import {
  answerSheet, API_URL, approvedAssessment, csrf, GOOD_ANSWERS, registerHere, signInFaculty, signInStudent, test, textFile, unique,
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

test("an answer to a question corrected meanwhile is refused until the student has seen the correction", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Version");
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  const owner = async (method: "PATCH" | "POST", path: string, data?: object) => {
    const res = await request.fetch(`${API_URL}/assessments/${id}${path}`, { method, headers: await csrf(request), data });
    expect(res.ok(), `${path}: ${await res.text()}`).toBeTruthy();
  };
  await owner("POST", "/students", { students: [{ roll_no: roll }] });
  await owner("PATCH", "/student-access", { questions_visible: true, student_uploads_open: true });

  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  await student.goto(`/student/assessments/${id}`);
  await expect(student.getByTestId("questions")).toContainText("handshake");

  // Nobody has submitted yet, so the owner may still correct the question: hide, edit, approve, show.
  const { items } = await (await request.get(`${API_URL}/assessments/${id}`)).json();
  await owner("PATCH", "/student-access", { questions_visible: false, hide_reason: "A question was wrong." });
  await owner("PATCH", `/subquestions/${items[0].id}`, { text: "Explain how TCP closes a connection." });
  await owner("POST", "/approve");
  await owner("PATCH", "/student-access", { questions_visible: true });

  const submit = async () => {
    await student.getByLabel("Answer sheet file").setInputFiles(answerSheet(GOOD_ANSWERS));
    await student.getByRole("button", { name: "Submit answer sheet" }).click();
  };
  await submit();
  await expect(student.locator('main [role="alert"]')).toContainText("The questions have changed since you opened this page");
  await student.reload();
  await expect(student.getByTestId("questions")).toContainText("Explain how TCP closes a connection.");
  await expect(student.getByTestId("my-submissions")).toHaveCount(0);
  await submit();
  await expect(student.getByRole("status")).toContainText("was received");
});

test("answers to instructions changed meanwhile are refused until the student has seen the change", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Instruct");
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  const owner = async (method: "PATCH" | "POST", path: string, data: object) => {
    const res = await request.fetch(`${API_URL}/assessments/${id}${path}`, { method, headers: await csrf(request), data });
    expect(res.ok(), `${path}: ${await res.text()}`).toBeTruthy();
  };
  await owner("POST", "/students", { students: [{ roll_no: roll }] });
  await owner("PATCH", "/student-access", { student_uploads_open: true, instructions: "Answer any two." });

  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  await student.goto(`/student/assessments/${id}`);
  await expect(student.getByText("Answer any two.")).toBeVisible();
  await owner("PATCH", "/student-access", { instructions: "Answer all questions." });

  const submit = async () => {
    await student.getByLabel("Answer sheet file").setInputFiles(answerSheet(GOOD_ANSWERS));
    await student.getByRole("button", { name: "Submit answer sheet" }).click();
  };
  await submit();
  await expect(student.locator('main [role="alert"]')).toContainText("The instructions have changed since you opened this page");
  await student.reload();
  await expect(student.getByText("Answer all questions.")).toBeVisible();
  await submit();
  await expect(student.getByRole("status")).toContainText("was received");
});

test("faculty confirm each sheet uploaded after students had seen other questions", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Confirm");
  const { id } = await approvedAssessment(request);
  const owner = async (method: "PATCH" | "POST", path: string, data?: object) => {
    const res = await request.fetch(`${API_URL}/assessments/${id}${path}`, { method, headers: await csrf(request), data });
    expect(res.ok(), `${path}: ${await res.text()}`).toBeTruthy();
  };
  const sheet = page.getByLabel("Choose answer sheet");
  const confirm = page.getByLabel(/written for the questions as they are now/);

  await page.goto(`/faculty/workflow/${id}`);
  await page.getByLabel("Student roll number").fill(unique("R"));
  await expect(sheet).toBeEnabled();
  await expect(confirm).toHaveCount(0);

  const { items } = await (await request.get(`${API_URL}/assessments/${id}`)).json();
  await owner("PATCH", "/student-access", { questions_visible: true });
  await owner("PATCH", "/student-access", { questions_visible: false, hide_reason: "A question was wrong." });
  await owner("PATCH", `/subquestions/${items[0].id}`, { text: "Explain how TCP closes a connection." });
  await owner("POST", "/approve");

  await page.reload();
  const roll = unique("R");
  await page.getByLabel("Student roll number").fill(roll);
  await expect(confirm).toBeVisible();
  await expect(sheet).toBeDisabled();
  await confirm.check();
  await sheet.setInputFiles(answerSheet(GOOD_ANSWERS));
  await expect(page.getByRole("listitem").filter({ hasText: roll }).first()).toBeVisible({ timeout: 30_000 });
  await expect(confirm).not.toBeChecked(); // the next sheet is confirmed by itself
});
