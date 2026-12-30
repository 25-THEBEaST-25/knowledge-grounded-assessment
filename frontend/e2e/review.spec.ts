import { expect, type Page } from "@playwright/test";
import {
  alerts, answerSheet, API_URL, approvedAssessment, auditActions, evaluatedSubmission, extractedSubmission,
  csrf, getSubmission, GOOD_ANSWERS, reviewAll, reviewUrl, signInFaculty, signInStudent, unique,
  STUB_CORS,
  test,
} from "./support";

test.beforeEach(({ page }) => signInFaculty(page));

const MISREAD = ["Q1(a) The client sends SYN to the server. The server replies. Then the client sends ACK.", GOOD_ANSWERS[1]];
const confirmButton = (page: Page) => page.getByRole("button", { name: "Confirm OCR & evaluate" });
const tab = (page: Page, q: string) => page.getByRole("button", { name: new RegExp(`^${q}`) });

async function confirmAndWait(page: Page) {
  await confirmButton(page).click();
  await expect(page.getByRole("button", { name: "Evaluating…" })).toBeDisabled();
  await expect(page.getByText("Re-evaluation complete.")).toBeVisible();
}

test("correcting OCR text requires a new confirmation and changes the proposed marks", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"), answerSheet(MISREAD));
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByText("OCR confirmation required.")).toBeVisible();
  await expect(page.getByAltText("Answer sheet page 1")).toBeVisible();
  await confirmAndWait(page);
  await expect(page.getByText("AI-proposed marks: 2/4")).toBeVisible();
  await expect(page.getByText("The answer does not mention 'syn-ack'.")).toBeVisible(); // the AI's reasoning, labelled as such
  await expect(page.getByText("USED", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Final marks")).toHaveValue("2"); // starts from the new proposal
  await expect(confirmButton(page)).toHaveCount(0);

  const save = page.getByRole("button", { name: "Save correction" });
  await expect(save).toBeDisabled();
  const text = page.getByLabel("Student answer text");
  await text.fill((await text.inputValue()).replace("The server replies.", "The server replies with SYN-ACK."));
  await save.click();
  await expect(page.getByText("Correction saved.")).toBeVisible();
  await expect(page.getByText("Corrected by faculty")).toBeVisible();
  await expect(confirmButton(page)).toBeVisible();
  expect((await getSubmission(request, sid)).ocr_review_confirmed).toBe(false);
  const refused = await request.post(`${API_URL}/submissions/${sid}/evaluate`, { headers: await csrf(request) });
  expect(refused.status()).toBe(422);

  await confirmAndWait(page);
  await expect(page.getByText("AI-proposed marks: 4/4")).toBeVisible();
  await expect(page.getByLabel("Final marks")).toHaveValue("4");
});

test("AI marks cannot be accepted before there are any", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"));
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByLabel("Student answer text")).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept AI marks" })).toBeDisabled();
  const [answer] = (await getSubmission(request, sid)).responses;
  const refused = await request.post(`${API_URL}/responses/${answer.id}/review`, {
    headers: await csrf(request),
    data: { action: "ACCEPT" },
  });
  expect(refused.status()).toBe(422);
});

test("a review page opened during evaluation updates itself when the marks arrive", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"));
  await request.post(`${API_URL}/submissions/${sid}/confirm-ocr`, { headers: await csrf(request) });
  await request.post(`${API_URL}/submissions/${sid}/evaluate`, { headers: await csrf(request) });
  expect((await getSubmission(request, sid)).status).toBe("EVALUATING");
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByText("AI-proposed marks: 4/4")).toBeVisible();
  await expect(page.getByLabel("Final marks")).toHaveValue("4");
});

test("saving a correction during evaluation is refused with the reason and keeps the typed text", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"));
  await page.goto(reviewUrl(id, sid));
  await page.getByLabel("Student answer text").fill("My careful correction");
  await request.post(`${API_URL}/submissions/${sid}/confirm-ocr`, { headers: await csrf(request) });
  await request.post(`${API_URL}/submissions/${sid}/evaluate`, { headers: await csrf(request) }); // e.g. a second tab
  await page.getByRole("button", { name: "Save correction" }).click();
  await expect(alerts(page)).toContainText("being evaluated right now"); // real 409
  await expect(page.getByLabel("Student answer text")).toHaveValue("My careful correction");
  await expect.poll(async () => (await getSubmission(request, sid)).status).toBe("NEEDS_REVIEW");
});

