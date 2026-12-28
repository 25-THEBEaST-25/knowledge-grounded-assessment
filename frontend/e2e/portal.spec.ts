import { expect } from "@playwright/test";
import {
  ADMIN_EMAIL, ADMIN_PASSWORD, API_URL, approvedAssessment, evaluatedSubmission, publish, reviewAll, signInFaculty, signInStudent, test, unique,
} from "./support";

const nav = (page: import("@playwright/test").Page) => page.getByRole("navigation", { name: "Main" });

test("each role sees only its own menu, with no sample data", async ({ page, browser }) => {
  await signInFaculty(page, "Dr. Portal");
  await page.goto("/faculty");
  await expect(page).toHaveURL(/\/faculty\/workflow$/);
  await expect(nav(page).getByRole("link")).toHaveText(["Assessments", "Course plans", "Single-answer check", "Account"]);
  await expect(page.getByTestId("sidebar-account")).toContainText("Dr. Portal");
  await expect(page.getByText("Dr. Rajesh Kumar")).toHaveCount(0); // the old prototype persona
  await expect(page.getByText("Demo data")).toHaveCount(0);

  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, unique("R"), "Portal Student");
  await student.goto("/student");
  await expect(nav(student).getByRole("link")).toHaveText(["Dashboard", "My results", "Account"]);
  await expect(student.getByText("No published results yet")).toBeVisible();

  const admin = await (await browser.newContext()).newPage();
  await admin.goto("/login");
  await admin.getByLabel("Email").fill(ADMIN_EMAIL);
  await admin.getByLabel("Password").fill(ADMIN_PASSWORD);
  await admin.getByRole("button", { name: "Sign in" }).click();
  await expect(admin).toHaveURL(/\/admin$/);
  await expect(nav(admin).getByRole("link")).toHaveText(["Administration", "Account"]);
});

test("the removed prototype pages are gone", async ({ page }) => {
  for (const path of ["/faculty/analytics", "/faculty/materials", "/student/learning-gaps", "/student/results"]) {
    const res = await page.goto(path);
    expect(res?.status(), path).toBe(404);
  }
});

test("the home page sends a signed-in account to its portal", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Sign in" })).toBeVisible();
  await signInFaculty(page);
  await page.goto("/");
  await expect(page).toHaveURL(/\/faculty\/workflow$/);
});

test("the student dashboard shows published results only", async ({ page, request, browser }) => {
  await signInFaculty(page);
  const roll = unique("R");
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, roll);
  const student = await (await browser.newContext()).newPage();
  await signInStudent(student, roll);
  await student.goto("/student");
  await expect(student.getByText("No published results yet")).toBeVisible(); // evaluated, not yet published

  await reviewAll(request, sid);
  await publish(request, sid);
  await student.reload();
  await expect(student.getByTestId("dashboard-results").getByRole("listitem")).toHaveCount(1);
  expect((await student.request.get(`${API_URL}/students/me/results`)).status()).toBe(200);
});

test("on a phone the menu opens as a drawer", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await ctx.newPage();
  await signInFaculty(page);
  await page.goto("/faculty/workflow");
  await expect(nav(page)).toBeHidden();
  await page.getByRole("button", { name: "Open menu" }).click();
  await expect(nav(page)).toBeVisible();
  await nav(page).getByRole("link", { name: "Account" }).click();
  await expect(page).toHaveURL(/\/account$/);
});
