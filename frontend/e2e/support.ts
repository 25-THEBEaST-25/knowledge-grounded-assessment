import { crc32, deflateSync } from "node:zlib";
import { expect, type APIRequestContext, type Page } from "@playwright/test";

// The app's default ports, so the tested build is the same as a normal one.
export const API_URL = "http://localhost:8000";
export const WEB_URL = "http://localhost:3000";
// Test-only values, never real keys.
export const FACULTY_KEY = "ef-Zk4TnW8bLs2QxV7cRj9HmYd3PgU6aKe";
export const STUDENT_KEY = "es-9vBqX1oFhM5iNtC0wJzEr7SyGl4DuAp";
export const FACULTY_HEADERS = { Authorization: `Bearer ${FACULTY_KEY}`, "X-Reviewer": "Dr. E2E" };
// The admin the test backend creates at start (backend/tests/e2e_server.py), and the password every test account gets.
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

/** A valid blank PNG telling the fake OCR engine what to "read", and how many times to fail first. */
export function answerSheet(lines: string[], { confidence = 0.95, failures = 0 } = {}) {
  const [width, height] = [80, 60];
  const header = Buffer.from([0, 0, 0, width, 0, 0, 0, height, 8, 0, 0, 0, 0]); // 8-bit greyscale
  const script = JSON.stringify({ id: unique("sheet"), lines, confidence, failures });
  return {
    name: "answers.png",
    mimeType: "image/png",
    buffer: Buffer.concat([
      Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
      chunk("IHDR", header),
      chunk("tEXt", Buffer.from(`snaptix-e2e\0${script}`, "latin1")),
      chunk("IDAT", deflateSync(Buffer.alloc((width + 1) * height, 0xff).map((v, i) => (i % (width + 1) ? v : 0)))),
      chunk("IEND", Buffer.alloc(0)),
    ]),
  };
}

export async function connectFaculty(page: Page, key = FACULTY_KEY) {
  await page.getByLabel("Faculty API key").fill(key);
  await page.getByLabel("Reviewer name").fill("Dr. E2E");
  await page.getByRole("button", { name: "Connect" }).click();
}

export async function connectStudent(page: Page, roll: string, key = STUDENT_KEY) {
  await page.getByLabel("Student API key").fill(key);
  await page.getByLabel("Roll number").fill(roll);
  await page.getByRole("button", { name: "Connect" }).click();
}

/** Start with the faculty key already saved in this browser (tests that are not about connecting). */
export async function signInFaculty(page: Page) {
  await page.addInitScript(
    (conn) => window.localStorage.setItem("snaptix.conn.v1", conn),
    JSON.stringify({ facultyKey: FACULTY_KEY, reviewer: "Dr. E2E", studentKey: "", roll: "" }),
  );
}

async function ok<T>(res: Awaited<ReturnType<APIRequestContext["get"]>>): Promise<T> {
  expect(res.ok(), `${res.url()} -> ${res.status()} ${await res.text()}`).toBeTruthy();
  return (await res.json()) as T;
}

export async function createAssessment(request: APIRequestContext, title = unique("Quiz")) {
  const { id } = await ok<{ id: string }>(
    await request.post(`${API_URL}/assessments`, {
      headers: FACULTY_HEADERS,
      data: { subject_code: "CN301", subject_name: "Computer Networks", title },
    }),
  );
  return { id, title };
}

/** Setup through the real API, for tests whose subject starts after material approval. */
export async function approvedAssessment(request: APIRequestContext, title?: string) {
  const assessment = await createAssessment(request, title);
  for (const [kind, text] of [["question_paper", QUESTION_PAPER], ["model_answer", MODEL_ANSWERS], ["rubric", RUBRIC]]) {
    await ok(
      await request.post(`${API_URL}/assessments/${assessment.id}/documents`, {
        headers: FACULTY_HEADERS,
        multipart: { kind, file: textFile(`${kind}.txt`, text) },
      }),
    );
  }
  await ok(await request.post(`${API_URL}/assessments/${assessment.id}/approve`, { headers: FACULTY_HEADERS }));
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
      headers: FACULTY_HEADERS,
      multipart: { roll_no: roll, student_name: "Asha", file: sheet },
    }),
  );
  await ok(await request.post(`${API_URL}/submissions/${submission_id}/process?sync=true`, { headers: FACULTY_HEADERS }));
  return submission_id;
}

export async function evaluatedSubmission(...args: Parameters<typeof extractedSubmission>) {
  const [request] = args;
  const sid = await extractedSubmission(...args);
  await ok(await request.post(`${API_URL}/submissions/${sid}/confirm-ocr`, { headers: FACULTY_HEADERS }));
  await ok(await request.post(`${API_URL}/submissions/${sid}/evaluate?sync=true`, { headers: FACULTY_HEADERS }));
  return sid;
}

export interface SubmissionJson {
  status: string;
  ocr_review_confirmed: boolean;
  result: { ai_total: number; final_total: number | null; published: boolean } | null;
  responses: { id: string; student_text: string; ai_marks: number; final_marks: number | null; reviews: { action: string }[] }[];
}

export async function getSubmission(request: APIRequestContext, sid: string) {
  return ok<SubmissionJson>(await request.get(`${API_URL}/submissions/${sid}`, { headers: FACULTY_HEADERS }));
}

export async function reviewAll(request: APIRequestContext, sid: string) {
  for (const r of (await getSubmission(request, sid)).responses) {
    await ok(
      await request.post(`${API_URL}/responses/${r.id}/review`, { headers: FACULTY_HEADERS, data: { action: "ACCEPT" } }),
    );
  }
}

export async function publish(request: APIRequestContext, sid: string) {
  await ok(await request.post(`${API_URL}/submissions/${sid}/publish`, { headers: FACULTY_HEADERS }));
}

export async function auditActions(request: APIRequestContext, assessmentId: string) {
  const rows = await ok<{ action: string }[]>(
    await request.get(`${API_URL}/assessments/${assessmentId}/audit`, { headers: FACULTY_HEADERS }),
  );
  return rows.map((r) => r.action);
}

export const reviewUrl = (assessmentId: string, sid: string) => `/faculty/workflow/${assessmentId}/review/${sid}`;
/** App messages; excludes Next.js's own route announcer, which also has role="alert". */
export const alerts = (page: Page) => page.locator('main [role="alert"]');

/** CORS headers for a stubbed API reply: the page sends credentials, so a wildcard origin would be refused, as the real
 * server would never send one. */
export const STUB_CORS = { "Access-Control-Allow-Origin": WEB_URL, "Access-Control-Allow-Credentials": "true" };