test("a Gemini failure is visible, gives no AI marks, cannot be accepted, and can be retried", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const marker = `[gemini-fails:1] ${unique("case")}`;
  const sid = await extractedSubmission(request, id, unique("R"), answerSheet([`${GOOD_ANSWERS[0]} ${marker}`, GOOD_ANSWERS[1]]));
  await page.goto(reviewUrl(id, sid));
  await confirmButton(page).click();
  // Q1(a) failed; the run then stopped calling the provider, so Q1(b) was not attempted either
  await expect(alerts(page)).toContainText("2 answer(s) could not be evaluated automatically (Q1a, Q1b)");
  await expect(page.getByText("The AI evaluation failed: no AI marks")).toBeVisible();
  await expect(page.getByTestId("ai-failure-reason")).toContainText("Gemini is unavailable (simulated).");
  // a failure is no proposal of 0 marks, and cannot be accepted
  await expect(page.getByTestId("no-ai-marks")).toHaveText("No AI marks: the AI evaluation failed (out of 4)");
  await expect(page.getByText("AI-proposed marks:")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Accept AI marks" })).toBeDisabled();
  await expect(page.getByText("There are no AI marks to accept: the AI evaluation failed.")).toBeVisible();

  await page.getByRole("link", { name: "← Assessment" }).click();
  await page.getByRole("button", { name: "Confirm OCR & evaluate" }).click();
  await expect(page.getByRole("row").filter({ hasText: "6/6" })).toBeVisible();
});

test("an answer that is not on the sheet is not called a failure of the AI, which was never asked", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"), answerSheet([GOOD_ANSWERS[0]]));
  await page.goto(reviewUrl(id, sid));
  await confirmButton(page).click();
  await expect(alerts(page)).toContainText("1 answer(s) could not be evaluated automatically (Q1b)");
  await tab(page, "Q1b").click();
  await expect(page.getByTestId("no-ai-marks")).toHaveText("No AI marks: the AI was not asked (out of 2)");
  await expect(page.getByTestId("ai-failure-reason")).toContainText("No answer was found on the sheet for this question.");
  await expect(page.getByText(/ANSWER_NOT_FOUND|AI evaluation failed/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Accept AI marks" })).toBeDisabled();
});

test("a run that ends without evaluating anything is reported, not waited for (stubbed start)", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"));
  // Accepted but never run: the page then reads the real, unevaluated submission.
  await page.route("**/evaluate?force=false", (route) =>
    route.fulfill({ status: 202, headers: STUB_CORS, json: { status: "ACCEPTED" } }),
  );
  await page.goto(reviewUrl(id, sid));
  await confirmButton(page).click();
  await expect(alerts(page)).toContainText("2 answer(s) could not be evaluated automatically (Q1a, Q1b)");
});

test("an evaluation that cannot start is reported and can be tried again", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"));
  await page.route("**/confirm-ocr", (route) => route.abort(), { times: 1 });
  await page.goto(reviewUrl(id, sid));
  await confirmButton(page).click();
  await expect(alerts(page)).toContainText("Could not start evaluation: Cannot reach the backend");
  await confirmAndWait(page);
  await expect(alerts(page)).toHaveCount(0);
});

test("faculty review every answer, publish, and the student sees the final marks", async ({ page, request }) => {
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(request, id, roll);
  await page.goto(reviewUrl(id, sid));
  const publish = page.getByRole("button", { name: "Publish final marks" });
  await expect(page.getByText("AI-proposed marks: 4/4")).toBeVisible();
  await expect(publish).toBeDisabled();

  const modify = page.getByRole("button", { name: "Modify" });
  await page.getByLabel("Final marks").fill("3");
  await modify.click();
  await expect(alerts(page)).toContainText("a comment/reason is required"); // 422
  await page.getByLabel("Review comment").fill("Sequence numbers not mentioned");
  await page.getByLabel("Final marks").fill("9");
  await modify.click();
  await expect(alerts(page)).toContainText("final_marks must be between 0 and 4"); // 422
  await page.getByLabel("Final marks").fill("3");
  await modify.click();
  await expect(page.getByText("Faculty-reviewed final marks: 3/4")).toBeVisible();
  await expect(page.getByText("AI 4 → Final 3")).toBeVisible();
  await expect(publish).toBeDisabled(); // Q1b is not reviewed yet

  await tab(page, "Q1b").click();
  await page.getByRole("button", { name: "Accept AI marks" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 2/2")).toBeVisible();
  await expect(page.getByText(/AI total 6\/6 · Final 5 · FINAL/)).toBeVisible();

  // Hold the request so that a second click lands while it is in flight.
  await page.route("**/publish", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.continue();
  });
  await publish.dblclick();
  await expect(page.getByText(/· PUBLISHED/)).toBeVisible();
  await expect(page.getByText("Published: the student can now see final marks.")).toBeVisible();
  await expect(publish).toBeDisabled();
  expect((await auditActions(request, id)).filter((a) => a === "result.published")).toHaveLength(1);

  await signInStudent(page, roll); // the student whose sheet it is, in this browser
  await page.goto("/student/workflow");
  await expect(page.getByText(title)).toBeVisible();
  await expect(page.getByText("Final: 5/6")).toBeVisible();
  await expect(page.getByText("Faculty comment: Sequence numbers not mentioned")).toBeVisible();
  await expect(page.getByText(/AI-proposed marks:|evidence/i)).toHaveCount(0);
});

test("an empty marks field is not saved as zero", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  await page.goto(reviewUrl(id, sid));
  await page.getByLabel("Final marks").fill("");
  await page.getByLabel("Review comment").fill("Needs another look");
  await page.getByRole("button", { name: "Modify" }).click();
  await expect(alerts(page)).toContainText("Enter the final marks");
  expect((await getSubmission(request, sid)).responses[0].reviews).toHaveLength(0);
});

