import { expect, type Browser } from "@playwright/test";
import {
  ACCOUNT_PASSWORD, alerts, API_URL, approvedAssessment, csrf, evaluatedSubmission, publish, reviewAll, reviewUrl,
  signInFaculty, signInStudent, test, unique,
} from "./support";

/** A student signed in in a browser of their own. */
async function studentPage(browser: Browser, roll: string) {
  const page = await (await browser.newContext()).newPage();
  await signInStudent(page, roll);
  await page.goto("/student/workflow");
  return page;
}

test("the faculty pages need a faculty account", async ({ page, request, browser }) => {
  await signInFaculty(page);
  const { title } = await approvedAssessment(request);

  const stranger = await (await browser.newContext()).newPage(); // nobody signed in
  await stranger.goto("/faculty/workflow");
  await expect(stranger.getByTestId("signed-out")).toBeVisible();
  await expect(alerts(stranger).filter({ hasText: "Not signed in" }).first()).toBeVisible();
  await expect(stranger.getByRole("link", { name: title })).toHaveCount(0);
  await expect(stranger.getByLabel("Faculty API key")).toHaveCount(0); // no key to enter any more

  const student = await studentPage(browser, unique("R"));
  await student.goto("/faculty/workflow");
  await expect(student.getByRole("link", { name: title })).toHaveCount(0);
  await expect(alerts(student).first()).toBeVisible();

  await page.goto("/faculty/workflow");
  await expect(page.getByTestId("signed-in-as")).toContainText("Dr. E2E");
  await expect(page.getByRole("link", { name: title })).toBeVisible();
  await page.reload(); // the session is remembered by the browser's cookie
  await expect(page.getByRole("link", { name: title })).toBeVisible();
});

test("a faculty account does not open the student page", async ({ page }) => {
  await signInFaculty(page);
  await page.goto("/student/workflow");
  await expect(alerts(page).filter({ hasText: "This page is for student accounts" })).toBeVisible();
  await expect(page.getByText("No published results yet")).toHaveCount(0);
});

test("the API refuses students and old keys on every faculty workflow endpoint", async ({ page, request, browser }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  const student = await studentPage(browser, unique("R"));
  const asStudent = student.request;
  const studentCsrf = await csrf(asStudent);
  const reads = ["/assessments", `/assessments/${id}`, `/assessments/${id}/dashboard`, `/assessments/${id}/audit`,
    `/submissions/${sid}`, `/submissions/${sid}/page/1`];
  const writes = [`/submissions/${sid}/process`, `/submissions/${sid}/confirm-ocr`, `/submissions/${sid}/evaluate`,
    `/submissions/${sid}/publish`, `/assessments/${id}/approve`];
  for (const path of reads) expect((await asStudent.get(`${API_URL}${path}`)).status(), path).toBe(403);
  for (const path of writes) {
    expect((await asStudent.post(`${API_URL}${path}`, { headers: studentCsrf })).status(), path).toBe(403);
  }
  const nobody = (await browser.newContext()).request;
  const oldKey = { Authorization: "Bearer ef-Zk4TnW8bLs2QxV7cRj9HmYd3PgU6aKe", "X-Student-Roll": "R001" };
  for (const path of reads) {
    const res = await nobody.get(`${API_URL}${path}`, { headers: oldKey });
    expect(res.status(), path).toBe(401);
    expect((await res.json()).detail).toContain("no longer accepted");
  }
  for (const path of writes) expect((await nobody.post(`${API_URL}${path}`, { headers: oldKey })).status(), path).toBe(401);
});

test("signing in again clears the earlier authorisation error", async ({ page, request }) => {
  const email = await signInFaculty(page);
  const { id, title } = await approvedAssessment(request);
  await request.post(`${API_URL}/auth/logout`, { headers: await csrf(request) });
  await page.goto(`/faculty/workflow/${id}`);
  await expect(alerts(page).filter({ hasText: "Not signed in" }).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: title })).toHaveCount(0);

  await page.goto("/login");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(ACCOUNT_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/faculty\/workflow$/);
  await page.goto(`/faculty/workflow/${id}`);
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  await expect(alerts(page)).toHaveCount(0);
});

test("the review page reports a failed load instead of loading forever", async ({ page, request, browser }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  const other = await (await browser.newContext()).newPage();
  await signInFaculty(other, "Dr. Other"); // a faculty account that is not a member
  await other.goto(reviewUrl(id, sid));
  await expect(alerts(other).first()).toBeVisible();
  await expect(other.getByText("Loading submission…")).toHaveCount(0);
  await expect(other.getByLabel("Student answer text")).toHaveCount(0);

  await page.goto(reviewUrl(id, sid));
  await expect(page.getByLabel("Student answer text")).toBeVisible();
  await expect(alerts(page)).toHaveCount(0);
});

test("a student sees only published results, and only for their own roll number", async ({ page, request, browser }) => {
  await signInFaculty(page);
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(request, id, roll);

  const student = await studentPage(browser, roll);
  await expect(student.getByTestId("signed-in-as")).toContainText(roll);
  await expect(student.getByText("No published results yet")).toBeVisible(); // evaluated, not reviewed

  await reviewAll(request, sid);
  await student.reload();
  await expect(student.getByText("No published results yet")).toBeVisible(); // final, not published
  await expect(student.getByText(title)).toHaveCount(0);

  await publish(request, sid);
  await student.reload();
  await expect(student.getByText(title)).toBeVisible();
  await expect(student.getByText("Final: 6/6")).toBeVisible();

  const someoneElse = await studentPage(browser, unique("OTHER"));
  await expect(someoneElse.getByText("No published results yet")).toBeVisible();
  await expect(someoneElse.getByText(title)).toHaveCount(0);
});

test("when the session ends, the student's marks leave the screen", async ({ page, request, browser }) => {
  await signInFaculty(page);
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(request, id, roll);
  await reviewAll(request, sid);
  await publish(request, sid);
  const student = await studentPage(browser, roll);
  await expect(student.getByText(title)).toBeVisible();

  // Signed out elsewhere (another tab, or the session expired): the next load shows nothing of theirs.
  await student.request.post(`${API_URL}/auth/logout`, { headers: await csrf(student.request) });
  await student.reload();
  await expect(student.getByTestId("signed-out")).toBeVisible();
  await expect(student.getByText(title)).toHaveCount(0);
});

test("two published results with the same assessment title are both shown", async ({ page, request, browser }) => {
  await signInFaculty(page);
  const roll = unique("R");
  const title = unique("Same title");
  for (let i = 0; i < 2; i++) {
    const { id } = await approvedAssessment(request, title);
    const sid = await evaluatedSubmission(request, id, roll);
    await reviewAll(request, sid);
    await publish(request, sid);
  }
  const student = await studentPage(browser, roll);
  await expect(student.getByText(title)).toHaveCount(2);
  const someoneElse = await studentPage(browser, unique("OTHER"));
  await expect(someoneElse.getByText("No published results yet")).toBeVisible();
  await expect(someoneElse.getByText(title)).toHaveCount(0);
});
