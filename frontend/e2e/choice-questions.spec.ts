import { expect } from "@playwright/test";
import { addDocuments, answerSheet, approveMaterials, createAssessment, evaluatedSubmission, reviewUrl, signInFaculty, test, unique } from "./support";

const PAPER = "Q1 Which protocol opens a connection first? [1 mark]\n(a) UDP\n(b) TCP\n(c) IP\nQ2 Which one is faster? [1 mark]\n(a) UDP\n(b) TCP\n"
  + "Q3 Calculate the time to send 1000 bits at 100 bit/s. [2 marks]\n";

test("a choice is marked by fixed rules, an unclear one is left to a person, and a wrong sum is pointed out", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Choice");
  const { id } = await createAssessment(request, unique("Choice quiz"));
  await addDocuments(request, id, {
    question_paper: PAPER, model_answer: "Q1 (b) TCP\nQ2 (a)\nQ3 t = 1000 / 100 = 10 s\n",
    rubric: "Q1\n- Correct option (1 mark)\nQ2\n- Correct option (1 mark)\nQ3\n- Right result (2 marks)\n",
  });
  await approveMaterials(request, id);
  const sid = await evaluatedSubmission(request, id, unique("R"), answerSheet(["Q1 b", "Q2 a or b", "Q3 t = 1000 / 100 = 100 s"]));
  await page.goto(reviewUrl(id, sid));

  await expect(page.getByText("Marks proposed by fixed rules, without the AI: 1/1")).toBeVisible();
  await expect(page.getByTestId("rationale-C1")).toHaveText("Option b was chosen; the model answer is option b.");
  await expect(page.getByText("as quoted by the AI")).toHaveCount(0); // no AI had a part in it
  await page.getByRole("button", { name: "Accept AI marks" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 1/1")).toBeVisible(); // a person still decides

  await page.getByRole("button", { name: /^Q2/ }).click();
  await expect(page.getByTestId("no-ai-marks")).toContainText("the chosen option could not be read with certainty");
  await expect(page.getByRole("button", { name: "Accept AI marks" })).toBeDisabled();

  await page.getByRole("button", { name: /^Q3/ }).click();
  await expect(page.getByTestId("sums-that-differ")).toContainText("1000 / 100 = 100 s");
  await expect(page.getByTestId("no-ai-marks")).toContainText("there is no AI evaluator for this type of answer");
});
