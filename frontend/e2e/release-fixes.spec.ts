import { expect, type Page } from "@playwright/test";
import {
  answerSheet, API_URL, approvedAssessment, evaluatedSubmission, extractedSubmission, GOOD_ANSWERS, reviewUrl, signInFaculty, STUB_CORS, test, unique,
} from "./support";

/** The defects that the release fixes on top of the question numbers: typed marks that were lost, a sign-out that was not one,
 * and text that could not be read in dark mode. */

const tab = (page: Page, q: string) => page.getByRole("button", { name: new RegExp(`^${q}`) });

test("what is typed for one answer is still there after looking at another", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const sid = await evaluatedSubmission(request, id, unique("R"));
  await page.goto(reviewUrl(id, sid));
  await page.getByLabel("Final marks").fill("3");
  await page.getByLabel("Review comment").fill("One step is missing");
  await page.getByLabel("Student answer text").fill("A correction in progress");
  await tab(page, "Q1b").click();
  await expect(page.getByLabel("Final marks")).toHaveValue("2");
  await expect(page.getByLabel("Review comment")).toHaveValue("");
  await expect(tab(page, "Q1a")).toContainText("not sent");
  await tab(page, "Q1a").click();
  await expect(page.getByLabel("Final marks")).toHaveValue("3");
  await expect(page.getByLabel("Review comment")).toHaveValue("One step is missing");
  await expect(page.getByLabel("Student answer text")).toHaveValue("A correction in progress");

  // The same after looking at another page of the site.
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Account" }).click();
  await expect(page).toHaveURL(/\/account$/);
  await page.goBack();
  await expect(page.getByLabel("Final marks")).toHaveValue("3");
  await expect(page.getByLabel("Review comment")).toHaveValue("One step is missing");
  await expect(tab(page, "Q1a")).toContainText("not sent");

  // Deciding sends the marks and the comment, not the correction, which stays.
  await page.getByRole("button", { name: "Modify" }).click();
  await expect(page.getByText("Faculty-reviewed final marks: 3/4")).toBeVisible();
  await expect(page.getByLabel("Review comment")).toHaveValue("");
  await expect(page.getByLabel("Student answer text")).toHaveValue("A correction in progress");
});

test("text stays dark on light when the system prefers dark", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto(`/faculty/workflow/${id}`);
  await expect(page.getByTestId("students-card")).toBeVisible();
  const faint = await page.evaluate(() => {
    const canvas = document.createElement("canvas").getContext("2d", { willReadFrequently: true })!;
    const light = (colour: string) => { // whatever notation the browser uses
      canvas.clearRect(0, 0, 1, 1);
      canvas.fillStyle = colour;
      canvas.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = canvas.getImageData(0, 0, 1, 1).data;
      return a === 0 ? null : (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
    };
    return [...document.querySelectorAll("main *")].filter((e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent?.trim()))
      .filter((e) => {
        let at: Element | null = e;
        let behind: number | null = null;
        while (at && behind === null) { behind = light(getComputedStyle(at).backgroundColor); at = at.parentElement; }
        return Math.abs((light(getComputedStyle(e).color) ?? 0) - (behind ?? 1)) < 0.3;
      }).map((e) => e.textContent);
  });
  expect(faint).toEqual([]);
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).colorScheme)).toBe("light");
});

test("a sign-out the server did not confirm does not look like one", async ({ page }) => {
  await signInFaculty(page);
  await page.goto("/faculty/workflow");
  const signOut = page.getByTestId("account-menu").getByRole("button", { name: "Sign out" });
  await page.route(`${API_URL}/auth/logout`, (route) => route.abort());
  await signOut.click();
  await expect(page.getByTestId("account-menu").getByRole("alert")).toContainText("You are still signed in.");
  await expect(page).toHaveURL(/\/faculty\/workflow$/);
  await page.unroute(`${API_URL}/auth/logout`);
  await signOut.click();
  await expect(page).toHaveURL(/\/login$/);
  expect((await page.request.get(`${API_URL}/auth/me`)).status()).toBe(401);
});

test("signing out works after another tab has changed the session", async ({ page, context }) => {
  await signInFaculty(page);
  await page.goto("/faculty/workflow");
  await expect(page.getByTestId("signed-in-as")).toBeVisible();
  await signInFaculty(await context.newPage(), "Dr. Other"); // the same cookie, another token
  await page.getByTestId("account-menu").getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect((await page.request.get(`${API_URL}/auth/me`)).status()).toBe(401);
});

test("a server without an answer is not shown as signed out", async ({ page }) => {
  await signInFaculty(page);
  await page.route(`${API_URL}/auth/me`, (route) => route.fulfill({ status: 502, headers: STUB_CORS, body: "" }));
  await page.goto("/faculty/workflow");
  await expect(page.getByTestId("no-answer")).toContainText("cannot be reached");
  await expect(page.getByTestId("signed-out")).toHaveCount(0);
  await page.unroute(`${API_URL}/auth/me`);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByTestId("signed-in-as")).toContainText("Dr. E2E");
});

test("a name above the first answer is shown apart from it", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"), answerSheet(["Name: Made Up Person", ...GOOD_ANSWERS]));
  await page.goto(reviewUrl(id, sid));
  await expect(page.getByTestId("above-first-number")).toContainText("in no answer: Name: Made Up Person");
  await expect(page.getByLabel("Student answer text")).not.toHaveValue(/Made Up/);
});
