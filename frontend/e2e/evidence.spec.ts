import { expect } from "@playwright/test";
import { answerSheet, approvedAssessment, evaluatedSubmission, reviewUrl, signInFaculty, test, unique } from "./support";

test("the review page keeps the student's quoted words, the AI's reasoning and the run history apart", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  // Q1a mentions every rubric keyword; Q1b mentions none, so the AI quotes nothing there.
  const sid = await evaluatedSubmission(request, id, unique("R"), answerSheet([
    "Q1(a) The client sends SYN, the server replies SYN-ACK and the client returns ACK",
    "Q1(b) I am not sure about this one",
  ]));
  await page.goto(reviewUrl(id, sid));
  await page.getByRole("button", { name: /^Q1a/ }).click();
  const quotes = page.locator('[data-testid^="quote-C"]');
  await expect(quotes.first()).toBeVisible();
  await expect(page.locator('[data-testid^="quote-check-"]').first()).toHaveText("Found in the answer text");
  await expect(page.getByText("AI reasoning (generated, not evidence)").first()).toBeVisible();
  await expect(page.locator('[data-testid^="rationale-"]').first()).toContainText("The answer uses");

  const history = page.getByTestId("evaluation-history");
  await history.locator("> summary").click(); // not the summaries of the runs inside
  await expect(history).toContainText("text-evidence-v2");
  await expect(history).toContainText("(current)");

  await page.getByRole("button", { name: /^Q1b/ }).click();
  await expect(page.getByText("None quoted.").first()).toBeVisible();
});
