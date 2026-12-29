import { expect, type Page } from "@playwright/test";
import { alerts, createAssessment, MODEL_ANSWERS, QUESTION_PAPER, RUBRIC, signInFaculty, STUB_CORS, textFile, unique, test } from "./support";

test.beforeEach(({ page }) => signInFaculty(page));

async function upload(page: Page, label: string, name: string, content: string, items: number) {
  await page.getByLabel(label).setInputFiles(textFile(name, content));
  await expect(page.getByText(`Parsed ${items} item(s) from ${name}.`)).toBeVisible();
}

test("create an assessment, upload and correct its materials, then approve", async ({ page }) => {
  const title = unique("Networks quiz");
  await page.goto("/faculty/workflow");
  const create = page.getByRole("button", { name: "Create" });
  await expect(page.getByText(/Papers with a choice, such as .answer any two., are not supported yet/)).toBeVisible();
  await expect(create).toBeDisabled();
  await page.getByLabel("Subject code").fill("CN301");
  await page.getByLabel("Subject name").fill("Computer Networks");
  await expect(create).toBeDisabled();
  await page.getByLabel("Assessment title").fill(title);
  await create.click();
  await page.getByRole("link", { name: title }).click();

  await expect(page.getByText("No materials uploaded yet.")).toBeVisible();
  await expect(page.getByText("No student submissions yet.")).toBeVisible();
  const approve = page.getByRole("button", { name: "Approve materials" });
  await expect(approve).toBeDisabled();

  await upload(page, "Question paper", "paper.txt", QUESTION_PAPER, 2);
  await expect(page.getByText("MODEL_ANSWER_MISSING")).toHaveCount(2);
  await upload(page, "Model answers", "answers.txt", MODEL_ANSWERS, 2);
  await upload(page, "Marking scheme / rubric", "rubric.txt", RUBRIC, 2);
  await expect(page.getByText("RUBRIC_MISSING")).toHaveCount(0);

  // Raise Q1b to 3 marks: the total must be flagged until the rubric matches.
  const q1b = page.locator("details", { hasText: "Q1b" });
  await q1b.locator("summary").click();
  await q1b.getByLabel("Maximum marks").fill("3");
  await q1b.getByRole("button", { name: /^Save/ }).click();
  await expect(q1b.getByText("RUBRIC_TOTAL_DIFFERS_FROM_MAX_MARKS")).toBeVisible();
  await q1b.getByLabel("Criterion 1 marks").fill("3");
  await q1b.getByRole("button", { name: /^Save/ }).click();
  await expect(q1b.getByText("RUBRIC_TOTAL_DIFFERS_FROM_MAX_MARKS")).toHaveCount(0);

  await approve.click();
  await expect(page.getByText("Approved 2 item(s). RAG: INDEXED")).toBeVisible();
  await expect(page.getByText("MATERIALS_APPROVED")).toBeVisible();
  await page.reload();
  await q1b.locator("summary").click();
  await expect(q1b.getByLabel("Maximum marks")).toHaveValue("3");
});

test("the question editor shows answers and rubric uploaded after the question paper", async ({ page, request }) => {
  const { id } = await createAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  await upload(page, "Question paper", "paper.txt", QUESTION_PAPER, 2);
  await upload(page, "Model answers", "answers.txt", MODEL_ANSWERS, 2);
  await upload(page, "Marking scheme / rubric", "rubric.txt", RUBRIC, 2);
  const q1a = page.locator("details", { hasText: "Q1a" });
  await q1a.locator("summary").click();
  await expect(q1a.getByLabel("Model answer")).toHaveValue(/server replies with SYN-ACK/);
  await expect(q1a.getByLabel("Criterion 2 description")).toHaveValue("Server replies SYN-ACK");

  const question = q1a.getByRole("textbox", { name: /^Question/ });
  // Saving an unrelated edit must not wipe the uploaded model answer.
  await question.fill("Explain the TCP handshake.");
  await q1a.getByRole("button", { name: /^Save/ }).click();
  await expect(q1a.getByRole("button", { name: /^Save \(/ })).toBeEnabled();
  await page.reload();
  await q1a.locator("summary").click();
  await expect(question).toHaveValue("Explain the TCP handshake.");
  await expect(q1a.getByLabel("Model answer")).toHaveValue(/server replies with SYN-ACK/);
});

test("an upload made before the page knows who is signed in is not refused", async ({ page, request }) => {
  const { id } = await createAssessment(request);
  let answered = false;
  await page.route("**/auth/me", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500)); // a slow answer: the rest of the page is there before it
    answered = true;
    await route.continue();
  });
  await page.goto(`/faculty/workflow/${id}`);
  await page.getByLabel("Question paper").setInputFiles(textFile("paper.txt", QUESTION_PAPER));
  expect(answered).toBe(false);
  await expect(page.getByText("Parsed 2 item(s) from paper.txt.")).toBeVisible();
});

