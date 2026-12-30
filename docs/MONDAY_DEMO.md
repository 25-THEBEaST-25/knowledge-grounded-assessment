# Monday demo runbook (assessment module)

> **Historical runbook.** Written for an earlier demo, when access used shared role keys, which no longer exist. For a
> demonstration now, with accounts and a separate demo database, follow [DEMO.md](DEMO.md). The talk track and the
> answers to likely questions below were brought up to date on 30 December 2026.

~8 minutes. One repeatable vertical slice. Rehearse it once the night before with the real stack.

## Pre-flight (do 30 min before, in this order)

- [ ] Root `.env` (copied from `backend/.env.example`) has a real `GEMINI_API_KEY`.
- [ ] Demo database and accounts ready as in [DEMO.md](DEMO.md) (`scripts/demo.sh setup`, `admin`, `owner`); never the real database.
- [ ] Backend up (`scripts/demo.sh backend`): `http://localhost:8000/health` → `healthy`. Frontend: `http://localhost:3000/login`.
- [ ] First OCR request downloads PaddleOCR models and is slow: **upload the demo sheet once now** (as roll `WARMUP`), confirm its OCR and evaluate it, so the live run is fast.
- [ ] Have a real handwriting scan ready as a *second*, clearly labelled example. Do not hide how it performs.
- [ ] Browsers: the faculty account signed in in one; the student account for roll `R001` in a second.
- [ ] Internet/Gemini reachable. Fallback if not: show the review page of the pre-warmed WARMUP submission.

## Talk track

1. **Problem (30s).** Manual marking of handwritten answers is slow and inconsistent; AI alone isn't trustworthy.
   Our design: *AI proposes evidence, rules calculate marks, faculty decide.*
2. **Setup (1 min).** `/faculty/workflow` → open the **[DEMO]** assessment. Show extracted Q1(a)/Q1(b), model answers, rubric
   criteria with marks. Point out that a missing rubric is flagged, never invented. Click **Approve materials** → note
   "RAG: INDEXED" (approved material now in Qdrant).
3. **Submission and OCR confirmation (1.5 min).** Roll `R001`, upload the sheet. Show status moving PROCESSING → NEEDS_REVIEW
   (OCR done, evaluation **not** started). Open review, check the extracted text against the page image, then click
   **Confirm OCR & evaluate** in the review-page banner: EVALUATING → NEEDS_REVIEW with AI-proposed marks. Stress: no AI grading before faculty confirm the text.
4. **Review (3 min).** Open review. Walk through: the page image, extracted text (editable), per-criterion evidence + status,
   retrieved sources `[S1]` with document type and score, OCR / mapping / evaluator confidence, "why review" flags,
   the evaluation plan (TEXT task, timestamps). Modify one mark with a comment; accept the other.
   Stress: the AI mark is kept; the audit log shows who changed what.
5. **Publish + student view (1 min).** Publish final marks. Switch to the student window: only final marks appear.
6. **Honest limits (1 min).** Choice questions are compared by rules, text by two readings of one AI model. Maths, code and drawings go
   to a person unless switched on, and how well the AI judges them is not measured. Neither is the reading of real handwriting, nor
   fairness. Thresholds are provisional.

## Likely questions → honest answers

- *Does the AI decide the marks?* No. It returns per-criterion evidence statuses; a Python engine maps them to the approved
  rubric, enforces maxima, and faculty approve. High confidence still doesn't publish.
- *How accurate is handwriting recognition?* Nobody has measured it: no set of real, labelled handwriting exists yet. The procedure is
  ready ([handwriting-validation.md](handwriting-validation.md)). That is why faculty confirm the text of every sheet before evaluation.
- *How do you stop prompt injection in an answer?* Student text is delimited as untrusted data; marks aren't taken from
  the model; such an answer is flagged for a person, and credit that rests on the instruction is refused. No defence is complete:
  [what was measured](ai-workflow.md).
- *What if Gemini or Qdrant is down?* Failures are recorded on the task and retryable; retrieval outages are shown as
  "not grounded", never hidden.
- *Where is it stored?* One PostgreSQL DB; files in a local storage adapter; vectors in Qdrant. Every mark traces
  submission → response → evidence → criterion score → review → result.
- *Where is the analytics / CO-PO?* On the course plan: CO, PO and PSO attainment from published marks, with every step of the calculation.
  The college enters the rule, the matrix and the method; SNAPTIX suggests none. Direct attainment only, no surveys.

## If something breaks live

| Symptom | Do |
|---|---|
| Submission FAILED | Show the error (honest failure), click **retry**. |
| Answer shows `EVALUATOR_FAILED` (no proposed marks) | Gemini failed; explain it is not a judgment. Click **Confirm OCR & evaluate** again, or Modify the marks with a comment. |
| Corrected OCR text | Expected: the review page shows "OCR confirmation required". Click **Confirm OCR & evaluate** in the banner. |
| Evaluation slow | Pre-warmed WARMUP submission's review page. |
| `UNAVAILABLE` retrieval | Explain the banner; this *is* the graceful-degradation story. |
| "Not signed in" | Sign in again: the session ended. |
