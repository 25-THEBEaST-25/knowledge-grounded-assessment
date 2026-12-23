import { expect } from "@playwright/test";
import {
  admin, evaluatedSheet, invited, ownedAssessment, ownerlessAssessment, reviewAllAs, signIn, signInOnPage,
} from "./accounts-support";
import { ACCOUNT_PASSWORD, ADMIN_EMAIL, ADMIN_PASSWORD, alerts, API_URL, reviewUrl, unique, test } from "./support";

test("an admin invites a faculty member, who registers from the link and owns what they create", async ({ browser }) => {
  const adminPage = await (await browser.newContext()).newPage();
  await signInOnPage(adminPage, ADMIN_EMAIL, ADMIN_PASSWORD);
  await expect(adminPage).toHaveURL(/\/admin$/);
  const email = `${unique("prof")}@e2e.test`.toLowerCase();
  await adminPage.getByLabel("Invitation role").selectOption("faculty");
  await adminPage.getByLabel("Invitation email").fill(email);
  await adminPage.getByRole("button", { name: "Create invitation" }).click();
  const link = (await adminPage.getByTestId("code-link").textContent()) ?? "";
  expect(link).toMatch(/\/register#code=/);
  await expect(adminPage.getByTestId("one-time-code")).toContainText("shown only now");

  const page = await (await browser.newContext()).newPage();
  await page.goto(link);
  await expect(page.getByLabel("Invitation code")).not.toHaveValue("");
  expect(page.url()).not.toContain("code="); // removed from the address bar and history at once
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Full name").fill("Prof Ada");
  await page.getByLabel("Password", { exact: true }).fill(ACCOUNT_PASSWORD);
  await page.getByLabel("Password again").fill(ACCOUNT_PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/faculty\/workflow$/);
  await expect(page.getByTestId("signed-in-as")).toContainText("Prof Ada");

  const title = unique("Owned");
  await page.getByLabel(/subject code/i).fill("CN301");
  await page.getByLabel(/subject name/i).fill("Computer Networks");
  await page.getByLabel(/assessment title/i).fill(title);
  await page.getByRole("button", { name: "Create", exact: true }).click();
  await expect(page.getByRole("link", { name: title })).toBeVisible();
  await page.getByRole("link", { name: title }).click();
  await expect(page.getByText("You own this assessment")).toBeVisible();

  // The code was single-use, and nothing secret was left in the browser's storage.
  const again = await page.request.post(`${API_URL}/auth/register`, {
    data: { code: decodeURIComponent(link.split("#code=")[1]), email: "x@e2e.test", name: "X", password: ACCOUNT_PASSWORD },
  });
  expect(again.status()).toBe(400);
  const stored = await page.evaluate(() => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }) + document.cookie);
  expect(stored).not.toContain("snaptix_session");
  expect(stored).not.toContain(link.split("#code=")[1]);
});

test("each faculty account sees only its own assessments; another's page is not found", async ({ browser }) => {
  const head = await admin(browser);
  const alice = await invited(browser, head, "faculty");
  const bob = await invited(browser, head, "faculty");
  const mine = await ownedAssessment(alice);
  const keyMade = await ownerlessAssessment(browser, head); // as one from before accounts: nobody owns it

  const page = await bob.page();
  await page.goto("/faculty/workflow");
  await expect(page.getByTestId("signed-in-as")).toBeVisible();
  await expect(page.getByRole("link", { name: mine.title })).toHaveCount(0);
  await expect(page.getByRole("link", { name: keyMade.title })).toHaveCount(0);
  await page.goto(`/faculty/workflow/${mine.id}`);
  await expect(alerts(page).filter({ hasText: "Assessment not found" })).toBeVisible();
  await expect(page.getByText(mine.title)).toHaveCount(0);

  const alicePage = await alice.page();
  await alicePage.goto("/faculty/workflow");
  await expect(alicePage.getByRole("link", { name: mine.title })).toBeVisible();
  await expect(alicePage.getByRole("link", { name: keyMade.title })).toHaveCount(0);
});

