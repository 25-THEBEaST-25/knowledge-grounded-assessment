import { expect, test } from "@playwright/test";
import {
  alerts, API_URL, approvedAssessment, connectFaculty, connectStudent, evaluatedSubmission, FACULTY_KEY, publish,
  reviewAll, reviewUrl, STUDENT_KEY, unique,
} from "./support";

test("faculty must connect with the faculty key", async ({ page, request }) => {
  const { title } = await approvedAssessment(request);
  await page.goto("/faculty/workflow");
  await expect(alerts(page)).toContainText("Not authorised");
  await expect(page.getByRole("link", { name: title })).toHaveCount(0);

  await connectFaculty(page, "wrong-key");
  await expect(page.getByText("Not authorised").first()).toBeVisible();

  await connectFaculty(page, STUDENT_KEY); // the student role must not open the faculty portal
  await expect(page.getByText("Not authorised").first()).toBeVisible();
  await expect(page.getByRole("link", { name: title })).toHaveCount(0);

  await connectFaculty(page);
  await expect(page.getByText("Connected ✓")).toBeVisible();
  await expect(page.getByRole("link", { name: title })).toBeVisible();
  await expect(alerts(page)).toHaveCount(0);

  await page.reload(); // the connection is remembered in this browser
  await expect(page.getByRole("link", { name: title })).toBeVisible();
});

test("the faculty key does not open the student page", async ({ page }) => {
  await page.goto("/student/workflow");
  await connectStudent(page, "R001", FACULTY_KEY);
  await expect(page.getByText("Not authorised").first()).toBeVisible();
});

test("the API refuses the student key on every faculty workflow endpoint", async ({ request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  const headers = { Authorization: `Bearer ${STUDENT_KEY}`, "X-Student-Roll": "R001" };
  for (const path of ["/assessments", `/assessments/${id}`, `/assessments/${id}/dashboard`, `/assessments/${id}/audit`,
    `/submissions/${sid}`, `/submissions/${sid}/page/1`]) {
    expect((await request.get(`${API_URL}${path}`, { headers })).status(), path).toBe(401);
  }
  for (const path of [`/submissions/${sid}/process`, `/submissions/${sid}/confirm-ocr`, `/submissions/${sid}/evaluate`,
    `/submissions/${sid}/publish`, `/assessments/${id}/approve`]) {
    expect((await request.post(`${API_URL}${path}`, { headers })).status(), path).toBe(401);
  }
});

test("connecting on the assessment page clears the earlier authorisation error", async ({ page, request }) => {
  const { id, title } = await approvedAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  await expect(page.getByText("Not authorised")).toBeVisible();
  await connectFaculty(page);
  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  await expect(page.getByText("Not authorised")).toHaveCount(0);
});

test("the review page reports a failed load instead of loading forever", async ({ page, request }) => {
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  await page.goto(reviewUrl(id, sid));
  await expect(alerts(page)).toContainText("Not authorised");
  await expect(page.getByText("Loading submission…")).toHaveCount(0);
  await connectFaculty(page);
  await expect(page.getByLabel("Student answer text")).toBeVisible();
  await expect(alerts(page)).toHaveCount(0);
});

test("a student sees only published results, and only for their own roll number", async ({ page, request }) => {
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(request, id, roll);

  await page.goto("/student/workflow");
  await connectStudent(page, roll);
  await expect(page.getByText("Connected ✓")).toBeVisible();
  await expect(page.getByText("No published results yet")).toBeVisible(); // evaluated, not reviewed

  await reviewAll(request, sid);
  await page.reload();
  await expect(page.getByText("No published results yet")).toBeVisible(); // final, not published
  await expect(page.getByText(title)).toHaveCount(0);

  await publish(request, sid);
  await page.reload();
  await expect(page.getByText(title)).toBeVisible();
  await expect(page.getByText("Final: 6/6")).toBeVisible();

  await connectStudent(page, unique("OTHER"));
  await expect(page.getByText("No published results yet")).toBeVisible();
  await expect(page.getByText(title)).toHaveCount(0);
});

test("a refused reconnection removes the previous student's marks from the screen", async ({ page, request }) => {
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(request, id, roll);
  await reviewAll(request, sid);
  await publish(request, sid);
  await page.goto("/student/workflow");
  await connectStudent(page, roll);
  await expect(page.getByText(title)).toBeVisible();

  await connectStudent(page, unique("OTHER"), "wrong-key");
  await expect(page.getByText("Not authorised").first()).toBeVisible();
  await expect(page.getByText(title)).toHaveCount(0);
});

test("two published results with the same assessment title are both shown", async ({ page, request }) => {
  const roll = unique("R");
  const title = unique("Same title");
  for (let i = 0; i < 2; i++) {
    const { id } = await approvedAssessment(request, title);
    const sid = await evaluatedSubmission(request, id, roll);
    await reviewAll(request, sid);
    await publish(request, sid);
  }
  await page.goto("/student/workflow");
  await connectStudent(page, roll);
  await expect(page.getByText(title)).toHaveCount(2);
  await connectStudent(page, unique("OTHER"));
  await expect(page.getByText("No published results yet")).toBeVisible();
  await expect(page.getByText(title)).toHaveCount(0);
});
