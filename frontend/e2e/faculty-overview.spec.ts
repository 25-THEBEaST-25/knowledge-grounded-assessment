import { expect, type Page, type Route } from "@playwright/test";
import {
  alerts, API_URL, approvedAssessment, csrf, evaluatedSubmission, extractedSubmission, getSubmission, publish, reviewAll,
  signInFaculty, signInStudent, STUB_CORS, test, unique,
} from "./support";

/** The card with this label must show exactly this value. */
async function shows(page: Page, label: string, value: string) {
  const card = page.getByRole("region", { name: "Your numbers" }).getByText(label, { exact: true }).locator("..");
  await expect(card.getByText(value, { exact: true })).toBeVisible();
  return card;
}

test("the cards count what is there, and are right after publishing and coming back", async ({ page, request }) => {
  await signInFaculty(page);
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  await reviewAll(request, await evaluatedSubmission(request, id, roll)); // 6/6, only the publishing is left
  await evaluatedSubmission(request, id, unique("R")); // to be reviewed
  await extractedSubmission(request, id, unique("R")); // its text is to be confirmed

  await page.goto("/faculty/workflow");
  await shows(page, "Assessments", "1");
  const waiting = await shows(page, "Answer sheets waiting", "3");
  await expect(waiting).toContainText("Includes sheets that only need publishing: 1.");

  await page.getByRole("link", { name: title }).click();
  await page.getByRole("listitem").filter({ hasText: roll }).getByRole("link", { name: "Open review" }).click();
  await page.getByRole("button", { name: "Publish final marks" }).click();
  await expect(page.getByTestId("published-lock")).toBeVisible();
  await page.goBack();
  await page.getByRole("link", { name: "← All assessments" }).click();

  await shows(page, "Published results", "1");
  await shows(page, "Average of published results", "100%");
  await shows(page, "Answer sheets waiting", "2");
  await expect(waiting).toContainText("Includes sheets that only need publishing: 0.");
});

test("with nothing published the cards say so, not 0 or an empty percentage", async ({ page }) => {
  await signInFaculty(page);
  await page.goto("/faculty/workflow");
  await shows(page, "Assessments", "0");
  await shows(page, "Answer sheets waiting", "0");
  await shows(page, "Published results", "None yet");
  await shows(page, "Average of published results", "No results to average yet");
  await expect(page.getByRole("region", { name: "Your numbers" })).not.toContainText("%");
});

for (const [failure, fail] of [
  ["a server error", (route: Route) => route.fulfill({ status: 500, headers: STUB_CORS, json: { detail: "Internal server error" } })],
  ["no answer at all", (route: Route) => route.abort()],
] as const) {
  test(`without the overview the page still works, and it can be tried again (${failure})`, async ({ page }) => {
    await signInFaculty(page);
    await page.route("**/faculty/overview", fail);
    await page.goto("/faculty/workflow");
    const numbers = page.getByRole("region", { name: "Your numbers" });
    await expect(numbers).toContainText("These numbers could not be loaded. The rest of the page does not need them.");
    await expect(numbers.getByText("Assessments", { exact: true })).toHaveCount(0); // no cards with made-up values
    await expect(alerts(page)).toHaveCount(0);

    const title = unique("Still works");
    await page.getByLabel("Subject code").fill("CN301");
    await page.getByLabel("Subject name").fill("Computer Networks");
    await page.getByLabel("Assessment title").fill(title);
    await page.getByRole("button", { name: "Create" }).click();
    await expect(page.getByRole("link", { name: title })).toBeVisible();

    await page.unroute("**/faculty/overview");
    await numbers.getByRole("button", { name: "Try again" }).click();
    await shows(page, "Assessments", "1");
  });
}

test("creating an assessment is counted at once", async ({ page }) => {
  await signInFaculty(page);
  await page.goto("/faculty/workflow");
  await shows(page, "Assessments", "0");
  await page.getByLabel("Subject code").fill("CN301");
  await page.getByLabel("Subject name").fill("Computer Networks");
  await page.getByLabel("Assessment title").fill(unique("Counted"));
  await page.getByRole("button", { name: "Create" }).click();
  await shows(page, "Assessments", "1");
});

test("results published in another tab are counted on returning to this one, each result the same", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const full = await evaluatedSubmission(request, id, unique("R"));
  const corrected = await evaluatedSubmission(request, id, unique("R"));
  await page.goto("/faculty/workflow");
  await shows(page, "Average of published results", "No results to average yet");

  await reviewAll(request, full); // 6/6
  await reviewAll(request, corrected);
  const [q1a] = (await getSubmission(request, corrected)).responses;
  const res = await request.post(`${API_URL}/responses/${q1a.id}/review`, {
    headers: await csrf(request), data: { action: "MODIFY", final_marks: 1, comment: "Only the SYN is explained" },
  });
  expect(res.status(), await res.text()).toBe(200); // 3/6
  await publish(request, full);
  await publish(request, corrected);
  // Headless Chromium never hides a page, so the event a real tab switch sends is sent here.
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await shows(page, "Published results", "2");
  await shows(page, "Average of published results", "75%");
  await shows(page, "Answer sheets waiting", "0");
});

test("the cards are for faculty only", async ({ page }) => {
  await page.goto("/faculty/workflow");
  await expect(page.getByTestId("signed-out")).toBeVisible();
  await expect(page.getByRole("region", { name: "Your numbers" })).toHaveCount(0);
  await signInStudent(page, unique("R"));
  await page.goto("/faculty/workflow");
  await expect(page.getByTestId("signed-in-as")).toBeVisible();
  await expect(alerts(page).filter({ hasText: "This page is for faculty accounts" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Your numbers" })).toHaveCount(0);
});
