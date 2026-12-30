import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Browser, type Page } from "@playwright/test";

/** docs/DEMO.md through the pages only, as the presenter does it: first what is prepared the day before, then the 11 steps in front of the
 * audience, then the paper without the AI. The marks are those of the guide, whatever the AI proposes; what it proposed, and how long the
 * computer took for each step, is written to rehearsal-results/report.md. */
const DIR = process.env.REHEARSAL_DIR!;
const PASSWORD = process.env.REHEARSAL_PASSWORD!;
const WITH_AI = Boolean(process.env.GEMINI_API_KEY);
const file = (...names: string[]) => join(DIR, "files", ...names);

/** Final marks of Q1(a) and Q1(b), as in docs/DEMO.md and FINAL_MARKS of demo_seed.py. */
const MARKS: Record<string, [number, number]> = { "23CS001": [4, 2], "23CS002": [3, 0], "23CS003": [4, 0], "23CS004": [0, 0], "23CS005": [0, 2] };
const PREPARED = Object.keys(MARKS).filter((roll) => roll !== "23CS001"); // the last sheet is the student's own, in front of the audience
const lines: string[] = [], times: string[] = [];
let index = "";

let shots = 0;
async function shot(page: Page, name: string) {
  mkdirSync(join(DIR, "screenshots"), { recursive: true });
  await page.evaluate(() => window.scrollTo(0, 0)); // else the menu is in the middle of the picture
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

async function openReview(page: Page, roll: string) {
  await row(page, roll).getByRole("link", { name: "Open review" }).click();
  await expect(page.getByLabel("Student answer text")).not.toHaveValue("");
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

/** Decides both answers of the sheet that is open with the marks of the guide, and publishes. */
async function decideAndPublish(page: Page, roll: string) {
  const [q1a, q1b] = MARKS[roll];
  const a = await decide(page, "Q1a", q1a, 4), b = await decide(page, "Q1b", q1b, 2);
  for (const [q, proposed, final] of [["Q1a", a, q1a], ["Q1b", b, q1b]] as const)
    lines.push(`| ${roll} | ${q} | ${proposed.marks ?? "none"} | ${final} | ${proposed.marks === null ? proposed.says : proposed.marks === final ? "as the guide" : "**differs**"} |`);
  report();
  await page.getByRole("button", { name: "Publish final marks" }).click();
  await expect(page.getByText("Published: the student can now see final marks.")).toBeVisible();
}

/** The figures printed in docs/DEMO.md: students who reach the target and level of CO1 and CO2, then PO1 and PSO1 by each method. */
async function figures(page: Page, co1: [string, number], co2: [string, number], weighted: [string, string], scaled: [string, string]) {
  const table = page.getByRole("table", { name: "CO attainment: The whole plan" });
  for (const [code, [students, level]] of [["CO1", co1], ["CO2", co2]] as const) {
    const of = table.getByRole("row").filter({ has: page.getByRole("rowheader", { name: code }) });
    await expect(of).toContainText(`${students} students`);
    await expect(of).toContainText(`Level ${level}`);
  }
  for (const [method, [po, pso]] of [[/Weighted mean/, weighted], [/Scaled strength/, scaled]] as const) {
    await page.getByRole("radio", { name: method }).check();
    await expect(page.getByTestId("po-PO1")).toContainText(`${po} of 3`);
    await expect(page.getByTestId("po-PSO1")).toContainText(`${pso} of 3`);
  }
}

/** One step in front of the audience, with the time it took. */
async function live(name: string, step: () => Promise<void>) {
  await test.step(name, async () => {
    const start = Date.now();
    await step();
    times.push(`| ${name} | ${((Date.now() - start) / 1000).toFixed(1)} |`);
    report();
  });
}

/** After each sheet, so that a rehearsal that stops leaves what it has. */
function report() {
  writeFileSync(join(DIR, "report.md"), `# Rehearsal of ${new Date().toISOString().slice(0, 16)} UTC\n\nOCR: PaddleOCR, on printed text. AI: ${
    WITH_AI ? `Gemini, ${process.env.GEMINI_MODEL || "the default model"}` : "none: GEMINI_API_KEY was not set"}. Made-up answers only.\n\n`
    + `Index of approved material when Quiz 1 was approved: ${index}\n\n`
    + `| Sheet | Question | Proposed | Guide | |\n| --- | --- | --- | --- | --- |\n${lines.join("\n")}\n\n`
    + `How long the computer took, without anybody speaking:\n\n| Step | Seconds |\n| --- | --- |\n${times.join("\n")}\n`);
}

test("the demonstration: what is prepared, the 11 steps, and the paper without the AI", async ({ browser }) => {
  const admin = await newPerson(browser), faculty = await newPerson(browser), student = await newPerson(browser);
  const failures: string[] = [];
  for (const page of [admin, faculty, student]) {
    page.on("pageerror", (error) => failures.push(`${page.url()}: ${error.message}`));
    page.on("response", (r) => { if (r.status() >= 500) failures.push(`${r.status()} ${r.url()}`); });
  }
  const invite = async (role: string, email: string) => {
    await admin.getByLabel("Invitation role").selectOption(role);
    await admin.getByLabel("Invitation email").fill(email);
    await admin.getByRole("button", { name: "Create invitation" }).click();
    return (await admin.getByTestId("code-link").textContent()) ?? "";
  };
  const material: [string, string][] = [["Question paper", file("demo_question_paper.txt")], ["Model answers", file("demo_model_answers.txt")],
    ["Marking scheme / rubric", file("demo_rubric.txt")], ["Reference notes (optional)", file("demo_reference_notes.txt")]];

  await test.step("Before: the faculty account", async () => {
    await admin.goto("/login");
    await admin.getByLabel("Email", { exact: true }).fill("admin@demo.example");
    await admin.getByLabel("Password", { exact: true }).fill(PASSWORD);
    await admin.getByRole("button", { name: "Sign in" }).click();
    await register(faculty, await invite("faculty", "faculty@demo.example"), "faculty@demo.example", "Dr. Demo");
    await expect(faculty).toHaveURL(/\/faculty\/workflow$/);
  });

  await test.step("Before: Quiz 1 with its materials", async () => {
    await createAssessment(faculty, "Quiz 1");
    await materials(faculty, material);
    index = (await faculty.getByText(/Approved \d+ item\(s\)/).textContent()) ?? "";
  });
  const assessment = faculty.url();

  await test.step("Before: four printed sheets are read", async () => {
    for (const roll of PREPARED) await addSheet(faculty, roll, file("class", `${roll}.png`));
    await expect(faculty.getByText("No evaluation results yet.")).toBeVisible(); // nothing is marked before a person confirmed the text
  });
  for (const roll of PREPARED) {
    await test.step(`Before: ${roll} is evaluated, decided and published`, async () => {
      await faculty.goto(assessment);
      await openReview(faculty, roll);
      await evaluate(faculty);
      if (roll === "23CS005") await expect(faculty.getByText("looks like an attempt to instruct the AI")).toBeVisible();
      await shot(faculty, `prepared-${roll}`);
      await decideAndPublish(faculty, roll);
    });
  }

  await test.step("Before: the course plan, with the figures of four students", async () => {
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
    await faculty.getByLabel("CO of Q1a in Quiz 1").selectOption({ label: "CO1: Explain connection set-up" });
    await faculty.getByLabel("CO of Q1b in Quiz 1").selectOption({ label: "CO2: Explain flow control" });
    for (const [label, value] of [["Target mark", "50"], ["Level 1 cut-off", "40"], ["Level 2 cut-off", "60"], ["Level 3 cut-off", "80"]]) await faculty.getByLabel(label).fill(value);
    await faculty.getByRole("button", { name: "Save rule" }).click();
    const matrix = faculty.getByRole("table", { name: "CO to PO and PSO matrix" });
    for (const [cell, strength] of [["CO1 to PO1", "3"], ["CO2 to PO1", "1"], ["CO2 to PSO1", "2"]]) await matrix.getByLabel(cell).selectOption(strength);
    await figures(faculty, ["2 of 4", 1], ["1 of 4", 0], ["0.75", "0"], ["0.5", "0"]);
    await shot(faculty, "prepared-course-plan");
  });
  const plan = faculty.url();

  await live("1. The admin invites a colleague", async () => {
    await admin.goto("/admin");
    expect(await invite("faculty", "colleague@demo.example")).toMatch(/\/register#code=/);
    // The picture is taken after a reload: without the code, which is shown once.
    await admin.reload();
    await expect(admin.getByText("colleague@demo.example")).toBeVisible();
    await shot(admin, "admin");
  });

  await live("2. A new assessment with approved material", async () => {
    await createAssessment(faculty, "Quiz 2");
    await materials(faculty, material);
    await shot(faculty, "materials-approved");
  });

  await live("3. The student gets the assessment", async () => {
    await faculty.goto(assessment);
    const card = faculty.getByTestId("students-card");
    await card.getByLabel(/Show students the approved questions/).check();
    await card.getByLabel(/Let students upload/).check();
    await card.getByRole("button", { name: "Save student settings" }).click();
    await expect(card.getByTestId("uploads-state")).toContainText("Open");
    await card.getByLabel("Roll numbers to add").fill("23CS001, Made Up 1");
    await card.getByRole("button", { name: "Add", exact: true }).click();
    await card.getByRole("button", { name: "Invite 23CS001" }).click();
    await register(student, (await card.getByTestId("code-link").textContent()) ?? "", "student@demo.example", "Made Up 1");
    await expect(student).toHaveURL(/\/student$/);
    await student.getByTestId("my-assessments").getByRole("link", { name: "Quiz 1" }).click();
    await expect(student.getByTestId("questions")).toContainText("three-way handshake");
    await shot(student, "student-assessment");
  });

  await live("4. The student hands in the sheet", async () => {
    await student.getByLabel("Answer sheet file").setInputFiles(file("class", "23CS001.png"));
    await student.getByRole("button", { name: "Submit answer sheet" }).click();
    await expect(student.getByRole("status")).toContainText("was received");
    await shot(student, "student-submitted");
  });

  await live("5. OCR has read the sheet", async () => {
    await expect(async () => { // the page is loaded again until the real OCR engine has finished
      await faculty.goto(assessment);
      await expect(row(faculty, "23CS001")).toContainText("NEEDS_REVIEW", { timeout: 3_000 });
    }).toPass({ timeout: 240_000 });
    await openReview(faculty, "23CS001");
    expect(await faculty.getByLabel("Student answer text").inputValue()).toMatch(/SYN-ACK/);
    await shot(faculty, "text-that-was-read");
  });

  await live("6 to 8. LangGraph, sources and evidence", async () => {
    await evaluate(faculty);
    const history = faculty.getByTestId("evaluation-history");
    await history.getByText(/^Evaluation runs/).click();
    await history.getByText(/^Steps of this run/).first().click();
    await expect(history.getByRole("list").last()).toContainText(/./);
    await shot(faculty, "proposal-and-steps");
    await student.goto("/student/workflow"); // the student sees no marks, and nothing says that any exist
    await expect(student.getByText("Final:")).toHaveCount(0);
  });

  await live("9. Faculty decide and publish", async () => {
    await decideAndPublish(faculty, "23CS001");
    await student.goto("/student/workflow");
    await expect(student.getByText("Final: 6/6")).toBeVisible();
    await expect(student.getByText(/AI-proposed marks:|evidence|23CS002/i)).toHaveCount(0);
    await shot(student, "student-result");
  });

  await live("10. CO, PO and PSO attainment have changed", async () => {
    await faculty.goto(plan);
    await figures(faculty, ["3 of 5", 2], ["2 of 5", 1], ["1.75", "1"], ["1.1667", "0.6667"]);
    await shot(faculty, "course-plan");
  });

  await live("11. The reports", async () => {
    for (const [name, inside] of [["CO attainment", /"Whole plan","CO1","Explain connection set-up","Calculated",2,3,5,60\.0/], ["PO and PSO attainment", /"PO1","Engineering knowledge"/],
      ["Student performance", /"23CS001"/]] as const) {
      const [saved] = await Promise.all([faculty.waitForEvent("download"), faculty.getByRole("button", { name: `Download ${name}`, exact: true }).click()]);
      const path = join(DIR, "reports", saved.suggestedFilename());
      await saved.saveAs(path);
      expect(readFileSync(path, "utf8")).toMatch(inside);
    }
    await faculty.getByRole("link", { name: "Open the printable report" }).click();
    await expect(faculty.getByRole("heading", { name: "Attainment report" })).toBeVisible();
    await expect(faculty.getByText("1.1667").first()).toBeVisible(); // the figures, not only the page around them
    await shot(faculty, "report");
    await faculty.pdf({ path: join(DIR, "reports", "attainment-report.pdf"), format: "A4", printBackground: true });
  });

  await live("Without the AI: choice questions and a sum", async () => {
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