test("a failed publish is shown as an error and can be repeated", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  await reviewAll(request, sid);
  await page.route("**/publish", (route) => route.abort(), { times: 1 });
  await page.goto(reviewUrl(id, sid));
  const publish = page.getByRole("button", { name: "Publish final marks" });
  await publish.click();
  await expect(alerts(page)).toContainText("Cannot reach the backend");
  expect((await getSubmission(request, sid)).result?.published).toBe(false);
  await publish.click();
  await expect(page.getByText(/· PUBLISHED/)).toBeVisible();
  await expect(alerts(page)).toHaveCount(0);
});

test("what a person did while the page still followed the run stays on the page when the run ends", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Quick");
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"));
  // Marks show as soon as an answer is evaluated: here the page learns only later that the whole run has ended.
  let ended = false;
  await page.route(`**/submissions/${sid}`, async (route) => {
    const response = await route.fetch();
    const view = await response.json();
    await route.fulfill({ response, json: ended || !view.responses[1].ai_marks ? view : { ...view, status: "EVALUATING" } });
  });
  await page.goto(reviewUrl(id, sid));
  await page.getByRole("button", { name: "Confirm OCR & evaluate" }).click();
  await page.getByRole("button", { name: "Accept AI marks" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 4/4")).toBeVisible();
  await page.getByRole("button", { name: /^Q1b/ }).click();
  await page.getByRole("button", { name: "Accept AI marks" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 2/2")).toBeVisible();
  await page.getByRole("button", { name: "Publish final marks" }).click();
  const published = page.getByText("Published: the student can now see final marks.");
  await expect(published).toBeVisible();

  ended = true;
  await page.waitForResponse((r) => r.url().endsWith(`/submissions/${sid}`)); // the page's next look
  await page.waitForTimeout(500);
  await expect(published).toBeVisible();
  await expect(page.getByText(/Re-evaluation complete/)).toHaveCount(0);
});

test("a reply from before publishing that arrives after it does not show the result as unpublished", async ({ page, request }) => {
  await signInFaculty(page, "Dr. Quick");
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"));
  let hold = false;
  let release = () => {};
  const released = new Promise<void>((resolve) => (release = resolve));
  let held = () => {};
  const isHeld = new Promise<void>((resolve) => (held = resolve));
  await page.route(`**/submissions/${sid}`, async (route) => {
    const response = await route.fetch();
    const view = await response.json();
    if (hold) {
      hold = false; // only this one: the page's look at the run, answered before the result is published
      held();
      await released;
      return route.fulfill({ response, json: view });
    }
    await route.fulfill({ response, json: view.published || !view.responses[1].ai_marks ? view : { ...view, status: "EVALUATING" } });
  });
  await page.goto(reviewUrl(id, sid));
  await confirmButton(page).click();
  for (const [question, marks] of [["Q1a", "4/4"], ["Q1b", "2/2"]]) {
    await tab(page, question).click();
    await page.getByRole("button", { name: "Accept AI marks" }).click();
    await expect(page.getByText(`Faculty-reviewed final marks: ${marks}`)).toBeVisible();
  }
  hold = true;
  await isHeld;
  await page.getByRole("button", { name: "Publish final marks" }).click();
  const published = page.getByText("Published: the student can now see final marks.");
  await expect(published).toBeVisible();
  await expect(page.getByTestId("published-lock")).toBeVisible();

  const late = page.waitForResponse((r) => r.url().endsWith(`/submissions/${sid}`));
  release();
  await late;
  await page.waitForTimeout(500);
  await expect(page.getByTestId("published-lock")).toBeVisible();
  await expect(published).toBeVisible();
});
