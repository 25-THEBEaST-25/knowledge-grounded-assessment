import { expect, type APIRequestContext } from "@playwright/test";
import { API_URL, approvedAssessment, approveMaterials, createAssessment, addDocuments, csrf, evaluatedSubmission, getSubmission, reviewAll, reviewUrl, RUBRIC, signInFaculty, test, unique } from "./support";

async function changeModelAnswer(request: APIRequestContext, id: string, text: string) {
  const items = (await (await request.get(`${API_URL}/assessments/${id}`)).json()).items as { id: string; full_id: string }[];
  const q = items.find((i) => i.full_id === "Q1a")!;
  const r = await request.patch(`${API_URL}/assessments/${id}/subquestions/${q.id}`, { headers: await csrf(request), data: { model_answer: text } });
  expect(r.status()).toBe(200);
}

test("AI marks from before a changed model answer are kept, not accepted, and evaluated again", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Outdated");
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  await changeModelAnswer(request, id, "SYN, then SYN-ACK, then ACK.");

  // While the change waits for approval, evaluating again is refused and the AI marks stay.
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByTestId("ai-outdated")).toContainText("The model answer changed after the AI evaluated this answer");
  await expect(page.getByText("AI-proposed marks: 4/4")).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept AI marks" })).toBeDisabled();
  await page.getByRole("button", { name: "Evaluate again" }).click();
  await expect(page.getByText(/Q1a was changed and is waiting for approval/)).toBeVisible();
  await expect(page.getByText("AI-proposed marks: 4/4")).toBeVisible();

  await approveMaterials(request, id);
  await page.getByRole("button", { name: "Evaluate again" }).click();
  await expect(page.getByText("Re-evaluation complete. Review the updated proposed marks.")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("ai-outdated")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Evaluate again" })).toHaveCount(0);
  await page.getByRole("button", { name: "Accept AI marks" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 4/4")).toBeVisible();

  // Changed once more after the decision: the marks count, and the page says what changed.
  await changeModelAnswer(request, id, "SYN, SYN-ACK and ACK, with sequence numbers.");
  await page.reload();
  await expect(page.getByTestId("changed-since-review")).toContainText("The model answer changed after these marks were decided");
  await expect(page.getByText("Faculty-reviewed final marks: 4/4")).toBeVisible();
});

test("marks decided for an earlier model answer are not published until a person decides them again", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Again");
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  await reviewAll(request, sid);
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByText("Faculty-reviewed final marks: 4/4")).toBeVisible();
  await changeModelAnswer(request, id, "SYN, SYN-ACK and ACK, with sequence numbers.");
  await approveMaterials(request, id);

  // This page still shows the earlier model answer: it can neither publish nor decide marks from it.
  await page.getByRole("button", { name: "Publish final marks" }).click();
  await expect(page.getByText(/Not published: texts changed after the marks were decided: Q1a \(model answer\)/)).toBeVisible();
  await page.getByLabel("Final marks").fill("3");
  await page.getByLabel("Review comment").fill("Sequence numbers are missing");
  await page.getByRole("button", { name: "Modify" }).click();
  await expect(page.getByText(/Review not saved: .* changed after it was shown to you/)).toBeVisible();

  await page.reload();
  await expect(page.getByTestId("changed-since-review")).toContainText("Decide them again before publishing");
  await page.getByLabel("Final marks").fill("3");
  await page.getByLabel("Review comment").fill("Sequence numbers are missing");
  await page.getByRole("button", { name: "Modify" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 3/4")).toBeVisible();
  await expect(page.getByTestId("changed-since-review")).toHaveCount(0);
  await page.getByRole("button", { name: "Publish final marks" }).click();
  await expect(page.getByText("Published: the student can now see final marks.")).toBeVisible();
});

test("an answer without an AI evaluator shows no AI marks, not 0", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Drawing");
  const { id } = await createAssessment(request);
  await addDocuments(request, id, {
    question_paper: "Q1(a) Draw the TCP three-way handshake. [4 marks]\nQ1(b) State the purpose of the sliding window. [2 marks]\n",
    model_answer: "Q1(a) Three arrows: SYN, SYN-ACK and ACK.\nQ1(b) It gives flow control.\n", rubric: RUBRIC,
  });
  await approveMaterials(request, id);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  expect((await getSubmission(request, sid)).result?.ai_total).toBeNull();

  await page.goto(reviewUrl(id, sid));
  await expect(page.getByTestId("no-ai-marks")).toHaveText("No AI marks: there is no AI evaluator for this type of answer (out of 4)");
  await expect(page.getByRole("button", { name: "Accept AI marks" })).toBeDisabled();
  await page.getByLabel("Final marks").fill("3");
  await page.getByLabel("Review comment").fill("Arrow directions are right");
  await page.getByRole("button", { name: "Modify" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 3/4")).toBeVisible();
});

test("a page that shows earlier AI marks cannot accept newer ones unseen", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Earlier");
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));

  // The page as it was before the last evaluation: Q1a had 3 AI marks then, and has 4 now.
  await page.route(`${API_URL}/submissions/${sid}`, async (route) => {
    const response = await route.fetch();
    const sub = await response.json();
    sub.responses.find((r: { subquestion: string }) => r.subquestion === "Q1a").ai_marks = 3;
    await route.fulfill({ response, json: sub });
  });
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByText("AI-proposed marks: 3/4")).toBeVisible();
  await page.getByRole("button", { name: "Accept AI marks" }).click();
  await expect(page.getByText(/the AI now proposes 4 marks, not 3\. Reload the page/)).toBeVisible();

  await page.unroute(`${API_URL}/submissions/${sid}`);
  await page.reload();
  await expect(page.getByText("AI-proposed marks: 4/4")).toBeVisible();
  await page.getByRole("button", { name: "Accept AI marks" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 4/4")).toBeVisible();
});
