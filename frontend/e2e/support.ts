import { crc32, deflateSync } from "node:zlib";
import { test as base, expect, request as newRequest, type APIRequestContext, type Page } from "@playwright/test";

// The app's default ports, so the tested build is the same as a normal one. E2E_API_URL and E2E_WEB_URL move the
// tests to other ports, for example while a developer's own SNAPTIX is running on these.
export const API_URL = process.env.E2E_API_URL ?? "http://localhost:8000";
export const WEB_URL = process.env.E2E_WEB_URL ?? "http://localhost:3000";
// The admin the test backend creates at start (backend/tests/e2e_server.py), and the password every test account gets.
// Test-only values.
export const ADMIN_EMAIL = "admin@e2e.test";
export const ADMIN_PASSWORD = "e2e head passphrase only 4 tests";
export const ACCOUNT_PASSWORD = "e2e account passphrase 4 tests";

export const QUESTION_PAPER =
  "Q1(a) Explain the TCP three-way handshake. [4 marks]\nQ1(b) State the purpose of the sliding window. [2 marks]\n";
export const MODEL_ANSWERS =
  "Q1(a) The client sends SYN, the server replies with SYN-ACK and the client answers with ACK.\n" +
  "Q1(b) The sliding window limits data in flight, giving flow control.\n";
export const RUBRIC =
  "Q1(a)\n- Client sends SYN (1 mark)\n- Server replies SYN-ACK (2 marks)\n- Client sends ACK (1 mark)\n" +
  "Q1(b)\n- Explains flow control (2 marks)\n";

/** Full marks from the fake evaluator: 4/4 and 2/2. */
export const GOOD_ANSWERS = [
  "Q1(a) The client sends SYN to the server. The server replies with SYN-ACK. Then the client sends ACK.",
  "Q1(b) The sliding window limits unacknowledged data in flight, which gives flow control.",
];

let counter = 0;
/** Unique within the run (a worker restarted after a failure counts from 1 again); the database is new per run. */
export const unique = (prefix: string) =>
  `${prefix}-${process.env.TEST_WORKER_INDEX ?? 0}-${String(++counter).padStart(3, "0")}`;

export const textFile = (name: string, content: string) => ({
  name,
  mimeType: "text/plain",
  buffer: Buffer.from(content),
});

function chunk(type: string, data: Buffer): Buffer {
  const body = Buffer.concat([Buffer.from(type, "latin1"), data]);
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([length, body, crc]);
}

/** The bytes of `script`, one bit to a pixel: white (255) or a white nobody can see is not one (254). Not in a text field of the
 * file: SNAPTIX removes those from a student's picture before it stores it. */
function whitePixels(script: string, width: number, height: number): Buffer {
  const text = Buffer.from(script);
  const length = Buffer.alloc(4);
  length.writeUInt32BE(text.length);
  const bits = [...Buffer.concat([length, text])].flatMap((byte) => [7, 6, 5, 4, 3, 2, 1, 0].map((i) => (byte >> i) & 1));
  expect(bits.length).toBeLessThanOrEqual(width * height);
  const rows = Buffer.alloc((width + 1) * height, 0xff);
  for (let y = 0; y < height; y++) rows[y * (width + 1)] = 0; // each row starts with its filter: none
  bits.forEach((bit, i) => { rows[Math.floor(i / width) * (width + 1) + 1 + (i % width)] = 254 + bit; });
  return rows;
}

/** A valid blank PNG telling the fake OCR engine what to "read", and how many times to fail first. */
export function answerSheet(lines: string[], { confidence = 0.95, failures = 0 } = {}) {
  const [width, height] = [800, 600]; // large enough not to be flagged as too small
  const header = Buffer.from([0, 0, 0, 0, 0, 0, 0, 0, 8, 0, 0, 0, 0]); // 8-bit greyscale
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  const script = JSON.stringify({ id: unique("sheet"), lines, confidence, failures });
  return {
    name: "answers.png",
    mimeType: "image/png",
    buffer: Buffer.concat([
      Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
      chunk("IHDR", header),
      chunk("IDAT", deflateSync(whitePixels(script, width, height))),
      chunk("IEND", Buffer.alloc(0)),
    ]),
  };
}

