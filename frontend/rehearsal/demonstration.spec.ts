import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Browser, type Page } from "@playwright/test";

/** docs/DEMO.md from the first invitation to PO attainment, through the pages only, as the presenter does it. The marks are those of the
 * guide, whatever the AI proposes; what it proposed is written to rehearsal-results/report.md beside them. */
const DIR = process.env.REHEARSAL_DIR!;
const PASSWORD = process.env.REHEARSAL_PASSWORD!;
const WITH_AI = Boolean(process.env.GEMINI_API_KEY);
const file = (...names: string[]) => join(DIR, "files", ...names);

/** Final marks of Q1(a) and Q1(b), as in docs/DEMO.md and FINAL_MARKS of demo_seed.py. */
const MARKS: Record<string, [number, number]> = { "23CS001": [4, 2], "23CS002": [3, 0], "23CS003": [4, 0], "23CS004": [0, 0], "23CS005": [0, 2] };
const lines: string[] = [];

let shots = 0;
async function shot(page: Page, name: string) {
  mkdirSync(join(DIR, "screenshots"), { recursive: true });
  await page.screenshot({ path: join(DIR, "screenshots", `${String(++shots).padStart(2, "0")}-${name}.png`), fullPage: true });
}

const newPerson = async (browser: Browser) => (await browser.newContext()).newPage();

async function register(page: Page, link: string, email: string, name: string) {
  await page.goto(link);
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Full name").fill(name);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Password again").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
}

async function createAssessment(page: Page, title: string) {
  await page.goto("/faculty/workflow");
  await page.getByLabel("Subject code").fill("DEMO-CN");
  await page.getByLabel("Subject name").fill("Computer Networks (demo)");
  await page.getByLabel("Assessment title").fill(title);
  await page.getByRole("button", { name: "Create" }).click();
  await page.getByRole("link", { name: title }).click();
}

async function materials(page: Page, files: [string, string][]) {
  for (const [label, path] of files) {
    await page.getByLabel(label).setInputFiles(path);
    await expect(page.getByText(/^(Parsed \d+ item|Uploaded|Stored)/).filter({ hasText: path.split("/").pop() })).toBeVisible();
  }
  await page.getByRole("button", { name: "Approve materials" }).click();
  await expect(page.getByText(/Approved \d+ item\(s\)/)).toBeVisible({ timeout: 60_000 });
}

const row = (page: Page, roll: string) => page.locator('li:not([data-testid="roster"] > li)').filter({ hasText: roll });

async function addSheet(page: Page, roll: string, path: string) {
  await page.getByLabel("Student roll number").fill(roll);
  await page.getByLabel("Student name").fill(`Made Up ${roll.slice(-1)}`);
  await page.getByLabel("Choose answer sheet").setInputFiles(path);
  await expect(row(page, roll)).toContainText("NEEDS_REVIEW", { timeout: 240_000 }); // read by the real OCR engine
}

async function evaluate(page: Page) {
  await page.getByRole("button", { name: "Confirm OCR & evaluate" }).click();
  // The answer that is open has its outcome, and then the whole sheet: the real AI can take a minute for each answer.
  await expect(page.getByText(/AI-proposed marks: |Marks proposed by fixed rules|No AI marks(?! yet)/).first()).toBeVisible({ timeout: 15 * 60_000 });
  await expect(page.getByText(/Evaluation is running|This submission is being evaluated/)).toHaveCount(0, { timeout: 15 * 60_000 });
}

/** What is proposed for the answer that is open: a number, or null and the reason the page gives. */
async function proposal(page: Page): Promise<{ marks: number | null; says: string }> {
  const says = (await page.getByText(/AI-proposed marks: |Marks proposed by fixed rules|No AI marks/).first().textContent()) ?? "";
  const found = says.match(/: ([\d.]+)\/[\d.]+/);
  return { marks: found ? Number(found[1]) : null, says: says.trim() };
}

async function decide(page: Page, question: string, marks: number, outOf: number) {
  await page.getByRole("button", { name: new RegExp(`^${question}`) }).click();
  await expect(page.getByRole("heading", { name: new RegExp(`^${question} · `) })).toBeVisible();
  const proposed = await proposal(page);
  if (proposed.marks === marks) await page.getByRole("button", { name: "Accept AI marks" }).click();
  else {
    await page.getByLabel("Review comment").fill("As in the guide of the demonstration");
    await page.getByLabel("Final marks").fill(String(marks));
    await page.getByRole("button", { name: "Modify" }).click();
  }
  await expect(page.getByText(`Faculty-reviewed final marks: ${marks}/${outOf}`)).toBeVisible();
  return proposed;
}

