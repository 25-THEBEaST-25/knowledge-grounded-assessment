import { expect } from "@playwright/test";
import { API_URL, approvedAssessment, csrf, signInFaculty, signInStudent, test, unique } from "./support";

test("shown questions stay visible while the owner edits; hiding and removing need a reason the student reads", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Notice");
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  const owner = async (method: "PATCH" | "POST", path: string, data?: object) => {
    const res = await request.fetch(`${API_URL}/assessments/${id}${path}`, { method, headers: await csrf(request), data });
    expect(res.ok(), `${path}: ${await res.text()}`).toBeTruthy();
  };
  await owner("POST", "/students", { students: [{ roll_no: roll }] });
  await owner("PATCH", "/student-access", { questions_visible: true });
  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);

  // A new model answer needs approval; the student still reads the questions.
  const { items } = await (await request.get(`${API_URL}/assessments/${id}`)).json();
  await owner("PATCH", `/subquestions/${items[0].id}`, { model_answer: "A clearer model answer." });
  await student.goto(`/student/assessments/${id}`);
  await expect(student.getByTestId("questions")).toContainText("Q1a");
  await expect(student.getByTestId("notices")).toHaveCount(0);

  // Hiding: no reason, no save.
  await page.goto(`/faculty/workflow/${id}`);
  const card = page.getByTestId("students-card");
  const save = card.getByRole("button", { name: "Save student settings" });
  await card.getByLabel(/Show students the approved questions/).uncheck();
  await expect(card.getByText("Students will see this. Do not name other students.")).toBeVisible();
  await expect(save).toBeDisabled();
  await card.getByLabel("Reason for hiding the questions").fill("Question 1 was printed wrong. <b>Sorry</b>");
  await save.click();
  await expect(card.getByRole("status")).toContainText("Saved.");
  await student.reload();
  await expect(student.getByTestId("notices")).toContainText("Your faculty has hidden the questions");
  await expect(student.getByTestId("notices")).toContainText("Reason: Question 1 was printed wrong. <b>Sorry</b>"); // plain text
  await expect(student.getByTestId("notices")).not.toContainText("Dr. Notice");
  await expect(student.getByTestId("questions")).toHaveCount(0);

  // Removing.
  await card.getByTestId("roster").getByRole("listitem").filter({ hasText: roll }).getByRole("button", { name: "Remove" }).click();
  const form = card.getByRole("form", { name: `Remove ${roll}` });
  await expect(form).toContainText("can no longer open this assessment");
  await expect(form.getByRole("button", { name: `Remove ${roll}` })).toBeDisabled();
  await form.getByLabel(`Reason for removing ${roll}`).fill("You are in another group.");
  await form.getByRole("button", { name: `Remove ${roll}` }).click();
  await expect(card.getByText("No students yet.")).toBeVisible();
  await student.goto("/student");
  await expect(student.getByText("No assessments yet")).toBeVisible();
  const first = student.getByTestId("notices").getByRole("listitem").first();
  await expect(first).toContainText(title);
  await expect(first).toContainText("You are in another group.");
});
