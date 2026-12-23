import { expect } from "@playwright/test";
import { answerSheet, approvedAssessment, signInFaculty, test } from "./support";

test("pages cannot be framed and the unused image optimizer is off", async ({ request }) => {
  const page = await request.get("/faculty/workflow");
  expect(page.headers()["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(page.headers()["x-content-type-options"]).toBe("nosniff");
  expect(page.headers()["x-powered-by"]).toBeUndefined();
  for (const url of ["/next.svg", "/favicon.ico"]) {
    const image = await request.get(`/_next/image?url=${encodeURIComponent(url)}&w=640&q=75`);
    expect(image.status(), url).toBe(404);
  }
});

test("an answer sheet over the size limit is refused with the reason", async ({ page, request }) => {
  await signInFaculty(page);
  const { id } = await approvedAssessment(request);
  await page.goto(`/faculty/workflow/${id}`);
  await page.getByLabel("Student roll number").fill("R-BIG");
  const sheet = answerSheet([]);
  const buffer = Buffer.concat([sheet.buffer, Buffer.alloc(16 * 1024 * 1024)]);
  await page.getByLabel("Choose answer sheet").setInputFiles({ ...sheet, buffer });
  await expect(page.getByText("File exceeds the upload size limit.")).toBeVisible();
});
