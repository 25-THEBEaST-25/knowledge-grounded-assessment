import { expect, type Browser, type Page } from "@playwright/test";
import {
  alerts, API_URL, approvedAssessment, csrf, evaluatedSubmission, getSubmission, publish, reviewAll, signInFaculty, signInStudent, STUB_CORS, test,
  unique,
} from "./support";

const progress = (page: Page) => page.getByRole("region", { name: "My progress" });
/** One entry per published assessment; the questions inside each are lists of their own. */
const entries = (page: Page) => progress(page).getByTestId("progress-assessment");

test("a student sees the percentage of each published result in date order, and how each question went", async ({ page, request, browser }) => {
  await signInFaculty(page, "Dr. Progress");
  const roll = unique("R");
  // Created first, answered last: the order is that of the answer sheets.
  const later = await approvedAssessment(request, unique("Later quiz"));
  const earlier = await approvedAssessment(request, unique("Earlier quiz"));
  const first = await evaluatedSubmission(request, earlier.id, roll);
  const second = await evaluatedSubmission(request, later.id, roll);
  await reviewAll(request, first);
  await publish(request, first);
  await reviewAll(request, second);
  const [q1a] = (await getSubmission(request, second)).responses;
  const changed = await request.post(`${API_URL}/responses/${q1a.id}/review`, {
    headers: await csrf(request), data: { action: "MODIFY", final_marks: 3, comment: "Sequence numbers not mentioned" },
  });
  expect(changed.status(), await changed.text()).toBe(200);
  await publish(request, second);

  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  await student.goto("/student");
  await expect(entries(student)).toHaveCount(2);
  await expect(entries(student).nth(0)).toContainText(earlier.title);
  await expect(entries(student).nth(0)).toContainText("6 of 6 marks");
  await expect(entries(student).nth(0)).toContainText("100%");
  await expect(entries(student).nth(1)).toContainText(later.title);
  await expect(entries(student).nth(1)).toContainText("5 of 6 marks");
  await expect(entries(student).nth(1)).toContainText("83.3%");

  const questions = entries(student).nth(1).getByRole("listitem");
  await expect(questions).toHaveCount(0); // closed: only the assessments are listed
  await entries(student).nth(1).getByText(later.title).click();
  await expect(questions).toHaveCount(2);
  await expect(questions.nth(0)).toContainText("Q1a");
  await expect(questions.nth(0)).toContainText("Explain the TCP three-way handshake.");
  await expect(questions.nth(0)).toContainText("3 of 4 marks");
  await expect(questions.nth(0)).toContainText("75%");
  await expect(questions.nth(1)).toContainText("2 of 2 marks");
  await expect(questions.nth(1)).toContainText("100%");
});

