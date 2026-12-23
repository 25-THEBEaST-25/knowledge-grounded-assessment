import { expect, type Page } from "@playwright/test";
import {
  ACCOUNT_PASSWORD, ADMIN_EMAIL, ADMIN_PASSWORD, answerSheet, GOOD_ANSWERS, MODEL_ANSWERS, QUESTION_PAPER, RUBRIC,
  textFile, unique, test,
} from "./support";
import { signInOnPage } from "./accounts-support";

/** The whole journey through the pages only, as people would do it: no API shortcuts. Each person has a browser. */

async function registerFromLink(page: Page, link: string, email: string, name: string) {
  await page.goto(link);
  await expect(page.getByLabel("Invitation code")).not.toHaveValue("");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("Password", { exact: true }).fill(ACCOUNT_PASSWORD);
  await page.getByLabel("Password again").fill(ACCOUNT_PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
}

async function upload(page: Page, label: string, name: string, content: string, items: number) {
  await page.getByLabel(label).setInputFiles(textFile(name, content));
  await expect(page.getByText(`Parsed ${items} item(s) from ${name}.`)).toBeVisible();
}

test("admin → faculty → assessment → student → sheet → AI → review → publish → student sees the result", async ({ browser }) => {
  test.setTimeout(120_000);
  const title = unique("Journey quiz");
  const roll = unique("J");
  const facultyEmail = `${unique("prof")}@e2e.test`.toLowerCase();
  const studentEmail = `${unique("stu")}@e2e.test`.toLowerCase();

  // 1. The admin invites a faculty member.
  const head = await (await browser.newContext()).newPage();
  await signInOnPage(head, ADMIN_EMAIL, ADMIN_PASSWORD);
  await head.getByLabel("Invitation role").selectOption("faculty");
  await head.getByLabel("Invitation email").fill(facultyEmail);
  await head.getByRole("button", { name: "Create invitation" }).click();
  const facultyLink = (await head.getByTestId("code-link").textContent()) ?? "";

  // 2. The faculty member registers from the link and creates an assessment.
  const prof = await (await browser.newContext()).newPage();
  await registerFromLink(prof, facultyLink, facultyEmail, "Prof Journey");
  await expect(prof).toHaveURL(/\/faculty\/workflow$/);
  await prof.getByLabel("Subject code").fill("CN301");
  await prof.getByLabel("Subject name").fill("Computer Networks");
  await prof.getByLabel("Assessment title").fill(title);
  await prof.getByRole("button", { name: "Create" }).click();
  await prof.getByRole("link", { name: title }).click();

  // 3. Materials: question paper, model answers, rubric; then approval.
  await upload(prof, "Question paper", "paper.txt", QUESTION_PAPER, 2);
  await upload(prof, "Model answers", "answers.txt", MODEL_ANSWERS, 2);
  await upload(prof, "Marking scheme / rubric", "rubric.txt", RUBRIC, 2);
  await prof.getByRole("button", { name: "Approve materials" }).click();
  await expect(prof.getByText(/Approved 2 item\(s\)/)).toBeVisible();

  // 4. Open it to students, add the roll number, invite it.
  const card = prof.getByTestId("students-card");
  await card.getByLabel(/Show students the approved questions/).check();
  await card.getByLabel(/Let students upload/).check();
  await card.getByRole("button", { name: "Save student settings" }).click();
  await expect(card.getByTestId("uploads-state")).toContainText("Open");
  await card.getByLabel("Roll numbers to add").fill(`${roll}, Jo Student`);
  await card.getByRole("button", { name: "Add" }).click();
  await card.getByTestId("roster").getByRole("listitem").filter({ hasText: roll }).getByRole("button", { name: "Invite" }).click();
  const studentLink = (await card.getByTestId("code-link").textContent()) ?? "";
  expect(studentLink).toMatch(/\/register#code=/);

  // 5. The student registers, opens the assessment and submits a sheet.
  const student = await (await browser.newContext()).newPage();
  await registerFromLink(student, studentLink, studentEmail, "Jo Student");
  await expect(student).toHaveURL(/\/student$/);
  await student.getByTestId("my-assessments").getByRole("link", { name: title }).click();
  await student.getByLabel("Answer sheet file").setInputFiles(answerSheet(GOOD_ANSWERS));
  await student.getByRole("button", { name: "Submit answer sheet" }).click();
  await expect(student.getByRole("status")).toContainText("was received");

  // 6. Faculty: the sheet has been read (OCR); they confirm it, the AI proposes marks, they review and publish.
  await prof.reload();
  await expect(card.getByTestId("roster")).toContainText("Sheet received");
  await expect(prof.getByRole("link", { name: "Open review" })).toBeVisible({ timeout: 30_000 });
  await prof.getByRole("link", { name: "Open review" }).click();
  await prof.getByRole("button", { name: "Confirm OCR & evaluate" }).click();
  await expect(prof.getByText("AI-proposed marks: 4/4")).toBeVisible({ timeout: 30_000 });
  await prof.getByLabel("Review comment").fill("Good, but name the flags");
  await prof.getByLabel("Final marks").fill("3");
  await prof.getByRole("button", { name: "Modify" }).click();
  await expect(prof.getByText("Faculty-reviewed final marks: 3/4")).toBeVisible();
  await prof.getByRole("button", { name: /^Q1b/ }).click();
  await prof.getByRole("button", { name: "Accept AI marks" }).click();
  await expect(prof.getByText("Faculty-reviewed final marks: 2/2")).toBeVisible();
  // Before publishing, the student sees no marks at all.
  await student.goto("/student/workflow");
  await expect(student.getByText("Final:")).toHaveCount(0);
  await prof.getByRole("button", { name: "Publish final marks" }).click();
  await expect(prof.getByText("Published: the student can now see final marks.")).toBeVisible();

  // 7. The student sees the faculty's final marks and comment, never the AI's proposal or evidence.
  await student.reload();
  await expect(student.getByText(title)).toBeVisible();
  await expect(student.getByText("Final: 5/6")).toBeVisible();
  await expect(student.getByText("Faculty comment: Good, but name the flags")).toBeVisible();
  await expect(student.getByText(/AI-proposed marks:|evidence/i)).toHaveCount(0);

  // 8. The admin's account list shows both new accounts.
  await head.reload();
  await expect(head.getByText(facultyEmail).first()).toBeVisible();
  await expect(head.getByText(studentEmail).first()).toBeVisible();
});