/** After each sheet, so that a rehearsal that stops leaves what it has. */
function report() {
  writeFileSync(join(DIR, "report.md"), `# Rehearsal of ${new Date().toISOString().slice(0, 16)} UTC\n\nOCR: PaddleOCR, on printed text. AI: ${
    WITH_AI ? `Gemini, ${process.env.GEMINI_MODEL || "the default model"}` : "none: GEMINI_API_KEY was not set"}. Made-up answers only.\n\n`
    + `| Sheet | Question | Proposed | Guide | |\n| --- | --- | --- | --- | --- |\n${lines.join("\n")}\n`);
}

test("the demonstration, from the first invitation to PO attainment", async ({ browser }) => {
  const admin = await newPerson(browser), faculty = await newPerson(browser), student = await newPerson(browser);
  const failures: string[] = [];
  for (const page of [admin, faculty, student]) {
    page.on("pageerror", (error) => failures.push(`${page.url()}: ${error.message}`));
    page.on("response", (r) => { if (r.status() >= 500) failures.push(`${r.status()} ${r.url()}`); });
  }

  await test.step("1. The admin invites a faculty member", async () => {
    await admin.goto("/login");
    await admin.getByLabel("Email", { exact: true }).fill("admin@demo.example");
    await admin.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await admin.getByRole("button", { name: "Sign in" }).click();
    await admin.getByLabel("Invitation role").selectOption("faculty");
    await admin.getByLabel("Invitation email").fill("faculty@demo.example");
    await admin.getByRole("button", { name: "Create invitation" }).click();
    await register(faculty, (await admin.getByTestId("code-link").textContent()) ?? "", "faculty@demo.example", "Dr. Demo");
    await expect(faculty).toHaveURL(/\/faculty\/workflow$/);
    await shot(faculty, "faculty-home");
  });

  await test.step("2. An assessment with its materials", async () => {
    await createAssessment(faculty, "Computer Networks quiz");
    await materials(faculty, [["Question paper", file("demo_question_paper.txt")], ["Model answers", file("demo_model_answers.txt")],
      ["Marking scheme / rubric", file("demo_rubric.txt")], ["Reference notes (optional)", file("demo_reference_notes.txt")]]);
    await shot(faculty, "materials-approved");
  });
  const assessment = faculty.url();

  await test.step("3. Five printed answer sheets are read", async () => {
    for (const roll of Object.keys(MARKS)) await addSheet(faculty, roll, file("class", `${roll}.png`));
    await expect(faculty.getByText("No evaluation results yet.")).toBeVisible(); // nothing is marked before a person confirmed the text
    await shot(faculty, "sheets-read");
  });

  await test.step("6a. The student signs up; no marks are shown and nothing says that any exist", async () => {
    const card = faculty.getByTestId("students-card");
    await card.getByRole("button", { name: "Invite 23CS001" }).click();
    await register(student, (await card.getByTestId("code-link").textContent()) ?? "", "student@demo.example", "Made Up 1");
    await expect(student).toHaveURL(/\/student$/);
  });

  for (const [roll, [q1a, q1b]] of Object.entries(MARKS)) {
    await test.step(`4 and 5. ${roll} is evaluated, decided and published`, async () => {
      await faculty.goto(assessment);
      await row(faculty, roll).getByRole("link", { name: "Open review" }).click();
      const read = await faculty.getByLabel("Student answer text").inputValue();
      await evaluate(faculty);
      await shot(faculty, `review-${roll}`);
      if (roll === "23CS005") await expect(faculty.getByText("looks like an attempt to instruct the AI")).toBeVisible();
      if (roll === "23CS001") {
        await student.goto("/student/workflow");
        await expect(student.getByText("Final:")).toHaveCount(0);
      }
      const a = await decide(faculty, "Q1a", q1a, 4), b = await decide(faculty, "Q1b", q1b, 2);
      for (const [q, proposed, final] of [["Q1a", a, q1a], ["Q1b", b, q1b]] as const)
        lines.push(`| ${roll} | ${q} | ${proposed.marks ?? "none"} | ${final} | ${proposed.marks === null ? proposed.says : proposed.marks === final ? "as the guide" : "**differs**"} |`);
      report();
      expect(read.length).toBeGreaterThan(20);
      await faculty.getByRole("button", { name: "Publish final marks" }).click();
      await expect(faculty.getByText("Published: the student can now see final marks.")).toBeVisible();
    });
  }

  await test.step("6b. The student sees only the published result", async () => {
    await student.goto("/student/workflow");
    await expect(student.getByText("Final: 6/6")).toBeVisible();
    await expect(student.getByText(/AI-proposed marks:|evidence|23CS002/i)).toHaveCount(0);
    await shot(student, "student-result");
  });

  await test.step("7. The course plan: COs, rule, matrix, both methods", async () => {
    await faculty.goto("/faculty/course-plans");
    await faculty.getByRole("button", { name: "Create a course plan for DEMO-CN" }).click();
    for (const [form, kind, code, description] of [["Add a course outcome", "", "CO1", "Explain connection set-up"], ["Add a course outcome", "", "CO2", "Explain flow control"],
      ["Add a PO or PSO", "PO", "PO1", "Engineering knowledge"], ["Add a PO or PSO", "PSO", "PSO1", "Design networks"]]) {
      const of = faculty.getByRole("form", { name: form });
      if (kind) await of.getByLabel("Kind").selectOption(kind);
      await of.getByLabel("Code").fill(code);
      await of.getByLabel("Description").fill(description);
      await of.getByRole("button", { name: "Add" }).click();
      await expect(faculty.getByRole("listitem").filter({ hasText: description }).first()).toBeVisible();
    }
    await faculty.getByLabel("CO of Q1a in Computer Networks quiz").selectOption({ label: "CO1: Explain connection set-up" });
    await faculty.getByLabel("CO of Q1b in Computer Networks quiz").selectOption({ label: "CO2: Explain flow control" });
    for (const [label, value] of [["Target mark", "50"], ["Level 1 cut-off", "40"], ["Level 2 cut-off", "60"], ["Level 3 cut-off", "80"]]) await faculty.getByLabel(label).fill(value);
    await faculty.getByRole("button", { name: "Save rule" }).click();
    const matrix = faculty.getByRole("table", { name: "CO to PO and PSO matrix" });
    for (const [cell, strength] of [["CO1 to PO1", "3"], ["CO2 to PO1", "1"], ["CO2 to PSO1", "2"]]) await matrix.getByLabel(cell).selectOption(strength);

    // The figures printed in docs/DEMO.md, step 7.
    const co = (code: string) => faculty.getByRole("table", { name: "CO attainment: The whole plan" }).getByRole("row").filter({ has: faculty.getByRole("rowheader", { name: code }) });
    await expect(co("CO1")).toContainText("3 of 5 students");
    await expect(co("CO1")).toContainText("Level 2");
    await expect(co("CO2")).toContainText("2 of 5 students");
    await expect(co("CO2")).toContainText("Level 1");
    for (const [method, po, pso] of [[/Weighted mean/, "1.75 of 3", "1 of 3"], [/Scaled strength/, "1.1667 of 3", "0.6667 of 3"]] as const) {
      await faculty.getByRole("radio", { name: method }).check();
      await expect(faculty.getByTestId("po-PO1")).toContainText(po);
      await expect(faculty.getByTestId("po-PSO1")).toContainText(pso);
    }
    await shot(faculty, "course-plan");
    await faculty.getByRole("link", { name: "Open the printable report" }).click();
    await expect(faculty.getByRole("heading", { name: "Attainment report" })).toBeVisible();
    await shot(faculty, "report");
  });

  await test.step("Without the AI: choice questions and a sum", async () => {
    await createAssessment(faculty, "Choice paper");
    await materials(faculty, [["Question paper", file("choice", "choice_question_paper.txt")], ["Model answers", file("choice", "choice_model_answers.txt")],
      ["Marking scheme / rubric", file("choice", "choice_rubric.txt")]]);
    await addSheet(faculty, "23CS001", file("choice", "choice_answer_sheet.png"));
    await row(faculty, "23CS001").getByRole("link", { name: "Open review" }).click();
    await evaluate(faculty);
    await expect(faculty.getByText("Marks proposed by fixed rules, without the AI: 1/1")).toBeVisible();
    await faculty.getByRole("button", { name: /^Q2/ }).click();
    await expect(faculty.getByText("Marks proposed by fixed rules, without the AI: 0/1")).toBeVisible();
    await faculty.getByRole("button", { name: /^Q3/ }).click();
    await expect(faculty.getByTestId("no-ai-marks")).toContainText("the chosen option could not be read with certainty");
    await faculty.getByRole("button", { name: /^Q4/ }).click();
    await expect(faculty.getByTestId("sums-that-differ")).toContainText("1000 / 100 = 100 s");
    await shot(faculty, "choice-paper");
  });

  expect(failures, "errors of a page or the server").toEqual([]);
});