/** A signed-in student in a browser of their own, with one published result. */
async function studentWithResult(page: Page, browser: Browser) {
  await signInFaculty(page, "Dr. Progress");
  const quiz = await approvedAssessment(page.request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(page.request, quiz.id, roll);
  await reviewAll(page.request, sid);
  await publish(page.request, sid);
  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  return { ...quiz, sid, student };
}

test("if progress cannot be loaded the rest of the dashboard still works, and it can be tried again", async ({ page, browser }) => {
  const { student, title } = await studentWithResult(page, browser);
  await student.route("**/students/me/progress", (route) =>
    route.fulfill({ status: 500, headers: STUB_CORS, json: { detail: "Internal server error" } }), { times: 1 });
  await student.goto("/student");
  await expect(progress(student).getByRole("alert")).toContainText("Your progress could not be loaded");
  await expect(alerts(student)).toHaveCount(1);
  await expect(student.getByTestId("dashboard-results")).toContainText(title);
  await expect(student.getByTestId("dashboard-results")).toContainText("6/6");
  await expect(student.getByTestId("my-assessments").getByRole("link", { name: title })).toBeVisible();

  await progress(student).getByRole("button", { name: "Try again" }).focus();
  await student.keyboard.press("Enter");
  await expect(entries(student)).toHaveCount(1);
  await expect(alerts(student)).toHaveCount(0);
  await expect(progress(student)).toBeFocused(); // the button is gone: the keyboard stays where it was
});

test("without a published result there is a neutral sentence, whatever is still being marked", async ({ page, browser }) => {
  await signInFaculty(page, "Dr. Progress");
  const roll = unique("R");
  await reviewAll(page.request, await evaluatedSubmission(page.request, (await approvedAssessment(page.request)).id, roll));
  const texts: string[] = [];
  for (const [who, name] of [[roll, "Marked Student"], [unique("R"), "New Student"]]) {
    const student = await (await browser.newContext()).newPage();
    await signInStudent(student, who, name);
    await student.goto("/student");
    await expect(progress(student)).toContainText("Percentages appear here when the result of your current answer sheet is published.");
    await expect(entries(student)).toHaveCount(0);
    texts.push(await progress(student).innerText());
  }
  expect(texts[0]).toBe(texts[1]); // marked but unpublished reads exactly like nothing at all
});

test("a single result is open from the start, and reads as a list of names, marks and percentages", async ({ page, browser }) => {
  const { student, title } = await studentWithResult(page, browser);
  await student.goto("/student");
  await expect(entries(student).getByRole("listitem")).toHaveCount(2);
  await expect(progress(student)).toMatchAriaSnapshot(`
    - heading "My progress" [level=2]
    - list:
      - listitem:
        - group:
          - text: /${title} Computer Networks · uploaded .+ 100% 6 of 6 marks/
          - list:
            - listitem: /Q1a Explain the TCP three-way handshake\\. .*100% 4 of 4 marks/
            - listitem: /Q1b State the purpose of the sliding window\\. .*100% 2 of 2 marks/
  `);
});

test("an unpublished result disappears, and another student's results never appear", async ({ page, browser }) => {
  const { student, title, sid } = await studentWithResult(page, browser);
  // Another student of the same faculty member, with a published result in an assessment of their own.
  const other = await approvedAssessment(page.request, unique("Other quiz"));
  const roll = unique("R");
  const theirs = await evaluatedSubmission(page.request, other.id, roll);
  await reviewAll(page.request, theirs);
  await publish(page.request, theirs);
  const classmate = await (await browser.newContext()).newPage();
  await signInStudent(classmate, roll, "Classmate");

  await student.goto("/student");
  await expect(entries(student)).toHaveCount(1);
  await expect(entries(student)).toContainText(title);
  await expect(student.getByText(other.title)).toHaveCount(0);
  await classmate.goto("/student");
  await expect(entries(classmate)).toHaveCount(1);
  await expect(entries(classmate)).toContainText(other.title);
  await expect(classmate.getByText(title)).toHaveCount(0);

  const withdrawn = await page.request.post(`${API_URL}/submissions/${sid}/unpublish`, {
    headers: await csrf(page.request), data: { reason: "Q1a was marked against the wrong rubric line", message: "Your marks are being checked again." },
  });
  expect(withdrawn.status(), await withdrawn.text()).toBe(200);
  await student.reload();
  await expect(progress(student)).toContainText("Percentages appear here when the result of your current answer sheet is published.");
  await expect(entries(student)).toHaveCount(0);
  await expect(progress(student)).not.toContainText(title);
  await classmate.reload();
  await expect(entries(classmate)).toHaveCount(1);
});

/** What GET /students/me/progress answers for a long course, with the values that have no percentage. */
const manyResults = Array.from({ length: 14 }, (_, i) => ({
  assessment_id: `00000000-0000-4000-8000-0000000000${String(i).padStart(2, "0")}`,
  assessment: i === 3 ? "Internal assessment on transport protocols, congestion control and routing" : `Quiz ${i + 1}`,
  subject: i % 2 ? "Operating Systems" : "Computer Networks",
  submitted_at: `2026-${String(1 + Math.floor(i / 2)).padStart(2, "0")}-${i % 2 ? "20" : "05"}T10:00:00+00:00`,
  ...(i === 5 ? { final_total: null, max_total: 6, percent: null } : { final_total: i, max_total: 14, percent: Math.round((i / 14) * 1e6) / 1e4 }),
  questions: [
    { question: "Q1a", question_text: "Explain, with a labelled sequence of messages, how two hosts open and close a TCP connection.", final_marks: 3, max_marks: 4, percent: 75 },
    { question: "Q1b", question_text: "State the purpose of the sliding window.", final_marks: 0, max_marks: 2, percent: 0 },
    { question: "Q2", question_text: "Name one routing protocol.", final_marks: null, max_marks: 0, percent: null },
  ],
}));

test("many results fit a phone, open with the keyboard, and are told apart by words, not by colour", async ({ browser }) => {
  const student = await (await browser.newContext({ viewport: { width: 390, height: 844 } })).newPage();
  await signInStudent(student, unique("R"));
  await student.route("**/students/me/progress", (route) => route.fulfill({ headers: STUB_CORS, json: { results: manyResults } }));
  await student.goto("/student");
  await expect(entries(student)).toHaveCount(14);
  await expect(entries(student).nth(0)).toContainText("0%");
  await expect(entries(student).nth(0)).toContainText("0 of 14 marks");
  await expect(entries(student).nth(5)).toContainText("No percentage");
  await expect(entries(student).nth(5)).toContainText("No marks recorded");
  await expect(entries(student).nth(13)).toContainText("92.9%");

  // Closed until asked for; then the keyboard alone opens and closes one, and the next Tab goes to the next one.
  const third = entries(student).nth(2);
  await expect(third.getByRole("listitem")).toHaveCount(0);
  await entries(student).nth(1).locator("summary").focus();
  await student.keyboard.press("Tab");
  await expect(third.locator("summary")).toBeFocused();
  await student.keyboard.press("Enter");
  await expect(third.getByRole("listitem")).toHaveCount(3);
  await expect(third.getByRole("listitem").nth(1)).toContainText("0 of 2 marks");
  await expect(third.getByRole("listitem").nth(2)).toContainText("No percentage");
  await student.keyboard.press("Space");
  await expect(third.getByRole("listitem")).toHaveCount(0);

  // A bar is as long as its percentage, has one colour whatever that is, and is missing where there is none.
  const fills = entries(student).locator("summary [aria-hidden] > span");
  await expect(fills).toHaveCount(13);
  expect(new Set(await fills.evaluateAll((all) => all.map((e) => getComputedStyle(e).backgroundColor))).size).toBe(1);
  const share = await fills.last().evaluate((e) => e.getBoundingClientRect().width / e.parentElement!.getBoundingClientRect().width);
  expect(share).toBeCloseTo(0.929, 2);

  const overflow = await student.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBe(0);

  // On a wide screen the percentages stand in one column, also where there is no bar before them.
  await student.setViewportSize({ width: 1280, height: 900 });
  const right = async (text: string) => {
    const box = await entries(student).locator("summary").getByText(text, { exact: true }).boundingBox();
    return Math.round(box!.x + box!.width);
  };
  expect(await right("No percentage")).toBe(await right("92.9%"));
});