test("a grader reviews but cannot upload or publish until the owner allows it", async ({ browser }) => {
  const head = await admin(browser);
  const owner = await invited(browser, head, "faculty");
  const grader = await invited(browser, head, "faculty", { name: "Grader Gita" });
  const quiz = await ownedAssessment(owner);
  const sid = await evaluatedSheet(owner, quiz.id, unique("R"));

  const ownerPage = await owner.page();
  await ownerPage.goto(`/faculty/workflow/${quiz.id}`);
  const team = ownerPage.getByTestId(`members-${quiz.id}`);
  await team.getByLabel("Faculty email").fill(grader.email);
  await team.getByRole("button", { name: "Add grader" }).click();
  await expect(team.getByRole("button", { name: "Remove Grader Gita" })).toBeVisible();

  const page = await grader.page();
  await page.goto(`/faculty/workflow/${quiz.id}`);
  await expect(page.getByTestId("grader-note")).toBeVisible();
  await expect(page.locator("#file-question_paper")).toBeDisabled();
  await page.goto(reviewUrl(quiz.id, sid));
  await expect(page.getByTestId("no-publish")).toBeVisible();
  await reviewAllAs(grader, sid);
  await grader.call("POST", `/submissions/${sid}/publish`, {}, 403); // the server refuses too
  await grader.call("POST", `/assessments/${quiz.id}/documents`, {
    multipart: { kind: "notes", file: { name: "n.txt", mimeType: "text/plain", buffer: Buffer.from("notes") } },
  }, 403);

  await ownerPage.reload();
  await ownerPage.getByLabel("Grader Gita may publish").check();
  await expect(ownerPage.getByLabel("Grader Gita may publish")).toBeChecked();
  await page.reload();
  await page.getByRole("button", { name: "Publish final marks" }).click();
  await expect(page.getByText(/PUBLISHED/).first()).toBeVisible();
});

test("students see only their own published result, through their account", async ({ browser }) => {
  const head = await admin(browser);
  const owner = await invited(browser, head, "faculty");
  const quiz = await ownedAssessment(owner);
  const [rollA, rollB] = [unique("RA"), unique("RB")];
  const sidA = await evaluatedSheet(owner, quiz.id, rollA);
  const sidB = await evaluatedSheet(owner, quiz.id, rollB);

  // The owner invites student A from the assessment page; A registers from the link.
  const ownerPage = await owner.page();
  await ownerPage.goto(`/faculty/workflow/${quiz.id}`);
  await ownerPage.getByLabel("Student invitation roll number").fill(rollA.toLowerCase()); // any case
  await ownerPage.getByRole("button", { name: "Create student invitation" }).click();
  const link = (await ownerPage.getByTestId("code-link").textContent()) ?? "";
  const a = await (await browser.newContext()).newPage();
  await a.goto(link);
  await a.getByLabel("Email", { exact: true }).fill(`${unique("stu")}@e2e.test`.toLowerCase());
  await a.getByLabel("Full name").fill("Student Asha");
  await a.getByLabel("Password", { exact: true }).fill(ACCOUNT_PASSWORD);
  await a.getByLabel("Password again").fill(ACCOUNT_PASSWORD);
  await a.getByRole("button", { name: "Create account" }).click();
  await expect(a).toHaveURL(/\/student$/);
  await expect(a.getByTestId("signed-in-as")).toContainText(rollA); // the form on record
  await expect(a.getByText("No published results yet")).toBeVisible();

  const b = await invited(browser, head, "student", { roll: rollB });
  await reviewAllAs(owner, sidA);
  await owner.call("POST", `/submissions/${sidA}/publish`);
  await reviewAllAs(owner, sidB); // final, but not published

  await a.goto("/student/workflow");
  await expect(a.getByText(quiz.title)).toBeVisible();
  const bPage = await b.page();
  await bPage.goto("/student/workflow");
  await expect(bPage.getByText("No published results yet")).toBeVisible();
  // A roll-number header is ignored for accounts.
  const spoof = await b.context.request.get(`${API_URL}/students/me/results`, { headers: { "X-Student-Roll": rollA } });
  expect(await spoof.json()).toEqual([]);
  // Students cannot open faculty work.
  await b.call("GET", `/submissions/${sidA}`, {}, 403);
});

