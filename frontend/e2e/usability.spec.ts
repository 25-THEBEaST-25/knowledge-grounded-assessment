import { expect, type Page } from "@playwright/test";
import { admin, evaluatedSheet, invited, ownedAssessment } from "./accounts-support";
import {
  alerts, API_URL, approvedAssessment, evaluatedSubmission, extractedSubmission, publish, reviewAll, reviewUrl, signInFaculty, STUB_CORS, test, unique,
} from "./support";

/** What the usability audit of December 2026 found: work that was lost, messages that were not true, and pages that could not
 * be used in dark mode, on a phone or with the keyboard alone. */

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
  const said = page.getByRole("status").filter({ hasText: "Your decision on Q1a was saved." });
  await expect(said).toBeFocused();
  await expect(page.getByText("Faculty-reviewed final marks: 3/4")).toBeVisible();
  await expect(page.getByLabel("Review comment")).toHaveValue("");
  await expect(page.getByLabel("Student answer text")).toHaveValue("A correction in progress");
});

test("the review page has the whole question and its model answer", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const sid = await extractedSubmission(request, id, unique("R"));
  await page.goto(reviewUrl(id, sid));
  const both = page.getByTestId("question-and-model-answer");
  await both.getByText("Question and model answer").click();
  await expect(both).toContainText("Explain the TCP three-way handshake.");
  await expect(both).toContainText("the server replies with SYN-ACK and the client answers with ACK");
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

test("changing the roster keeps settings that are not saved yet, and says what was really added", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  const [one, two] = [unique("R"), unique("R")];
  await page.goto(`/faculty/workflow/${id}`);
  const card = page.getByTestId("students-card");
  const instructions = card.getByLabel("Instructions for students");
  await instructions.fill("Not saved yet");
  const add = async (rolls: string) => {
    await card.getByLabel("Roll numbers to add").fill(rolls);
    await card.getByRole("button", { name: "Add" }).click();
  };
  await add(one);
  await expect(card.getByRole("status")).toHaveText("Added 1 roll number.");
  await expect(instructions).toHaveValue("Not saved yet");
  await add(one);
  await expect(card.getByRole("status")).toHaveText(`Already on the roster: ${one}.`);
  await add(`${one}\n${two}`);
  await expect(card.getByRole("status")).toHaveText(`Added 1 roll number. Already on the roster: ${one}.`);

  // Two codes, each shown once: the second does not hide the first. An open invitation can be taken back.
  await card.getByRole("button", { name: `Invite ${one}` }).click();
  await expect(card.getByTestId("one-time-code")).toHaveCount(1);
  await card.getByRole("button", { name: `Invite ${two}` }).click();
  await expect(card.getByTestId("one-time-code")).toHaveCount(2);
  await card.getByRole("button", { name: `Revoke the invitation for ${one}` }).click();
  await expect(card.getByRole("button", { name: `Revoke the invitation for ${one}` })).toHaveCount(0);
  await expect(card.getByRole("button", { name: `Revoke the invitation for ${two}` })).toBeVisible();
  await expect(instructions).toHaveValue("Not saved yet");
});

test("materials cannot be approved while a change to a question is not saved", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  await page.locator("summary", { hasText: "Q1a" }).click();
  const approve = page.getByRole("button", { name: "Approve materials" });
  await expect(approve).toBeEnabled();
  const answer = page.getByRole("textbox", { name: "Model answer" }).first(); // not the file field "Model answers"
  const before = await answer.inputValue();
  await answer.fill(`${before} More.`);
  await expect(approve).toBeDisabled();
  await expect(page.getByTestId("unsaved-questions")).toContainText("Save your changes to Q1a first");
  await answer.fill(before);
  await expect(approve).toBeEnabled();
  await answer.fill(`${before} More.`);
  await page.getByRole("button", { name: "Save (requires re-approval)" }).first().click();
  await expect(page.getByTestId("unsaved-questions")).toHaveCount(0);
  await approve.click();
  await expect(page.getByRole("status").filter({ hasText: "Approved 2 item(s)." })).toBeInViewport();
});

test("a grader reads the questions and cannot edit them, and sees the distribution", async ({ browser }) => {
  const head = await admin(browser);
  const owner = await invited(browser, head, "faculty");
  const grader = await invited(browser, head, "faculty");
  const quiz = await ownedAssessment(owner);
  await owner.call("POST", `/assessments/${quiz.id}/members`, { data: { email: grader.email, role: "grader" } });
  await evaluatedSheet(owner, quiz.id, unique("R"));
  const page = await grader.page();
  await page.goto(`/faculty/workflow/${quiz.id}`);
  await page.locator("summary", { hasText: "Q1a" }).click();
  await expect(page.getByRole("textbox", { name: "Model answer" }).first()).toBeDisabled();
  await expect(page.getByRole("button", { name: "Save (requires re-approval)" })).toHaveCount(0);
  await page.getByText("Show the distribution").click();
  await expect(page.getByText("there is no published result yet. 1 answer sheet without a published result is not counted.")).toBeVisible();
});