/**
 * The tests' `test`: like Playwright's, except that `request` is the page's own request context. Setup through the
 * API (`approvedAssessment(request)`, ...) then runs as whoever is signed in in that page's browser, with the same
 * cookie, as a person doing the same steps in the app would.
 */
export const test = base.extend({
  request: async ({ page }, provide) => {
    await provide(page.request);
  },
  // A page whose own scripts, styles, pictures or requests are stopped by its Content-Security-Policy is broken, even if the test sees nothing.
  page: async ({ page }, provide) => {
    const breaches: string[] = [];
    breachesOf.set(page, breaches);
    page.on("console", (m) => { if (m.text().includes("Content Security Policy")) breaches.push(m.text()); });
    await provide(page);
    expect(breaches, "stopped by the Content-Security-Policy").toEqual([]);
  },
});

const breachesOf = new WeakMap<Page, string[]>();
/** What the Content-Security-Policy of this page has stopped so far. */
export const policyBreaches = (page: Page): string[] => breachesOf.get(page) ?? [];

/** The CSRF token of the session signed in on this request context, for API writes in setup. */
export async function csrf(request: APIRequestContext): Promise<Record<string, string>> {
  const res = await request.get(`${API_URL}/auth/me`);
  expect(res.status(), "signed in for API setup").toBe(200);
  return { "X-CSRF-Token": (await res.json()).csrf_token };
}

/** An invitation code from the seeded admin, made in a separate request context so no page's session changes. */
export async function adminInvite(data: { role: "faculty" | "student"; email: string; roll_no?: string }) {
  const admin = await newRequest.newContext();
  try {
    const login = await admin.post(`${API_URL}/auth/login`, { data: { email: ADMIN_EMAIL, password: ADMIN_PASSWORD } });
    expect(login.status(), "admin login").toBe(200);
    const res = await admin.post(`${API_URL}/auth/invites`, {
      headers: { "X-CSRF-Token": (await login.json()).csrf_token },
      data,
    });
    expect(res.status(), `invite: ${await res.text()}`).toBe(201);
    return (await res.json()).code as string;
  } finally {
    await admin.dispose();
  }
}

/** Register a new account with this code on the page's browser: it is then signed in there. */
export async function registerHere(page: Page, code: string, email: string, name: string) {
  const res = await page.request.post(`${API_URL}/auth/register`, { data: { code, email, name, password: ACCOUNT_PASSWORD } });
  expect(res.status(), `register ${email}: ${await res.text()}`).toBe(200);
}

/** Sign a new faculty account, "Dr. E2E", in on this page's browser, invited by the seeded admin. */
export async function signInFaculty(page: Page, name = "Dr. E2E") {
  const email = `${unique("prof")}@e2e.test`.toLowerCase();
  await registerHere(page, await adminInvite({ role: "faculty", email }), email, name);
  return email;
}

/** Sign a new student account for `roll` in on this page's browser, replacing whoever was signed in there. */
export async function signInStudent(page: Page, roll: string, name = "Student E2E") {
  const email = `${unique("stu")}@e2e.test`.toLowerCase();
  await registerHere(page, await adminInvite({ role: "student", email, roll_no: roll }), email, name);
  return email;
}

async function ok<T>(res: Awaited<ReturnType<APIRequestContext["get"]>>): Promise<T> {
  expect(res.ok(), `${res.url()} -> ${res.status()} ${await res.text()}`).toBeTruthy();
  return (await res.json()) as T;
}

export async function createAssessment(request: APIRequestContext, title = unique("Quiz")) {
  const { id } = await ok<{ id: string }>(
    await request.post(`${API_URL}/assessments`, {
      headers: await csrf(request),
      data: { subject_code: "CN301", subject_name: "Computer Networks", title },
    }),
  );
  return { id, title };
}