test("a model answer cannot be saved empty, and the typed text stays", async ({ page, request }) => {
  const { id } = await createAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  await upload(page, "Question paper", "paper.txt", QUESTION_PAPER, 2);
  await upload(page, "Model answers", "answers.txt", MODEL_ANSWERS, 2);
  const q1a = page.locator("details", { hasText: "Q1a" });
  await q1a.locator("summary").click();
  const question = q1a.getByRole("textbox", { name: /^Question/ });
  await question.fill("Explain the TCP handshake.");
  await q1a.getByLabel("Model answer").fill("\u200b  ");
  await q1a.getByRole("button", { name: /^Save/ }).click();
  await expect(q1a.getByText("The model answer of Q1a cannot be empty")).toBeVisible();
  await expect(question).toHaveValue("Explain the TCP handshake."); // nothing typed is lost

  await q1a.getByLabel("Model answer").fill("SYN, SYN-ACK, ACK.");
  await q1a.getByRole("button", { name: /^Save/ }).click();
  await expect(q1a.getByText("cannot be empty")).toHaveCount(0);
  await page.getByRole("button", { name: "Approve materials" }).click();
  await expect(page.getByText(/Approved 2 item/)).toBeVisible();
});

test("rejected and duplicate material uploads are explained", async ({ page, request }) => {
  const { id } = await createAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  await page.getByLabel("Question paper").setInputFiles(textFile("empty.txt", ""));
  await expect(page.getByText("Uploaded file is empty.")).toBeVisible(); // 422
  await expect(page.getByText("No materials uploaded yet.")).toBeVisible();

  await upload(page, "Question paper", "paper.txt", QUESTION_PAPER, 2);
  await page.getByRole("button", { name: "Approve materials" }).click();
  await expect(page.getByText(/Nothing can be approved yet/)).toBeVisible(); // 422
  await page.getByLabel("Question paper").setInputFiles(textFile("paper.txt", QUESTION_PAPER));
  await expect(page.getByText("Duplicate file ignored.")).toBeVisible();
});

test("a double click creates one assessment", async ({ page }) => {
  const title = unique("Double click");
  let posts = 0;
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/assessments")) posts++;
  });
  await page.goto("/faculty/workflow");
  await page.getByLabel("Subject code").fill("CN301");
  await page.getByLabel("Subject name").fill("Computer Networks");
  await page.getByLabel("Assessment title").fill(title);
  await page.getByRole("button", { name: "Create" }).dblclick();
  await expect(page.getByRole("link", { name: title })).toHaveCount(1);
  expect(posts).toBe(1);
});

test("an unhandled server error is reported as a server error, not as an unreachable backend", async ({ page }) => {
  await page.goto("/faculty/workflow");
  await page.getByLabel("Subject code").fill("CN301");
  await page.getByLabel("Subject name").fill("Computer Networks");
  await page.getByLabel("Assessment title").fill("E2E unhandled server error"); // e2e_server.py raises for this title
  await page.getByRole("button", { name: "Create" }).click();
  await expect(alerts(page)).toContainText("Internal server error");
  await expect(alerts(page)).not.toContainText("secret-internal-detail");
  await expect(page.getByLabel("Assessment title")).toHaveValue("E2E unhandled server error"); // input kept
});

// The backend does not return 403 today; these only check how the UI shows a given response.
for (const [status, body, message] of [
  [403, { detail: "Not allowed." }, "Not allowed."],
  [409, { detail: "Changed by someone else." }, "Changed by someone else."],
  [500, "<html>proxy error</html>", "Request failed (500)."],
] as const) {
  test(`a ${status} response is shown and the form can be used again (stubbed response)`, async ({ page }) => {
    await page.route("**/assessments", (route) =>
      route.request().method() === "POST"
        ? route.fulfill({
            status,
            headers: STUB_CORS,
            ...(typeof body === "string" ? { body } : { json: body }),
          })
        : route.fallback(),
    );
    await page.goto("/faculty/workflow");
    await page.getByLabel("Subject code").fill("CN301");
    await page.getByLabel("Subject name").fill("Computer Networks");
    await page.getByLabel("Assessment title").fill("Any");
    await page.getByRole("button", { name: "Create" }).click();
    await expect(alerts(page)).toHaveText(message);
    await expect(page.getByRole("button", { name: "Create" })).toBeEnabled();
  });
}

test("an unreachable backend is reported", async ({ page }) => {
  await page.route("**/assessments", (route) => route.abort());
  await page.goto("/faculty/workflow");
  await expect(alerts(page)).toContainText("Cannot reach the backend");
});