test("the menu on a phone is a dialog: focus goes in, Escape closes it and gives the focus back", async ({ page }) => {
  await signInFaculty(page);
  await page.setViewportSize({ width: 390, height: 800 });
  await page.goto("/faculty/workflow");
  const opener = page.getByRole("button", { name: "Open menu" });
  await opener.click();
  const menu = page.getByRole("dialog", { name: "Menu" });
  await expect(menu).toBeVisible();
  expect(await menu.evaluate((d) => d.contains(document.activeElement))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(opener).toBeFocused();
  await opener.click();
  await menu.getByRole("link", { name: "Course plans" }).click();
  await expect(page).toHaveURL(/course-plans$/);
  await expect(page.getByRole("dialog", { name: "Menu" })).toBeHidden();
});

for (const width of [320, 768]) {
  test(`no page is wider than a screen of ${width} pixels`, async ({ browser }) => {
    test.setTimeout(120_000);
    const head = await admin(browser);
    const owner = await invited(browser, head, "faculty");
    const quiz = await ownedAssessment(owner, `${unique("Quiz")} with a rather long title about computer networks`);
    const roll = unique("R");
    const sid = await evaluatedSheet(owner, quiz.id, roll);
    const student = await invited(browser, head, "student", { roll });
    const wide = async (who: typeof owner, paths: string[]) => {
      const page = await who.page();
      await page.setViewportSize({ width, height: 800 });
      for (const path of paths) {
        await page.goto(path);
        await expect(page.locator("h1")).toBeVisible();
        await page.waitForLoadState("networkidle");
        // What reaches past the right edge, outside of a region that scrolls by itself.
        const past = await page.evaluate(() => [...document.querySelectorAll("body *")].filter((e) => {
          if (e.getBoundingClientRect().right <= document.documentElement.clientWidth + 1 || !e.getClientRects().length) return false;
          for (let up = e.parentElement; up && up.tagName !== "MAIN"; up = up.parentElement) {
            if (["auto", "scroll", "hidden", "clip"].includes(getComputedStyle(up).overflowX)) return false;
          }
          return true;
        }).map((e) => `${e.tagName} ${e.className} ${e.textContent?.slice(0, 40)}`));
        expect(past, `${path} at ${width} px`).toEqual([]);
        const sideways = await page.evaluate(() => [document.documentElement, ...document.querySelectorAll("main")].map((m) => m.scrollWidth - m.clientWidth));
        expect(Math.max(...sideways), `${path} scrolls sideways at ${width} px`).toBeLessThanOrEqual(0);
      }
    };
    await wide(owner, ["/faculty/workflow", `/faculty/workflow/${quiz.id}`, reviewUrl(quiz.id, sid), "/faculty/course-plans", "/faculty/analytics",
      "/faculty/evaluate", "/account", "/roadmap"]);
    await wide(student, ["/student", `/student/assessments/${quiz.id}`, "/student/workflow"]);
    await wide(head, ["/admin"]);
  });
}

test("the older one-answer tool can be used with the keyboard and names its fields", async ({ page }) => {
  await signInFaculty(page);
  await page.goto("/faculty/evaluate");
  const file = page.locator('input[type="file"]');
  await file.focus();
  await expect(file).toBeFocused(); // a hidden input cannot be
  await file.setInputFiles({ name: "a.png", mimeType: "image/png", buffer: Buffer.from("x") });
  await expect(page.getByRole("button", { name: "Remove the answer sheet image" })).toBeVisible();
  for (const name of ["Number of question 1", "Maximum marks of question 1", "Text of question 1", "Model answer of question 1"]) {
    await expect(page.getByLabel(name)).toBeVisible();
  }
});

test("each page names itself in the tab, without a student's name", async ({ page, request }) => {
  await signInFaculty(page);
  const { id, title } = await approvedAssessment(request);
  const roll = unique("R");
  const sid = await evaluatedSubmission(request, id, roll);
  await page.goto(`/faculty/workflow/${id}`);
  await expect(page).toHaveTitle(`${title} · SNAPTIX`);
  await page.getByRole("link", { name: "Open review" }).click();
  await expect(page.getByRole("heading", { name: new RegExp(roll) })).toBeVisible();
  await expect(page).toHaveTitle("Review an answer sheet · SNAPTIX");
  await reviewAll(request, sid);
  await publish(request, sid);
});

test("a new password is accepted and the page says so", async ({ page }) => {
  const email = await signInFaculty(page);
  await page.goto("/account");
  await page.getByLabel("Current password").fill("wrong wrong wrong wrong");
  await page.getByLabel("New password", { exact: true }).fill("another long e2e passphrase");
  await page.getByLabel("New password again").fill("another long e2e passphrase");
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(alerts(page)).toBeVisible();
  await page.getByLabel("Current password").fill("e2e account passphrase 4 tests");
  await page.getByRole("button", { name: "Change password" }).click();
  await expect(page.getByRole("status")).toContainText("Password changed.");
  const again = await page.request.post(`${API_URL}/auth/login`, { data: { email, password: "another long e2e passphrase" } });
  expect(again.status()).toBe(200);
});
