import { expect } from "@playwright/test";
import { approvedAssessment, evaluatedSubmission, QUESTION_PAPER, reviewUrl, signInFaculty, test, unique } from "./support";

test("a drawing judged by the AI says what it saw, never as the student's words, and asks for a person", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Drawing");
  const { id } = await approvedAssessment(request, unique("Quiz with drawings on"), QUESTION_PAPER.replace("Explain", "Draw a diagram of"));
  const sid = await evaluatedSubmission(request, id, unique("R"));
  await page.goto(reviewUrl(id, sid));

  await expect(page.getByText("The AI judged a drawing: compare what it says it saw with the sheet").first()).toBeVisible();
  await expect(page.getByText("What the AI says it sees in the picture").first()).toBeVisible();
  await expect(page.getByTestId("seen-C1")).toContainText("1 picture(s): an arrow labelled SYN");
  await expect(page.getByTestId("seen-C1")).toContainText("Check it against the sheet.");
  await expect(page.getByTestId("quote-C1")).toHaveCount(0);
  await expect(page.getByTestId("quote-check-C1")).toHaveCount(0);

  // The answer without a drawing is judged by its words, as before.
  await page.getByRole("button", { name: /^Q1b/ }).click();
  await expect(page.getByText("Student's words, as quoted by the AI").first()).toBeVisible();
  await expect(page.getByText("What the AI says it sees in the picture")).toHaveCount(0);
});
