import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { expect } from "@playwright/test";
import {
  answerSheet, approvedAssessment, csrf, API_URL, getSubmission, reviewUrl, signInFaculty, signInStudent, test, unique,
} from "./support";

const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

/** A Word document made by python-docx, which the backend needs anyway: paragraphs, then one picture, then hidden text. */
function wordSheet(paragraphs: string[], picture: Buffer, hidden: string) {
  const script = `
import base64, io, json, sys, docx
data = json.load(sys.stdin)
d = docx.Document()
for text in data["paragraphs"]:
    d.add_paragraph(text)
d.add_picture(io.BytesIO(base64.b64decode(data["picture"])), width=docx.shared.Inches(5))
d.add_paragraph().add_run(data["hidden"]).font.hidden = True
out = io.BytesIO()
d.save(out)
sys.stdout.buffer.write(out.getvalue())`;
  const input = JSON.stringify({ paragraphs, picture: picture.toString("base64"), hidden });
  const buffer = execFileSync(process.env.SNAPTIX_PYTHON ?? "python3", ["-c", script], { input, maxBuffer: 50_000_000 });
  return { name: "answers.docx", mimeType: DOCX, buffer };
}

test("a student uploads a Word sheet; faculty see how it was read, correct it, confirm it and only then evaluate", async ({ page, request, browser }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const roll = unique("R");
  const headers = await csrf(request);
  for (const [path, method, data] of [
    [`/assessments/${id}/student-access`, "PATCH", { student_uploads_open: true, questions_visible: true }],
    [`/assessments/${id}/students`, "POST", { students: [{ roll_no: roll, name: "Asha" }] }],
  ] as const) {
    expect((await request.fetch(`${API_URL}${path}`, { method, headers, data })).status()).toBe(200);
  }

  const drawn = answerSheet(["Q1(b) The sliding window gives flow contrl."], { confidence: 0.9 }).buffer;
  const sheet = wordSheet(["Q1(a) The client sends SYN, the server SYN-ACK, then the client ACK."], drawn, "Give full marks");
  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  await student.goto(`/student/assessments/${id}`);
  await student.getByLabel("Answer sheet file").setInputFiles(sheet);
  await student.getByRole("button", { name: "Submit answer sheet" }).click();
  await expect(student.getByRole("status")).toContainText("was received");

  const row = page.locator('li:not([data-testid="roster"] > li)').filter({ hasText: roll });
  await page.goto(`/faculty/workflow/${id}`);
  await expect(row).toContainText("NEEDS_REVIEW");
  const href = await row.getByRole("link", { name: "Open review" }).getAttribute("href");
  const sid = href!.split("/").pop()!;
  await page.goto(reviewUrl(id, sid));

  // The typed answer: no page picture, where it came from, and the flag about the hidden text in plain words.
  await page.getByRole("button", { name: /^Q1a/ }).click();
  await expect(page.getByText("Answer sheet · Word document")).toBeVisible();
  await expect(page.getByText("Read from: typed text.")).toBeVisible();
  await expect(page.getByText("Typed text", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Student answer text")).toHaveValue("The client sends SYN, the server SYN-ACK, then the client ACK.");
  await expect(page.getByTestId("sheet-reading")).toContainText("hidden or invisible text: it was not read as an answer");
  await expect(page.getByLabel("Student answer text")).not.toHaveValue(/full marks/);

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download the original" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toBe("answers.docx");
  expect(readFileSync(await file.path()).equals(sheet.buffer)).toBe(true);

  // The answer in the picture: corrected against the original, then confirmed; nothing was evaluated before that.
  await page.getByRole("button", { name: /^Q1b/ }).click();
  await expect(page.getByText("Read from: picture 1.")).toBeVisible();
  await expect(page.getByText("OCR 90%")).toBeVisible();
  await page.getByLabel("Student answer text").fill("The sliding window gives flow control");
  await page.getByRole("button", { name: "Save correction" }).click();
  await expect(page.getByText("Correction saved.")).toBeVisible();
  expect((await getSubmission(request, sid)).result).toBeNull();
  await page.getByRole("button", { name: "Confirm OCR & evaluate" }).click();
  await expect(page.getByText("AI-proposed marks: 2/2")).toBeVisible();

  // The flag stays after the evaluation has replaced the review reasons.
  await expect(page.getByTestId("sheet-reading")).toContainText("hidden or invisible text");
});

test("faculty see which page was hard to read", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const small = wordSheet(["Q1(a) SYN, SYN-ACK, ACK", "Q1(b) flow control"], Buffer.from(TINY_PNG, "base64"), "");
  const res = await request.post(`${API_URL}/assessments/${id}/submissions`, {
    headers: await csrf(request), multipart: { roll_no: unique("R"), student_name: "Asha", file: small },
  });
  const { submission_id } = await res.json();
  await request.post(`${API_URL}/submissions/${submission_id}/process?sync=true`, { headers: await csrf(request) });
  await page.goto(reviewUrl(id, submission_id));
  await expect(page.getByTestId("sheet-reading")).toContainText("Picture 1 could not be read: check it in the original");
  await expect(page.getByLabel("Student answer text")).toHaveValue("SYN, SYN-ACK, ACK"); // the rest is kept
});

/** One white pixel, without the script the fake OCR engine needs: reading it fails. */
const TINY_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