/** Upload text documents by kind. Any new material withdraws the assessment's approval. */
export async function addDocuments(request: APIRequestContext, assessmentId: string, documents: Record<string, string>) {
  for (const [kind, text] of Object.entries(documents)) {
    await ok(
      await request.post(`${API_URL}/assessments/${assessmentId}/documents`, {
        headers: await csrf(request),
        multipart: { kind, file: textFile(`${kind}.txt`, text) },
      }),
    );
  }
}

export async function approveMaterials(request: APIRequestContext, assessmentId: string) {
  await ok(await request.post(`${API_URL}/assessments/${assessmentId}/approve`, { headers: await csrf(request) }));
}

/** Setup through the real API, for tests whose subject starts after material approval. */
export async function approvedAssessment(request: APIRequestContext, title?: string, questionPaper = QUESTION_PAPER) {
  const assessment = await createAssessment(request, title);
  await addDocuments(request, assessment.id, { question_paper: questionPaper, model_answer: MODEL_ANSWERS, rubric: RUBRIC });
  await approveMaterials(request, assessment.id);
  return assessment;
}

/** Upload and extract a sheet through the real API. */
export async function extractedSubmission(
  request: APIRequestContext,
  assessmentId: string,
  roll: string,
  sheet = answerSheet(GOOD_ANSWERS),
) {
  const { submission_id } = await ok<{ submission_id: string }>(
    await request.post(`${API_URL}/assessments/${assessmentId}/submissions`, {
      headers: await csrf(request),
      multipart: { roll_no: roll, student_name: "Asha", file: sheet },
    }),
  );
  await ok(await request.post(`${API_URL}/submissions/${submission_id}/process?sync=true`, { headers: await csrf(request) }));
  return submission_id;
}

export async function evaluatedSubmission(...args: Parameters<typeof extractedSubmission>) {
  const [request] = args;
  const sid = await extractedSubmission(...args);
  await ok(await request.post(`${API_URL}/submissions/${sid}/confirm-ocr`, { headers: await csrf(request) }));
  await ok(await request.post(`${API_URL}/submissions/${sid}/evaluate?sync=true`, { headers: await csrf(request) }));
  return sid;
}

export interface SubmissionJson {
  status: string;
  ocr_review_confirmed: boolean;
  result: { ai_total: number; final_total: number | null; published: boolean } | null;
  responses: { id: string; student_text: string; review_reasons: string[]; ai_marks: number; final_marks: number | null; reviews: { action: string }[] }[];
}

export async function getSubmission(request: APIRequestContext, sid: string) {
  return ok<SubmissionJson>(await request.get(`${API_URL}/submissions/${sid}`, { headers: await csrf(request) }));
}

export async function reviewAll(request: APIRequestContext, sid: string) {
  for (const r of (await getSubmission(request, sid)).responses) {
    await ok(
      await request.post(`${API_URL}/responses/${r.id}/review`, { headers: await csrf(request), data: { action: "ACCEPT" } }),
    );
  }
}

export async function publish(request: APIRequestContext, sid: string) {
  await ok(await request.post(`${API_URL}/submissions/${sid}/publish`, { headers: await csrf(request) }));
}

export async function auditActions(request: APIRequestContext, assessmentId: string) {
  const rows = await ok<{ action: string }[]>(
    await request.get(`${API_URL}/assessments/${assessmentId}/audit`, { headers: await csrf(request) }),
  );
  return rows.map((r) => r.action);
}

export const reviewUrl = (assessmentId: string, sid: string) => `/faculty/workflow/${assessmentId}/review/${sid}`;
/** App messages; excludes Next.js's own route announcer, which also has role="alert". */
export const alerts = (page: Page) => page.locator('main [role="alert"]');

/** CORS headers for a stubbed API reply: the page sends credentials, so a wildcard origin would be refused, as the real
 * server would never send one. */
export const STUB_CORS = { "Access-Control-Allow-Origin": WEB_URL, "Access-Control-Allow-Credentials": "true" };
