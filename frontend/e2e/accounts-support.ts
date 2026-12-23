import { expect, type Browser, type BrowserContext, type Page } from "@playwright/test";
import {
  ACCOUNT_PASSWORD, ADMIN_EMAIL, ADMIN_PASSWORD, API_URL, answerSheet, GOOD_ANSWERS, MODEL_ANSWERS, QUESTION_PAPER,
  RUBRIC, textFile, unique,
} from "./support";

type Body = { data?: unknown; multipart?: Record<string, string | { name: string; mimeType: string; buffer: Buffer }> };

/**
 * One person in their own browser context: the session cookie lives in the context, as in a real browser, and every
 * write carries that session's CSRF token. Setup goes through the real API; the tests then check the pages.
 */
export class Person {
  csrf = "";

  constructor(public context: BrowserContext, public email: string, public name: string) {}

  async refresh() {
    const res = await this.context.request.get(`${API_URL}/auth/me`);
    expect(res.status(), `${this.email} should be signed in`).toBe(200);
    this.csrf = (await res.json()).csrf_token;
  }

  async call<T = unknown>(method: "GET" | "POST" | "DELETE" | "PATCH", path: string, body: Body = {}, expected = 200) {
    const res = await this.context.request.fetch(`${API_URL}${path}`, {
      method,
      headers: method === "GET" ? {} : { "X-CSRF-Token": this.csrf },
      ...(body.data !== undefined ? { data: body.data } : {}),
      ...(body.multipart ? { multipart: body.multipart } : {}),
    });
    expect(res.status(), `${method} ${path} -> ${await res.text()}`).toBe(expected);
    return (res.status() < 300 ? await res.json() : null) as T;
  }

  async page(): Promise<Page> {
    return this.context.newPage();
  }
}

export async function signIn(browser: Browser, email: string, password: string, name = email): Promise<Person> {
  const context = await browser.newContext();
  const res = await context.request.post(`${API_URL}/auth/login`, { data: { email, password } });
  expect(res.status(), `login ${email}`).toBe(200);
  const person = new Person(context, email, name);
  person.csrf = (await res.json()).csrf_token;
  return person;
}

export const admin = (browser: Browser) => signIn(browser, ADMIN_EMAIL, ADMIN_PASSWORD, "E2E Admin");

/** Invited by `by` and registered in a fresh browser context, as the invitation's receiver would. */
export async function invited(browser: Browser, by: Person, role: "faculty" | "student",
  opts: { roll?: string; assessmentId?: string; name?: string } = {}): Promise<Person> {
  const email = `${unique(role)}@e2e.test`.toLowerCase();
  const name = opts.name ?? `${role === "faculty" ? "Prof" : "Student"} ${unique("N").slice(-3)}`;
  const invite = await by.call<{ code: string }>("POST", "/auth/invites", {
    data: { role, email, ...(opts.roll ? { roll_no: opts.roll } : {}), ...(opts.assessmentId ? { assessment_id: opts.assessmentId } : {}) },
  }, 201);
  const context = await browser.newContext();
  const res = await context.request.post(`${API_URL}/auth/register`, {
    data: { code: invite.code, email, name, password: ACCOUNT_PASSWORD },
  });
  expect(res.status(), `register ${email}: ${await res.text()}`).toBe(200);
  const person = new Person(context, email, name);
  person.csrf = (await res.json()).csrf_token;
  return person;
}

/** An assessment created by `owner` (who therefore owns it), with materials uploaded and approved. */
export async function ownedAssessment(owner: Person, title = unique("Quiz")) {
  const { id } = await owner.call<{ id: string }>("POST", "/assessments", {
    data: { subject_code: "CN301", subject_name: "Computer Networks", title },
  }, 201);
  for (const [kind, text] of [["question_paper", QUESTION_PAPER], ["model_answer", MODEL_ANSWERS], ["rubric", RUBRIC]]) {
    await owner.call("POST", `/assessments/${id}/documents`, { multipart: { kind, file: textFile(`${kind}.txt`, text) } }, 201);
  }
  await owner.call("POST", `/assessments/${id}/approve`);
  return { id, title };
}

/** A sheet uploaded by the owner, then extracted, confirmed and evaluated. */
export async function evaluatedSheet(owner: Person, assessmentId: string, roll: string) {
  const { submission_id: sid } = await owner.call<{ submission_id: string }>("POST", `/assessments/${assessmentId}/submissions`, {
    multipart: { roll_no: roll, student_name: "Asha", file: answerSheet(GOOD_ANSWERS) },
  }, 201);
  await owner.call("POST", `/submissions/${sid}/process?sync=true`, {}, 202);
  await owner.call("POST", `/submissions/${sid}/confirm-ocr`);
  await owner.call("POST", `/submissions/${sid}/evaluate?sync=true`, {}, 202);
  return sid;
}

export async function reviewAllAs(person: Person, sid: string) {
  const view = await person.call<{ responses: { id: string }[] }>("GET", `/submissions/${sid}`);
  for (const r of view.responses) await person.call("POST", `/responses/${r.id}/review`, { data: { action: "ACCEPT" } });
}

export async function signInOnPage(page: Page, email: string, password = ACCOUNT_PASSWORD) {
  await page.goto("/login");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

/** An assessment nobody owns, as one created with the shared key before accounts: made by a throwaway faculty
 * account, whose ownership the admin then removes. */
export async function ownerlessAssessment(browser: Browser, head: Person) {
  const maker = await invited(browser, head, "faculty");
  const quiz = await ownedAssessment(maker);
  const me = await maker.call<{ user: { id: string } }>("GET", "/auth/me");
  await head.call("DELETE", `/assessments/${quiz.id}/members/${me.user.id}`);
  await maker.context.close();
  return quiz;
}