test("admins assign owners but see no answer sheets or marks", async ({ browser }) => {
  const head = await admin(browser);
  const prof = await invited(browser, head, "faculty", { name: "Prof Later" });
  const old = await ownerlessAssessment(browser, head); // as if from before accounts

  const page = await head.page();
  await page.goto(`/faculty/workflow/${old.id}`);
  await expect(alerts(page).filter({ hasText: "Assessment not found" })).toBeVisible();

  await page.goto("/admin");
  await page.getByRole("button", { name: new RegExp(old.title) }).click();
  const panel = page.getByTestId(`members-${old.id}`);
  await expect(panel.getByText("No members yet")).toBeVisible();
  await panel.getByLabel("Faculty email").fill(prof.email);
  await panel.getByRole("button", { name: "Add member" }).click();
  await expect(panel.getByRole("button", { name: "Remove Prof Later" })).toBeVisible();

  const profPage = await prof.page();
  await profPage.goto(`/faculty/workflow/${old.id}`);
  await expect(profPage.getByText("You own this assessment")).toBeVisible();
});

test("deactivation and sign-out end access at once", async ({ browser }) => {
  const head = await admin(browser);
  const prof = await invited(browser, head, "faculty");
  const quiz = await ownedAssessment(prof);
  const page = await prof.page();
  await page.goto(`/faculty/workflow/${quiz.id}`);
  await expect(page.getByText("You own this assessment")).toBeVisible();

  const adminPage = await head.page();
  await adminPage.goto("/admin");
  await adminPage.getByTestId(`user-${prof.email}`).getByRole("button", { name: "Deactivate" }).click();
  await expect(adminPage.getByTestId(`user-${prof.email}`)).toContainText("deactivated");
  await page.reload();
  await expect(alerts(page).filter({ hasText: "Not signed in" }).first()).toBeVisible();
  expect((await prof.context.request.get(`${API_URL}/auth/me`)).status()).toBe(401);

  const other = await signIn(browser, ADMIN_EMAIL, ADMIN_PASSWORD);
  const otherPage = await other.page();
  await otherPage.goto("/admin");
  await otherPage.getByRole("button", { name: "Sign out" }).click();
  await expect(otherPage).toHaveURL(/\/login$/);
  expect((await other.context.request.get(`${API_URL}/auth/me`)).status()).toBe(401);
});

test("writes without the CSRF token, or from another origin, are refused", async ({ browser }) => {
  const head = await admin(browser);
  const prof = await invited(browser, head, "faculty");
  const page = await prof.page();
  await page.goto("/faculty/workflow");
  const status = await page.evaluate(async (api) => {
    const send = (headers: Record<string, string>) => fetch(`${api}/assessments`, {
      method: "POST", credentials: "include", headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify({ subject_code: "X", subject_name: "X", title: "X" }),
    }).then((r) => r.status);
    return { noToken: await send({}), wrongToken: await send({ "X-CSRF-Token": "nope" }) };
  }, API_URL);
  expect(status).toEqual({ noToken: 403, wrongToken: 403 });
  const foreign = await prof.context.request.post(`${API_URL}/assessments`, {
    headers: { "X-CSRF-Token": prof.csrf, Origin: "https://evil.example" },
    data: { subject_code: "X", subject_name: "X", title: "X" },
  });
  expect(foreign.status()).toBe(403);
});

test("a reset code from an admin sets a new password and ends old sessions", async ({ browser }) => {
  const head = await admin(browser);
  const prof = await invited(browser, head, "faculty");
  const adminPage = await head.page();
  await adminPage.goto("/admin");
  await adminPage.getByTestId(`user-${prof.email}`).getByRole("button", { name: "Reset code" }).click();
  const link = (await adminPage.getByTestId("code-link").textContent()) ?? "";
  const page = await (await browser.newContext()).newPage();
  await page.goto(link);
  const fresh = "violet canyon marble 52 kettle";
  await page.getByLabel("New password", { exact: true }).fill(fresh);
  await page.getByLabel("New password again").fill(fresh);
  await page.getByRole("button", { name: "Set password" }).click();
  await expect(page.getByText("Password changed")).toBeVisible();
  expect((await prof.context.request.get(`${API_URL}/auth/me`)).status()).toBe(401);
  await signInOnPage(page, prof.email, fresh);
  await expect(page).toHaveURL(/\/faculty\/workflow$/);
});
