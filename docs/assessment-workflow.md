# Assessment workflow (SNAPTIX assessment module)

This document describes the database-backed assessment workflow as implemented. It covers what happens
at each of the 12 steps, which component is responsible, what is stored, and how failures are handled.
For the component-level design see [architecture.md](architecture.md).

**Design rule:** *AI proposes evidence, rules calculate marks, faculty decide.* Gemini never assigns
marks. A deterministic Python engine computes marks from the faculty-approved rubric. No mark reaches a
student until faculty have reviewed every answer and published the result.

```
Faculty setup → material approval (+ RAG indexing) → answer-sheet upload → OCR / question mapping
→ faculty OCR confirmation → evaluation plan → RAG retrieval → Gemini TEXT evaluator (evidence only, two readings)
→ consensus judge → deterministic scoring + confidence policy → faculty review → publish → student result access
```

---

## Contents

- [Run locally](#run-locally)
- [The 12-step workflow](#the-12-step-workflow)
- [OCR extraction and confidence handling](#ocr-extraction-and-confidence-handling)
- [Reference retrieval](#reference-retrieval)
- [Evaluation plan generation](#evaluation-plan-generation)
- [Responsibilities: Gemini vs. deterministic scoring](#responsibilities-gemini-vs-deterministic-scoring)
- [Evidence and source tracking](#evidence-and-source-tracking)
- [Faculty review](#faculty-review)
- [Publishing and student result access](#publishing-and-student-result-access)
- [Failure handling and recovery](#failure-handling-and-recovery)
- [Gemini failure and why faculty must intervene](#gemini-failure-and-why-faculty-must-intervene)
- [Demo script (repeatable)](#demo-script-repeatable)
- [Data flow → tables written](#data-flow--tables-written)
- [Safety properties (covered by tests)](#safety-properties-covered-by-tests)
- [Known limitations and technical debt](#known-limitations-and-technical-debt)

---

## Run locally

All commands run from the **repository root**. Full details are in [backend/README.md](../backend/README.md).

```bash
docker compose up -d                          # PostgreSQL 16 + Qdrant (dev passwords, see docker-compose.yml)
cp backend/.env.example .env                  # repository-root .env; set GEMINI_API_KEY
python3 -m venv backend/.venv && source backend/.venv/bin/activate
pip install -r backend/requirements.txt
set -a; source .env; set +a                   # alembic and demo_seed read DATABASE_URL from the shell only
alembic -c backend/alembic.ini upgrade head
python -m backend.app.cli create-admin --email you@college.edu --name "Your Name"   # the first account
uvicorn backend.app.main:app --reload --port 8000   # the API itself loads ./.env automatically
cd frontend && npm install && npm run dev     # then open http://localhost:3000/faculty/workflow
```

Run the API as **one Uvicorn process with a single worker** (no `--workers N`, no several app instances against the
same database). Startup recovery assumes it; see [Known limitations](#known-limitations-and-technical-debt).

Without `DATABASE_URL` the app falls back to a local SQLite file, `./snaptix_dev.db` (development only).
Without `QDRANT_URL` retrieval is reported as `UNAVAILABLE` and evaluation says so; RAG is never pretended.

---

## The 12-step workflow

| # | Step | Actor | UI | API |
| --- | --- | --- | --- | --- |
| 1 | Assessment creation | Faculty | `/faculty/workflow` | `POST /assessments` |
| 2 | Question paper, model answer and rubric uploads | Faculty | `/faculty/workflow/[id]` | `POST /assessments/{id}/documents` (`kind=question_paper`, `model_answer`, `rubric`); edits via `PATCH /assessments/{id}/subquestions/{sqid}` |
| 3 | Reference material upload and approval | Faculty | `/faculty/workflow/[id]` | `POST /assessments/{id}/documents` (`kind=reference`, `notes`, `lecture_notes`, `pyq`); `POST /assessments/{id}/approve` |
| 4 | Answer-sheet upload | Faculty | `/faculty/workflow/[id]` | `POST /assessments/{id}/submissions` (`roll_no`, `student_name`, file) |
| 5 | OCR extraction | System | (automatic after upload) | `POST /submissions/{id}/process` |
| 6 | Faculty OCR confirmation | Faculty | Review page to inspect and correct text; **Confirm OCR & evaluate** in the review-page banner or on the assessment page | `PATCH /responses/{rid}/text`; `POST /submissions/{id}/confirm-ocr` |
| 7 | RAG-based reference retrieval | System | — | inside `POST /submissions/{id}/evaluate` |
| 8 | Gemini evaluation | System | — | inside `POST /submissions/{id}/evaluate` |
| 9 | Rubric-based scoring | System | — | inside `POST /submissions/{id}/evaluate` |
| 10 | Faculty review | Faculty | `/faculty/workflow/[id]/review/[sid]` | `GET /submissions/{id}`; `POST /responses/{rid}/review` |
| 11 | Result publishing | Faculty | Review page → **Publish final marks** | `POST /submissions/{id}/publish` |
| 12 | Student result access | Student | `/student/workflow` | `GET /students/me/results` |

Every endpoint needs a signed-in account (the session cookie, and on writes its CSRF token). Faculty endpoints need a
faculty account that is a member of the assessment; the student endpoint needs the student's own account. See
[backend/README.md](../backend/README.md#9-accounts).

### Step notes

1. **Creation.** Creates or reuses a `subjects` row by code, then an `assessments` row with status `DRAFT`.
2. **Core materials.** The question paper and model answers are split into subquestions (`Q1a`, `Q1b`, ...)
   by the same deterministic question-marker detector used for answer sheets. The rubric is parsed one
   criterion per line, for example `- Server replies SYN-ACK (2 marks) (partial credit)`. Lines without marks
   are ignored, never guessed. Faculty can edit question text, maximum marks, model answer and criteria.
   Any upload or edit returns the assessment to `DRAFT`. **A model answer needs a visible character**: spaces, zero-width
   and other invisible characters are not an answer. Emptying one is refused (422), and an uploaded one without visible
   text is skipped, which keeps the earlier one. Changing the maximum of a question that is already marked has
   its own rules: see [Changing the maximum marks of a marked question](#changing-the-maximum-marks-of-a-marked-question).
3. **Reference material and approval.** Reference documents are stored whole. Approval checks every
   subquestion: one with missing question text or a missing model answer is **not** approved. One with no rubric is
   approved but reported as "cannot be auto-graded". If a model answer saved by an earlier version is empty
   (`MODEL_ANSWER_EMPTY`), nothing is approved (422) and the question is named; until it is written, the AI proposes no
   marks for the question, its earlier AI marks cannot be accepted, and results with it cannot be published (409). Existing
   marks and published results are not changed. All reference documents are read **before** anything is
   approved. If one cannot be read, nothing is approved. The embedding service, which can take a minute, is asked before
   anything is locked, so uploads and reviews do not wait for it. Approved material is then indexed into Qdrant and
   the assessment becomes `MATERIALS_APPROVED`.
   Approvals of different assessments do not wait for each other (on SQLite, which has one writer at a time, they take
   turns). Two approvals of the same assessment run one after the other, and approving again adds nothing: the vectors are
   replaced, and the store of the older one-sheet tool skips texts it has. That store is filled only after the approval was
   saved. If the database gives up waiting for another change (deadlock, lock timeout), the reply is 503, nothing is
   approved, and the approval can be repeated.
4. **Answer-sheet upload.** Allowed only after approval. PDF, Word (`.docx`), PNG and JPEG are accepted ([what is read](multimodal-ingestion.md)); the file's content
   must match its extension (magic bytes), and the size must be under `MAX_UPLOAD_MB`. A student row is
   created from the roll number if needed. Re-uploading the same file for the same student is idempotent.
5. **OCR extraction.** Runs in the background. See [OCR extraction and confidence handling](#ocr-extraction-and-confidence-handling).
   The submission ends in `NEEDS_REVIEW` (or `FAILED`). **Evaluation does not start automatically.**
6. **Faculty OCR confirmation.** Faculty open the review page, compare the extracted text with the page image,
   and correct it where needed (**Save correction**). Each correction is audited with the previous text. Saving
   only saves: it does not start evaluation. While the OCR is unconfirmed, the review page shows an
   **"OCR confirmation required"** banner. Faculty then click **Confirm OCR & evaluate** (in that banner, or on the
   assessment page). Evaluation is refused until `submissions.ocr_review_confirmed` is true, and any later text
   correction resets it to false. A refused request returns HTTP 422 with the reason, which the UI displays.
   After a correction, only the corrected answers are re-evaluated; answers that were already evaluated are skipped.
7. **Retrieval.** For each response, scoped approved material is retrieved from Qdrant. See [Reference retrieval](#reference-retrieval).
8. **Gemini evaluation.** The TEXT evaluator asks Gemini for a status and quoted evidence per rubric criterion.
   No marks are requested. It reads each answer twice, separately, and the consensus judge compares the readings. See
   [Two readings and the consensus judge](#two-readings-and-the-consensus-judge).
9. **Scoring.** `assessment_engine` converts statuses into marks; `policy` decides the confidence band and
   whether review is mandatory. The submission returns to `NEEDS_REVIEW` with AI-proposed marks.
10. **Faculty review.** Faculty accept, modify or reject each answer. See [Faculty review](#faculty-review).
11. **Publishing.** Allowed only when every answer has been reviewed.
12. **Student access.** Students see only published, faculty-final marks.

---

## OCR extraction and confidence handling

Implemented in `submission_service.process_submission`, using `ocr_service` (PaddleOCR 3.x),
`segmentation_service` and `pipeline_service.build_answer_evidence`.

1. The stored file is read first. If it is missing or its path is invalid, the submission becomes `FAILED`
   with a recovery message. The whole sheet is read before any stored answer is touched.
2. PDF pages are rendered to images (pypdfium2); an image file is one page. A Word document gives its typed text and pictures.
3. Each page is OCR'd. Preprocessing (upscale, autocontrast, optional denoise) applies only to the copy given
   to the OCR engine. Lines are sorted into reading order, and results are cached by image hash.
4. The page text is segmented at the markers of **every** subquestion of the assessment, giving a mapping confidence
   per segment. Text under the marker of an unapproved question is therefore never added to its neighbour; it gets no
   answer row and no marks, and the audit entry `submission.extracted` names it in `not_approved`.
5. Per-answer OCR confidence and the answer's bounding box are computed.
6. The answers are stored in one short transaction that holds the submission and the assessment, for the questions
   approved at that moment. If the approval was withdrawn meanwhile, nothing is stored and the sheet becomes `FAILED`
   ("waiting for approval"). One `student_responses` row is written per approved subquestion:

| Field | Value |
| --- | --- |
| `text` | Mapped answer text (joined across pages) |
| `ocr_confidence` | Mean OCR confidence of the answer's lines across pages |
| `mapping_confidence` | Minimum mapping confidence across pages, capped at 0.5 when an expected subquestion was not found (below) |
| `region_ref` | `{"regions": [{"page": n, "bbox": [...]}]}` |
| `needs_review`, `review_reasons` | See below |

| Review reason | Trigger | Default threshold |
| --- | --- | --- |
| `ANSWER_NOT_FOUND` | No text mapped to the subquestion | — |
| `LOW_OCR_CONFIDENCE` | `ocr_confidence < CONF_OCR_FLAG` | 0.80 |
| `UNCERTAIN_QUESTION_MAPPING` | `mapping_confidence < CONF_REVIEW_RECOMMENDED` | 0.75 |
| `EARLIER_ANSWER_KEPT` | Another reading found no text for an answer that was already stored | — |
| `SHEET_READS_DIFFERENTLY` | Another reading differs from the stored answer that was kept | — |

**Missing question markers.** Answers are split at markers such as `Q1(b)`. If a marker is not read (faint
ink, an OCR error, or a student who left it out), that answer's text stays inside the answer before it and the
subquestion is reported `ANSWER_NOT_FOUND`. The extracted text cannot show whether the student skipped the
question or the marker was lost, or where the absorbed answer starts, so nothing is moved or guessed. Instead,
when any subquestion of the assessment is not found anywhere on the sheet, every detected answer on that sheet has its
`mapping_confidence` capped at 0.5 and is flagged `UNCERTAIN_QUESTION_MAPPING`. Marks are not affected. A
genuinely skipped question therefore also flags the other answers for review: the cost of never presenting a
possibly merged answer as a confident match (`answer_mapping.AnswerSheetMapper`).

Low confidence is **flagged, never penalised**: it routes the answer to review. Because OCR confirmation is
mandatory for the whole submission, every extracted answer is seen by faculty before evaluation regardless
of its confidence. Reprocessing is refused once any faculty review exists for the submission: the API answers
`409` with an explanation before any background work starts, and the existing answers, reviews and marks are kept.

**What another reading may change.** A stored answer is never lost because a sheet is read again:

- *Processing without `force`* skips a sheet that has a row for every approved question. If a question was approved
  after the sheet was read, only its answer is added (**Read missing answers** on the assessment page); this also works
  after reviews. Existing answers, evaluations, marks and reviews stay as they are, and the total covers the new
  question once it is reviewed. A published result must be unpublished first.
- *Retry of a `FAILED` sheet*, forced or not, does the same: it keeps what is stored and adds what is missing.
- *A forced reprocess* of an unreviewed sheet also replaces answers, but never a faculty correction, and never an
  answer for which the new reading finds no text (`EARLIER_ANSWER_KEPT`). The replaced text and proposed marks are
  kept in the audit entry `submission.answers_replaced`.
- An empty answer that nobody corrected or reviewed is filled in when a reading finds its text.

Every new reading resets OCR confirmation. A reading that fails or is interrupted changes no stored answer. Sheets that
lost an answer before this rule existed can be listed, without changing anything, with
`python -m backend.app.cli check-answers`. Processing is refused with `409` while
the submission is being evaluated or is already being processed. While it is `PROCESSING`, reviews, text corrections and OCR confirmation
are refused with `409` because the answers they would change are about to be replaced.

---

## Reference retrieval

Implemented in `rag_service`. At approval, only approved material is chunked (about 900 characters, 120 overlap),
embedded with Gemini (`EMBEDDING_MODEL`), and stored in Qdrant with payload metadata.

| Material | Retrieval scope |
| --- | --- |
| Subquestion text, approved model answer, approved rubric | That subquestion only |
| Approved `reference`, `notes`, `lecture_notes`, `pyq` documents | Whole assessment (`scope = "*"`) |

At evaluation, the query is the subquestion text plus the student answer. The Qdrant filter requires the same
assessment, `approved = true`, and a scope of this subquestion or `*`. **Material from another assessment can
never be retrieved.** Up to four chunks are returned and labelled `S1`–`S4`. Each is then compared with the database: a passage of
a document that is not approved, or of an earlier version of the question, its model answer or its criteria, is left out. The
index can be behind, because an approval also goes through when the vector store fails.

| `retrieval_status` | Meaning |
| --- | --- |
| `USED` | Chunks were retrieved and given to the evaluator |
| `NO_MATCH` | Nothing indexed or nothing matched |
| `UNAVAILABLE` | `QDRANT_URL` unset, Qdrant unreachable, or embedding failed |

On `NO_MATCH` or `UNAVAILABLE`, evaluation still runs against the approved model answer and rubric, the prompt
says `(no retrieved context)`, and the review page shows the status. It is never hidden.

---

## Evaluation plan generation

Implemented in `orchestrator.create_plan`. The plan is produced by **deterministic regular-expression rules,
not by an LLM**:

| Signal | Classified as |
| --- | --- |
| Question lists lettered options | `MCQ` |
| Answer contains code-like syntax | `CODE` |
| Question asks to draw, sketch, label, plot, etc. | `VISUAL` |
| Numerical or mathematical working | `MATH` |
| None of the above | `TEXT` |
| More than one signal | `MIXED` (TEXT is always attempted for the conceptual part) |

Each plan is stored in `evaluation_plans`, with one `evaluation_tasks` row per evaluator, its reason, attempts,
timestamps and error.

- **Choice questions** come first, whatever else the question says. If its options run a, b, c ... without a gap, the model answer is exactly
  one of them ("b", "(b) TCP", "TCP"), the rubric has one criterion and nobody asks for a reason, `choice_evaluator` compares the
  options by fixed rules: `SATISFIED` or `INCORRECT`, without the AI. An answer that is not clearly one option ("a or b", "b) UDP" where b
  is TCP, "C" where option a is the language C) gets no marks and the reason `OPTION_UNCLEAR`.
- **MATH and CODE** are read by the text evaluator with rules of their own if `WORKING_EVALUATION_ENABLED` is on (off by default). Every such
  answer is flagged `JUDGED_FROM_WORKING`.
- **Sums** such as "10 + 5 = 16" are calculated again by `arithmetic` in every answer. One that differs is shown to faculty (`SUM_DIFFERS`)
  and changes no marks: the student may be wrong, or a sign or power was misread.

Every other evaluator task is stored as
`NOT_IMPLEMENTED` with the reason "requires faculty marking"; no marks are simulated for it. An answer with only such
tasks has no AI marks (`ai_marks: null`, `no_evaluator: true`), never 0, and cannot be accepted: a person decides with
Modify or Reject. Re-evaluating supersedes the previous plan instead of deleting it.

Before running, the orchestrator blocks evaluation (plan `FAILED`, no proposed marks, mandatory review) if
the rubric is missing (`RUBRIC_MISSING`), the model answer is not approved (`MODEL_ANSWER_NOT_APPROVED`), or no
answer was found (`ANSWER_NOT_FOUND`).

### Two readings and the consensus judge

Four parts evaluate an answer. Only the semantic agent judges it. The retrieval agent asks a model too, for something else:
Gemini turns texts into embeddings (vectors), by which the search finds similar passages.

| Part | What it is | Where |
| --- | --- | --- |
| Question agent | Fixed rules that classify the answer and plan the evaluators | `orchestrator.classify_response`, `create_plan` |
| Retrieval agent | Scoped search in the approved material, by Gemini embeddings | `rag_service.retrieve` |
| Semantic agent | Gemini, asked twice in two separate calls for the same answer | `text_evaluator.evaluate` |
| Consensus judge | Fixed rules that compare the two readings | `consensus_judge` |

Both readings get exactly the same texts and the same prompt, and neither is told about the other. They **agree** when
every rubric criterion has the same status in both, after the usual validation. The confidence, the quotes and the
reasoning are not compared.

| Outcome | What happens |
| --- | --- |
| Both agree | One AI proposal, scored by the rules as before. For each criterion the less sure reading's evidence and confidence are used; the status, and so the marks, are the same in both |
| They differ on any criterion, or one contradicts itself | **No AI marks**: `ai_marks` is `null`, never 0, an average or one of the two. No criterion score is stored, the AI total is `null`, the answer is flagged `READINGS_DIFFER`, and Accept is refused (422). The review page shows both readings side by side and marks the criteria that differ; a person decides with Modify or Reject. Audit: `response.readings_differ` |
| Either reading fails | The evaluation fails as described under [Gemini failure](#gemini-failure-and-why-faculty-must-intervene): no marks, and it can be evaluated again. After a failed first reading the second is not attempted |
| The answer, question or model answer changes during either reading | Both readings are discarded (audit `evaluation.discarded_stale`) |
| An unexpected error in the software | Nothing of that answer is stored; it is flagged `EVALUATION_CRASHED`, the kind of error is in the audit log (`evaluation.failed`), and the other answers go on |

A disagreement is a finished evaluation: evaluating the sheet again skips it, so that nobody gets marks by trying until the
readings agree. It is read again when its text, question or model answer changes, or with `force=true` on the API. The
earlier disagreement then stays under **Evaluation runs**. Marks a person already decided are not changed by it.

Both readings are stored as two `evaluation_results` of the one TEXT task (`raw_output.reading` 1 and 2) with their own
`evidence` rows; the judge's finding is `evaluation_tasks.input_ref.readings_differ`.

**What this does not mean.** Two readings by one model are not two independent examiners. The same model with the same
prompt can make the same mistake twice, so agreement does not show that a judgement is right. It only finds answers on
which the model does not agree with itself. How often that happens has not been measured. A person still decides every mark.

**Cost.** Each answer needs two Gemini calls instead of one, so evaluation takes about twice as long and uses twice the
quota. `SECOND_READING_ENABLED=false` switches the second reading off: each answer is then read once, without a judge.
Disagreements already stored stay disagreements until the answer is evaluated again.

### When a question or model answer changes after marking

AI marks are a proposal for one answer, one question text and one model answer. Each evaluation records fingerprints of
all three.

| When | What happens |
| --- | --- |
| The change waits for approval | Evaluating a sheet that answers the question is refused (409) and changes nothing, forced or not. Until now it dropped the earlier AI marks. New notes alone do not stop an evaluation |
| The change is approved | The earlier AI marks stay visible, marked outdated (`ai_outdated`), and cannot be accepted (422). **Evaluate again** on the review page judges only those answers; the earlier run stays in the history |
| It changes while an evaluation runs | That answer's new marks are discarded (audit `evaluation.discarded_stale`), the earlier ones stay |
| A person had already decided the marks | The marks are kept, but publishing the result is refused (409) until a person decides them again; they may stay the same. The review page says what changed since (`changed_since_review`: question, model answer or the answer's text). A changed rubric (`criteria`) is shown there too but does not stop publishing: whether it should is a decision the owner of this policy has not made. A result that is already published stays as it is |

Putting the earlier text back makes the AI marks current again. The question's fingerprint is recorded since this rule
exists; earlier evaluations are compared by their model answer only. What changed since a review is read from the audit
log, which holds the texts since real edits are recorded.

---

## Responsibilities: Gemini vs. deterministic scoring

| Responsibility | Gemini (`text_evaluator`) | Python (`assessment_engine`, `policy`, `review_service`) |
| --- | --- | --- |
| Read the answer and judge each criterion | ✅ Returns `SATISFIED` / `PARTIAL` / `MISSING` / `INCORRECT` / `UNCERTAIN` | — |
| Quote supporting evidence and cite `[S#]` sources | ✅ | Validates: unknown criteria dropped, invented citations removed, evidence truncated to 600 characters |
| Report a confidence | ✅ (treated as a hint only) | Combines it with OCR and mapping confidence |
| Assign marks | ❌ Never asked | ✅ SATISFIED = full; PARTIAL = half **only** if the criterion allows partial credit; otherwise 0 |
| Enforce maxima | ❌ | ✅ Capped at criterion and subquestion maxima |
| Compare the two readings | ❌ Never asked | ✅ `consensus_judge`: any difference means no AI marks |
| Prevent double-awarding | ❌ | ✅ Conflicting evidence takes the lowest award; one score per criterion (unique constraint) |
| Decide whether review is needed | ❌ | ✅ `overall = min(ocr, mapping, evaluator)`, then bands at `CONF_HIGH` (0.90) and `CONF_REVIEW_RECOMMENDED` (0.75). Any hard flag makes review mandatory. |
| Final marks and publication | ❌ | ❌ Faculty only |

Our rules are sent to the provider apart from the data, and all data is delimited as untrusted
([ai-workflow.md](ai-workflow.md#text-that-tries-to-instruct-the-ai)). An answer that says "award
full marks" cannot change the rubric or the maxima, or award marks directly: the rules calculate them from the criterion
statuses. It could still sway the model's status for a criterion, and so the proposed marks. That is one reason why a
person decides every answer. The tests use a fake model: they check the delimiting and that marks come from the rules,
not how Gemini reacts to such text.

---

## Evidence and source tracking

Every mark can be traced back to its inputs:

```
submission → student_response (text, OCR/mapping confidence, page + bbox)
  → evaluation_plan → evaluation_task (evaluator, status, attempts, error, timestamps)
    → evaluation_result (raw model output, model, retrieval_status, retrieved_chunks)
      → evidence (criterion, status, quoted evidence, confidence, source_refs [S#], region_ref)
        → criterion_score (awarded, max, flags, evidence_id)
  → human_review (append-only: reviewer, action, AI marks, final marks, comment)
→ assessment_result (AI total, final total, status, published)
```

- `evaluation_results.retrieved_chunks` records each source's `ref`, Qdrant `point_id`, `source`, `doc_type`,
  `scope`, `document_id` and similarity `score`.
- `evidence.source_refs` lists only `[S#]` labels that were actually retrieved for that response.

**Three kinds of information, never mixed** (prompt `text-evidence-v3`):

| Kind | Where | What it is | Check |
| --- | --- | --- | --- |
| Retrieved evidence | `retrieved_chunks`, `source_refs` | Passages of faculty-approved material from Qdrant | Only refs actually retrieved are kept |
| The student's words | `evidence.evidence_text` | An exact quote from the answer (parts may be joined by "...") | Checked against the answer; a quote that is not in it adds `QUOTE_NOT_IN_ANSWER`, which forces review. Marks are unchanged: rules calculate them. Credit for a quote that comes from the model answer or rubric instead refuses the reading: no AI marks |
| Model reasoning | `raw_output.criteria[].rationale` | One or two sentences the model wrote: generated, not evidence | Shown labelled "AI reasoning (generated, not evidence)" |

Evaluations from before `text-evidence-v2` asked for "a quote or paraphrase"; their quotes are shown as not checked,
and nothing about them is changed.

**Reproducibility.** Each evaluation stores, in `raw_output.provenance`: the model name (also in
`evaluation_results.model`), the prompt version and the SHA-256 of the exact prompt, SHA-256 fingerprints of the answer
and of the model answer, the rubric criteria used, the retrieval status and refs, the OCR confidence and the time.
Re-evaluating keeps the earlier plans (superseded); the review page lists every run under **Evaluation runs**. Gemini's
output is not deterministic, so the same inputs can give a different proposal: the fingerprints show whether the
inputs were the same, and faculty decide every mark.
- `audit_logs` records every state change, including `assessment.created`, `document.uploaded`, `subquestion.edited`,
  `subquestion.max_marks_changed`,
  `assessment.approved`, `submission.uploaded`, `submission.extracted`, `submission.failed`, `response.text_corrected`
  (with the previous text), `submission.ocr_review_confirmed`, `plan.created`, `response.scored`, `response.readings_differ`, `review.accept`,
  `review.modify`, `review.reject`, `result.published`, `result.unpublished` and `result.republished`. View them with `GET /assessments/{id}/audit`.

The review page shows the page image, extracted text, each criterion with its evidence and status, the
retrieved sources with document type and score, OCR, mapping and evaluator confidence, the review reasons, and
the evaluation plan with its tasks.

---

## Faculty review

Implemented in `review_service.record_review`:

| Action | Final marks | Requirements |
| --- | --- | --- |
| `ACCEPT` | The AI-proposed marks | The answer's current text has been evaluated (422 before evaluation, or after a correction until it is evaluated again), against the present question and model answer, and its two AI readings agree |
| `MODIFY` | `final_marks` supplied by faculty | Must differ from the AI proposal, if there is one that can be accepted; comment required |
| `REJECT` | `final_marks` if supplied, otherwise 0 | Comment required |

Final marks must be between 0 and the question's maximum marks. That maximum is the same for every student, whether the AI
evaluated the answer or not. A rubric that adds up to less limits what the AI can propose, not what a person can give;
the assessment page warns about the difference. A question that states no maximum is out of its rubric's total, also when
the AI evaluation failed, proposed no marks or never ran. With neither, there is nothing to give marks out of: marking the
answer (422) and publishing the sheet (409) are refused until the owner sets the maximum or writes the rubric. Results
published before these rules, out of a smaller maximum, stay as the student saw them and are listed by `check-marks`.
A review is saved only for the texts the page showed (`texts_version`): if the question, the model answer or the answer's
text has changed since, it is refused (409), whatever the action. Accept saves only the AI marks the page showed (`ai_marks`): if an evaluation or a correction has changed or removed them,
also while the review is being saved, it is refused (409) and nothing is saved.
The page keeps unsent marks, comments and corrections for each answer and marks its tab "not sent".
Reviews are **append-only**: the AI result is never
overwritten, and the latest review defines the final marks. Each review writes an audit row and recomputes the
submission totals. When every answer has been reviewed, the result becomes `FINAL` and the submission `FINAL`.

### Changing the maximum marks of a marked question

A review records the question's maximum it was given out of (`human_reviews.max_marks`) and counts only while the
question still has it. "4 out of 4" is impossible out of 3, and "2 out of 4" is another judgement than "2 out of 3", so
a person decides again. SNAPTIX never converts, lowers or removes a mark.

- Once faculty or the AI marked an answer to the question, only the owner can change its maximum, with a reason
  (`marks_reason`, at most 500 characters; 422 without). The audit row `subquestion.max_marks_changed` holds both
  values, the reason and the submissions concerned.
- It is refused with 409 while a published result contains the question. Unpublish those results first, with a reason.
- A question paper that states another maximum for a marked question is refused as a whole (409): an upload has no
  reason. Change the maximum on the question.
- If the question states no maximum, a rubric with another total would change it too, so that is refused (409) in the
  same way. Set the maximum on the question first.
- The answers go back to review: the result is no longer `FINAL` and cannot be published. The review page shows the
  earlier marks and what they were out of. Putting the old maximum back makes the earlier review count again.
- If the AI's criteria add up to more than the new maximum, its proposal is limited to it and the page says so.
- Marks sent from a page that still shows the old maximum are refused (409): the page sends the `max_marks` it shows.
- Publishing checks every question and both totals again, whatever changed them.

Reviews from before migration `0008` have no recorded maximum. They count while their marks fit; when the maximum is
next changed, the one valid until then is recorded on them.

`python -m backend.app.cli check-marks` lists results whose marks do not fit their questions, published ones included.
`check-results` lists students with more than one published result in an assessment (earlier versions allowed it; both stay
visible until the owner unpublishes one) and final marks from accepting an evaluation that judged nothing. Both only read.
It only reads. A published one stays as the student saw it until someone unpublishes it with a reason.

---

## Publishing and student result access

`POST /submissions/{id}/publish` is refused unless the result is `FINAL` (every answer reviewed), while the sheet
is being processed or evaluated, and while the question, model answer or text of an answer differs from what its marks were
[decided from](#when-a-question-or-model-answer-changes-after-marking). Publishing sets `assessment_results.published = true` and writes a `result.published`
audit row. Publishing an already published result changes and records nothing.

**A published result is locked.** Every change to its answers or marks is refused with 409: reviews (accept, modify,
reject), OCR text corrections, re-evaluation and re-extraction. (OCR confirmation of a fully reviewed sheet was already
refused, with 422.) The check is in the
services, after the submission row is taken, so it holds for every route and cannot race with publishing. The questions
themselves are locked too: see [Published content is locked](#published-content-is-locked).

**Corrections** go through an explicit unpublish:

1. `POST /submissions/{id}/unpublish` with `{"reason": "...", "message": "..."}` (both required, at most 500 characters).
   Owners only: a grader who may publish cannot unpublish. It writes `result.unpublished` with the reason and the total
   at that moment. Reviews and marks are kept as they are.
2. The student gets a [notice](#notices-to-students) with the message, never the reason, which is internal. They now see no
   result for it (not the old one, not a partial correction).
3. Faculty correct it as usual (review again; the earlier reviews stay in the history).
4. `POST /submissions/{id}/publish` again. It writes `result.republished` with the new total and the total when it
   was unpublished. Only then does the student see the corrected marks.

`GET /students/me/results` returns, for the student record linked to the signed-in account, only published results:

- Assessment title, final total and maximum total.
- Per question: subquestion ID, question text, final marks, maximum marks, the latest faculty review comment,
  and the rubric criteria descriptions with their maximum marks.

AI-proposed marks, raw evidence and unpublished results are never returned to students.

### When uploads stop because of the faculty

Open uploads are interrupted when approved marking material changes, which withdraws the approval, and when the owner
hides questions that students were answering. Students must not lose that time (`services/upload_pause.py`):

| | |
| --- | --- |
| **Start** | The first of these while uploads work: switched on, approved, and before the deadline. Later changes do not start it again. Students get one notice; the page and the refused upload say why. The owner is warned before saving |
| **End** | Uploads work again: approved, hidden questions shown again, uploads switched on. An approval never switches uploads on that the owner switched off |
| **Deadline** | In the same transaction it moves by all the time lost and by at least 60 minutes, and at least 60 minutes are then left. Whole minutes, rounded up. Students get a notice with it |
| **Audit** | `assessment.uploads_paused` (since when), `assessment.uploads_resumed` (both deadlines, students told) |

Without a deadline there is nothing to move. A deadline that had already passed stays. If the owner sets a new deadline
during an interruption, only the time after that counts; one set in the same request that ends it is taken as it is.
While questions are hidden but approved, sheets are still accepted until the old deadline. Received sheets are never touched.

### Correcting the instructions

Instructions decide what a complete answer is, so they are fixed for students who have answered under them. Once a student
has submitted their own sheet, or while the questions are locked, the ordinary change is refused (409). The owner then
corrects them with a reason: `POST /assessments/{id}/instructions/corrections`.

- Every assigned student gets a notice with the reason and both texts. The audit row is
  `assessment.instructions_corrected`.
- No answer sheet, mark, review or result changes.
- The owner must decide whether students who have answered may send a new sheet, and until when (`replacements_until`, or
  null). Each of them on the roster then gets a [permission](#replacing-an-answer-sheet). Students whose result was ever
  published are named to the owner instead, who decides for each.
- While a result is published a correction is refused: unpublish it with a reason first.
- Members read every version, from the original on, at `GET /assessments/{id}/instructions`. It is built from the audit
  log, so there is no second copy that could differ.

**Each sheet keeps its task.** `submissions.task` records the questions and instructions in force when the sheet was
uploaded, whether students had been shown those questions, and who uploaded it. It is never changed. The review page shows
it, and warns if the instructions were changed since. Older sheets say "not recorded": SNAPTIX does not guess.

### Replacing an answer sheet

A student has one answer sheet. A second one is refused for students and faculty alike (409), unless the owner permitted
it (`services/replacements.py`, table `replacement_permissions`):

1. **Unpublish** a published result, with a reason. A permission is refused before that.
2. **Permit** one new sheet with a reason and a closing time: `POST /assessments/{id}/students/{roll_no}/replacement`. The
   student gets a notice. General uploads may stay closed. Until it is used, over or withdrawn (`DELETE`, with a reason),
   the present sheet cannot be published.
3. **Replace.** The student uploads the sheet, or the owner does. The same checks apply as for a first one: questions and
   instructions as shown on the page, approval, file type. The identical file replaces nothing.
4. **Review and publish** the new sheet like any other.

The first sheet stays with its answers, marks, reviews and task. It is labelled "Replaced", is locked, leaves the marking
queue and can never be published. If the permission is not used, the first sheet counts as before. Its closing time moves by
the time lost [when uploads stop](#when-uploads-stop-because-of-the-faculty). Audit: `submission.replacement_permitted`,
`submission.replaced` (both sheets), `submission.replacement_withdrawn`, `_paused`, `_resumed`.

Two sheets of one student from before this rule stay as they are, because nobody recorded whether one replaced the other.
Only one of them can be published at a time.

### Notices to students

`student_notices` has one row for each student and event: the questions were hidden, the student was removed from the
roster, uploads were paused or opened again, the instructions were corrected, a result was unpublished, or something about
a new sheet changed. It is written in the transaction of the
change and its audit row, so none exists without the others. Everyone
assigned the assessment at that moment is told; SNAPTIX does not record who opened the questions. Students read their own
notices on their dashboard and on the assessment (`GET /students/me/notices`), with the faculty's reason as plain text and
without faculty names, accounts or audit data. No route changes or deletes a notice. It proves that a notice was issued,
not that it was read, and SNAPTIX sends no email about it.

### Published content is locked

What students were shown must not change under them. An assessment counts as **published** while any of these is true:

- **a result is published**: any student's result in this assessment;
- **the questions are shown**: `questions_visible` is on and the materials were approved at least once;
- **shown questions were answered**: they were shown at some time, and the assessment has an answer sheet, uploaded by
  the student or by faculty. This one is permanent: hiding the questions or unpublishing does not lift it.

The assessment's status does not matter: new material returns it to `DRAFT`, and that does not lift the lock. Until
the first approval, and while none is true, everything is editable as before.

| Change | Result published | Questions shown, or shown and answered |
| --- | --- | --- |
| Question or subquestion text, maximum marks | **Locked** | **Locked** |
| New question paper, or past paper (`pyq`: it sets question text too) | **Locked** | **Locked** |
| Adding a question (a model answer or rubric upload that names a new one) | **Locked** | **Locked** |
| First model answer of a question that has none (approval would then show it) | Editable | **Locked** |
| Instructions for students, also once a student has submitted their own sheet | **Locked** | [Corrected](#correcting-the-instructions) with a reason |
| Rubric criteria (students see them with a published result) | **Locked** | Editable, unless graded answers use them |
| Existing model answers; reference and lecture notes; approving again | Editable | Editable |
| Showing or hiding the questions, opening uploads, the deadline | Editable | Editable |
| Roster, members, answer sheets; review and publishing of other results | Editable | Editable |

A locked change is refused with 409, a message that says why and how to correct it, and nothing is changed: a request
that mixes locked and permitted fields is refused whole. Sending a locked field with its present value is not a change,
and uploading the identical file again is still ignored as a duplicate. The title and subject have no edit route.

**To correct a question before anyone has answered it**, stop showing the questions, edit, approve and show them again.

**Shown questions stay visible.** What students see is a list of its own (`assessments.shown_questions`), filled when
the owner shows approved questions. New marking material returns the assessment to `DRAFT`, but students keep reading the
same questions. Only the owner hiding them empties the list. Corrected questions are never shown before their approval.

**Hiding questions that students see needs a reason** (`hide_reason`, 1 to 500 characters, else 422 and nothing changes),
with or without answers. Every assigned student gets a [notice](#notices-to-students) with it. The audit row
`assessment.student_access_changed` records it, the question ids and the number of students told. Answer sheets, marks,
reviews and published results are not touched.

A student may have the page open meanwhile. An answer sheet is accepted only for the questions its student was shown:
the assignment names their version (`questions_version`), the upload sends it back, and a sheet for an older version is
refused (409, nothing stored, the one upload not used up). The student reloads, checks the answers against the corrected
questions and submits again. If corrected questions are still hidden, sheets are refused until they are shown. Hiding
unchanged questions, for example when an exam ends, refuses nobody.

The instructions are checked in the same way (`instructions_version`), because they can decide what a complete answer is
("answer any two"). They are a version of their own: students see them even while no questions are shown, and faculty may
then change them. Changing the deadline, the roster, or opening and closing uploads refuses nobody.

**A sheet that faculty upload** names no version: only the person holding it knows which questions it answers. If
students were ever shown other questions than the present ones (`questions_changed_since_shown`), the upload is refused
(409) until faculty confirm that the sheet was written for the present questions. The confirmation is asked for each
sheet and recorded in `submission.uploaded`. A sheet written for the earlier questions belongs in a separate assessment.

**After students have answered shown questions they cannot be corrected**: the answers and marks would stand under a
question nobody was asked, so the question stays as it was asked. If it was wrong, correct the marks instead:

1. If the result is published, unpublish it with a reason (`result.unpublished`). The student sees no result meanwhile.
2. Review the affected answers again (`MODIFY` with a comment that names the mistake). Earlier reviews stay in the history.
3. Publish again (`result.republished`, with the old and the new total). The student sees the comment and the new marks.

To ask a corrected question, create a new assessment.

**Questions that were never shown** (a paper exam whose sheets faculty upload) are faculty's transcription, so they
stay correctable after sheets arrive. Once a result is published, unpublish every published result first, each with a
reason. Reviews and marks are kept.

This is the difference between the two ways of running an assessment:

| | Paper exam | Online assessment |
| --- | --- | --- |
| What students answered | The printed paper, outside SNAPTIX | The questions SNAPTIX showed them |
| Setting | "Show questions" never switched on | "Show questions" switched on, now or earlier |
| The questions in SNAPTIX are | Faculty's transcription of the paper | The question paper itself |
| Correcting them before any sheet arrives | Yes | Yes, after hiding them |
| Correcting them after a sheet arrives | Yes, to match the printed paper; after grading, check the marks again | No: correct the marks, or create a new assessment |
| Sheets faculty upload | No confirmation | Confirmation, if the questions changed after students saw them |

SNAPTIX cannot see the printed paper, so for a paper exam faculty are responsible for the transcription matching it.
Every edit is in the audit log.

Whether questions were ever shown is read from the audit log, which records every approval and change of the setting.

### Saving and the audit log

A save is compared with what is stored. If nothing differs, nothing happens: no audit row, no new approval, and
students keep their questions and uploads (`{"changed": false}`). Otherwise the assessment returns to `DRAFT` until it is
approved again, and `subquestion.edited` records only what changed, with the old and new value:

```json
{"full_id": "Q1a", "changes": {"max_marks": {"from": 4.0, "to": 5.0}}}
```

`document.uploaded` records the same per question for content an upload replaced. Uploading the identical file again is
ignored; a different file is new material and needs approval, even if its questions read the same. Rows from before this
was introduced have no `changes`.

Two things to know:

- New model answers or notes still need approving again. Until then the assessment is in `DRAFT`: students see the same
  questions as before, but their uploads are [paused](#when-uploads-stop-because-of-the-faculty).
- The older `/materials/approve` and `/handwritten/evaluate` routes write only to the in-memory knowledge repository
  used for retrieval. They cannot change the questions students see, so they are not locked. Like the workflow, they and
  `/evaluation/evaluate` refuse a model answer without visible text (422), so the AI is never asked to judge against nothing.

**Restarts and updates.** The versions are computed from the stored content, so a restart changes nothing: an open page
can still submit, and an outdated one is still refused. A page opened before an update that introduced or changed a
version check is refused once and works after a reload; nothing is lost. Update outside an exam where possible.

The check is in the services (`services/content_lock.py`), so it holds for every route. It takes the assessment row
first, as publishing a result, showing the questions and receiving an answer sheet do, so a change cannot slip in while
one is under way. A sheet that arrives during an edit is refused (422) until the edited questions are approved.
`GET /assessments/{id}` returns `content_lock`, which the assessment page uses to disable the locked fields.

### Students: assigned assessments and their own uploads

A student is **assigned** an assessment when its owner puts the roll number on the roster (assessment page →
**Students**), or when it has an answer sheet in it. Owners decide, per assessment, what roster students get. Every
setting is off for existing and new assessments:

| Setting | Off (default) | On |
| --- | --- | --- |
| Instructions | Not shown | Shown to roster students; [locked](#published-content-is-locked) once published |
| `questions_visible` | No questions | Approved question text and maximum marks: never model answers, rubrics or reference material |
| `student_uploads_open` | Only faculty upload sheets | A roster student uploads their own sheet once, while the materials are approved and before `uploads_close_at` |

A student's upload goes through the same checks as a faculty upload (type, content, size). OCR runs in the background,
then the sheet waits for faculty OCR confirmation like any other: nothing is evaluated or shown to the student until
faculty publish. Students see their sheet's status in plain words ("Received", "Being marked by your faculty",
"Result published"), never internal errors, confidences or AI marks. A second upload is refused (409): faculty can
upload a replacement.

**Removing a student from the roster needs a reason** (else 422), and the student gets a notice. Without an answer sheet
they can no longer open the assessment. With one, the sheet, its answers, reviews, marks and published result stay, and
the student still sees them. A sheet that arrives at the same moment either comes first and stays, or is refused. Adding
the roll number again restores the access.

Roster changes and setting changes are audited (`roster.added`, `roster.removed`,
`assessment.student_access_changed`); `submissions.submitted_by_user_id` records who uploaded each new sheet.

---

## Failure handling and recovery

| Failure | What the system does | How to recover |
| --- | --- | --- |
| Upload rejected (wrong type, content mismatch, empty, too large, not approved yet) | HTTP 422 with a reason; nothing stored | Fix the file or approve materials first |
| Reference document unreadable at approval | HTTP 422; nothing approved, nothing indexed | Re-upload the document, or ensure OCR is available for scanned PDFs |
| Rubric replacement after grading | HTTP 409; grades and reviews preserved | Adjust marks through faculty review |
| OCR engine not installed, invalid image | Submission `FAILED` with the error. Every stored answer, evaluation, mark and review is kept | Fix the cause, then **Retry** (`POST /submissions/{id}/process`), which keeps the stored answers and adds missing ones |
| Processing requested while the materials wait for (re-)approval | HTTP 409 "waiting for approval"; the sheet and its answers are untouched. A student's upload is still received and stays `UPLOADED` | Approve the assessment, then process the sheet |
| Publishing while an approved question was never read from the sheet, or an answered question is no longer approved | HTTP 409 naming the question; nothing is published | **Read missing answers** and review them, or approve the assessment; then publish |
| Stored answer sheet missing from disk | Submission `FAILED`: "Answer sheet file is missing from storage..." | Re-upload the identical file for the same roll (restores it), then **Retry** |
| Unexpected error during background processing | Logged; the transaction is rolled back and the submission set from `PROCESSING` to `FAILED` | **Retry** |
| Processing (forced or not) requested while the submission is `EVALUATING` | HTTP 409: "Not processed: this submission is being evaluated right now... Nothing was changed..."; nothing is scheduled | Wait until the status leaves `EVALUATING`, check the results, then reprocess with `force` if the sheet really must be extracted again |
| Processing requested while the sheet is already `PROCESSING` | HTTP 409: "This answer sheet is already being processed..."; nothing new is started | Wait for processing to finish, then review and confirm the extracted answers |
| Review, text correction, OCR confirmation or evaluation while the sheet is `PROCESSING` | HTTP 409; nothing is saved or scheduled | Wait for processing to finish; then confirm, evaluate and review the new answers |
| Server restarted during processing | At the next start, submissions left `PROCESSING` are set to `FAILED` ("interrupted", audit `submission.processing_interrupted`). Processing commits only when it finishes, so the previous answers are kept. This holds only with a single worker (see Known limitations) | **Retry** |
| Wrong OCR text | Correction saved; OCR confirmation reset; review page shows the confirmation banner | Click **Confirm OCR & evaluate**; only the corrected answers are re-evaluated |
| Evaluation requested on unconfirmed or unextracted OCR | HTTP 422 with the reason; nothing is evaluated | Confirm the OCR (or process the sheet) first |
| Text correction (or OCR confirmation) while the submission is `EVALUATING` | HTTP 409: "This answer was not changed: the submission is being evaluated right now..."; nothing is saved | Wait until the status leaves `EVALUATING`, then save the correction again, re-confirm and evaluate |
| Evaluation requested while a question of the sheet waits for approval | HTTP 409: "Not evaluated: Q1a was changed and is waiting for approval..."; earlier AI marks are kept | Approve, then evaluate again |
| Evaluation requested while one is already running | HTTP 409; no second run is scheduled | Wait for the running evaluation to finish |
| Qdrant or embeddings unavailable | Retrieval `UNAVAILABLE`; evaluation continues without context, and this is shown | Start Qdrant and approve again to re-index |
| Gemini unavailable or invalid output | See next section | See next section |
| The two AI readings of an answer differ | No AI marks, flagged `READINGS_DIFFER`, Accept refused; both readings are shown | Compare them with the sheet and decide with **Modify** or **Reject** and a comment |
| One response fails unexpectedly | Its transaction is rolled back, logged and counted as failed; other responses continue; the submission still leaves `EVALUATING` | Evaluate again |
| An answer's text changed while it was being evaluated (only possible if the `EVALUATING` guard was bypassed) | That answer's result is discarded, never stored; audit `evaluation.discarded_stale` | Re-confirm and evaluate again |
| Server restarted during evaluation | At the next start, submissions left `EVALUATING` are released to `NEEDS_REVIEW` (audit `submission.evaluation_interrupted`); answers already evaluated keep their results | Evaluate again; only unfinished answers re-run |

---

## Gemini failure and why faculty must intervene

**What happens.** `evaluation_service._call_gemini` retries transient failures (HTTP 429, 500, 502, 503,
504, timeouts) up to `GEMINI_MAX_RETRIES` times (default 2, never more than 5) with 1 s, 2 s, … backoff. Permanent
errors (missing or invalid key, malformed request, invalid model) are not retried. Each request times out after
`GEMINI_TIMEOUT_MS` (default 60 s). If the call still fails, or Gemini's answer is malformed (not JSON, the wrong
shape, an invalid status or confidence, a rubric criterion left out, or empty):

1. The TEXT task is marked `FAILED`, with a safe error message and the attempt count. The plan is `FAILED`.
2. **No marks are stored**: no criterion scores, and the answer's AI marks are `null`, never 0. The submission's AI
   total is `null` too, never the sum of only the answers that worked.
3. The response is flagged `EVALUATOR_FAILED`, which forces `REVIEW_MANDATORY`.
4. If the provider itself failed (timeout, quota, 429, 5xx, missing key), the rest of that run does **not** call it
   again: the remaining answers fail at once with "Not attempted: the AI provider failed earlier in this run". An
   outage or an exhausted quota therefore costs at most one answer's attempts, not every answer's. Malformed output
   is per answer: the next answer is still evaluated.
5. The submission returns to `NEEDS_REVIEW`. An answer that was not found, or has no approved rubric, is blocked the
   same way: `FAILED`, no marks.

**A person must resolve it.** A failure is not a judgment of the student's answer, so:

- **Accept is refused** (HTTP 422, and disabled on the review page): there are no AI marks to accept.
- **Evaluate again** when the provider is back: **Confirm OCR & evaluate** on the assessment page (or
  `POST /submissions/{id}/evaluate`). Answers whose plan is already `DONE` are skipped; only failed ones re-run.
- **Or decide by hand**: **Modify** with the marks and a comment, or **Reject** (0 marks) with a reason, for example
  "no answer on the sheet". The review records that the AI proposed nothing (`ai_marks: null`).
- Publishing is refused until every answer has been reviewed, so no failure can reach a student; students never see
  AI marks at all, only published final marks.

**Data from earlier versions.** Before this rule, Accept on a failed evaluation recorded 0 marks, and so did Accept on an
answer without an AI evaluator (a calculation, code, a drawing, a choice). Such answers are
not changed automatically: the review page flags them ("These final marks came from accepting an AI evaluation that
judged nothing"), and a Modify with a comment replaces them, also after publishing (the student then sees the new marks,
and the audit log records the change).

---

## Demo script (repeatable)

On a separate demo database only; the full ten-step version, with accounts, is [DEMO.md](DEMO.md).

1. `python -m backend.scripts.demo_seed --owner <faculty email>` → writes `demo_assets/` (sample materials and a
   synthetic *printed*, not handwritten, answer sheet) and a **demo** assessment in `DRAFT`, owned by that account.
2. Sign in as that faculty account, open `/faculty/workflow` and the demo assessment.
3. Review the extracted Q1(a)/Q1(b), rubric criteria and marks (edit if you like) → **Approve materials**
   (this also indexes the approved material into Qdrant).
4. Upload the sheet with a roll number. OCR runs in the background; the status badge moves from `PROCESSING`
   to `NEEDS_REVIEW`.
5. **Open review** and check the extracted text against the page image; correct it if needed (**Save correction**).
6. Click **Confirm OCR & evaluate** in the review-page banner (or on the assessment page). The status moves through
   `EVALUATING` to `NEEDS_REVIEW` with AI-proposed marks, and the review page reports when evaluation has finished.
7. **Open review**: sheet page, extracted text, rubric criteria with evidence and sources, confidence, warnings,
   evaluation plan.
8. Accept, modify or reject each question (modify and reject need a comment) → **Publish final marks**.
9. Student side: the student account invited for that roll number signs in; `/student/workflow` shows published
   marks only.

---

## Data flow → tables written

| Stage | Tables |
|---|---|
| Create assessment | `subjects`, `assessments`, `audit_logs` |
| Upload materials | `documents`, `questions`, `subquestions`, `model_answers`, `rubrics`, `rubric_criteria` |
| Approve | approval flags on the above, `documents.index_status`; vectors in Qdrant |
| Upload sheet | `students`, `submissions` |
| OCR + mapping | `student_responses` (text, OCR/mapping confidence, page+bbox, review reasons) |
| Faculty OCR correction / confirmation | `student_responses.text`, `extraction_edited`; `submissions.ocr_review_confirmed`; `audit_logs` |
| Orchestrate | `evaluation_plans`, `evaluation_tasks` |
| Evaluate | `evaluation_results` (raw output, retrieved sources; one row per reading), `evidence` |
| Consensus judge | `evaluation_tasks.input_ref.readings_differ` |
| Score (Python engine) | `criterion_scores` (none if the readings differ), `assessment_results` |
| Faculty review | `human_reviews` (append-only; AI result is never overwritten), `audit_logs` |
| Publish | `assessment_results.published` |

---

## Safety properties (covered by tests)

LLM never computes marks; criterion/question maxima enforced; duplicate evidence can't double-award
(plus a unique constraint); AI marks stay proposals until faculty review; missing rubric / uncertain mapping /
evaluator failure / differing readings each force review; differing readings propose no marks
(`test_second_reading.py`); evaluator failure is recorded and a retry recovers;
evaluation is refused (HTTP 422) until faculty confirm the OCR text, and a text correction requires
re-confirmation before only the corrected answers are re-evaluated (`test_ocr_correction_reevaluation.py`);
student/document text is delimited as untrusted data.

---

## Known limitations and technical debt

- **Papers with a choice ("answer any two") are not supported.** Every approved question counts towards the total. The page
  says so where faculty create an assessment. The students' instructions can still say it, but no mark is calculated from them.
- Drawings, mathematical working and code have an AI evaluator only if it is switched on; otherwise they are labelled `NOT_IMPLEMENTED`
  (no marks simulated) and require faculty marking. How well the AI judges them has not been measured. Code is never run.
- A choice question with several right options, a reason or more than one criterion requires faculty marking.
- The two readings come from one model with one prompt. They are not independent examiners, and how often they differ, or
  agree on a mistake, has not been measured.
- Confidence thresholds (0.90 / 0.75 / OCR 0.80) are provisional, uncalibrated, and model confidence is only a hint.
- Handwriting accuracy is unvalidated: no genuine handwriting sample has been tested.
- Accounts are invite-only; there is no SSO. Codes are handed over by hand, or also emailed if a mail server is configured
  ([deployment.md](deployment.md#email-delivery-of-codes)); that is not tested against a real one.
- The pages show some statuses as the codes the API uses (`NEEDS_REVIEW`, `MATERIALS_APPROVED`, `INDEXED`), not in words.
- What is typed on the review page is kept while another answer of the same sheet is open, and only there: leaving or reloading
  the page loses it, after a warning.
- Page images are shown unannotated; bbox regions are stored but not overlaid.
- Technical debt: `GET /assessments/{id}/audit` scopes rows by resolving the assessment's current entities, because
  `audit_logs` has no `assessment_id` column. Force-reprocessing an unreviewed submission replaces its uncorrected
  `student_responses` (and their evaluation plans; the replaced text and proposed marks go to the audit log); their
  own audit rows stay in the database but no longer appear in
  that assessment's audit view. Fix later with an `assessment_id` column plus a backfill migration.
- Tests use fakes for Gemini/OCR/embeddings and SQLite; the CI `migrations` job exercises real PostgreSQL DDL,
  and the CI `backend` job runs the evaluation/processing/correction/review concurrency tests against a real PostgreSQL service
  (`test_evaluation_concurrency_postgres.py`, skipped locally unless `SNAPTIX_TEST_POSTGRES_URL` points at a scratch
  database). The CI `e2e` job runs the browser tests in `frontend/e2e` with the same fakes. A real Qdrant server and the real PaddleOCR
  (printed text) are tried in the workflow `real-services.yml`. No automated test uses the live Gemini, or real handwriting.
- Rubrics are not versioned: once any answer has been graded against a rubric, replacing it (edit or rubric
  re-upload) is refused with 409 so grading history is preserved. Changing it would need rubric versioning.
- Minor technical debt: a rejected document upload rolls back its database rows, but the file already written under
  `STORAGE_DIR` is left behind as an unreferenced orphan. Harmless; clean up later.
- `POST /submissions/{id}/evaluate` checks its preconditions (extracted, OCR confirmed, no question waiting for approval: 409) before returning `202`, so
  those refusals reach the client as HTTP 422. Failures during the evaluation itself are recorded per answer
  (task error, `EVALUATOR_FAILED`). `POST /submissions/{id}/process` likewise claims the submission before scheduling
  anything, refusing with HTTP 409 after faculty review or while it is being evaluated or processed. Failures during
  OCR itself are recorded on the submission (`FAILED` + error); an unexpected exception in the background task is
  logged and marks it `FAILED`.
- **Single Uvicorn worker only.** Background tasks are in-process, and startup releases every `EVALUATING` and
  `PROCESSING` claim, assuming they were left by a crashed process. Claims do not record which process owns them,
  so recovery cannot tell a dead worker's claim from a live one. Running several application workers (or instances)
  against one database is therefore **not supported**: a worker that starts while another is working releases that
  live claim. For evaluation, the per-answer text check still prevents a stale result from being stored, but
  corrections and reprocessing are no longer refused for the rest of that run. For processing, the sheet shows
  `FAILED` with an "interrupted ... answers were kept" message while its answers are in fact being replaced, and a
  **Retry** starts a second extraction that conflicts with the first (one of them fails on the unique constraint).
- Correcting text after every answer has been reviewed resets OCR confirmation, but a `FINAL` submission cannot be
  re-confirmed or re-evaluated; the review page says so, and marks are adjusted with **Modify**.
- While a submission is `EVALUATING`, text corrections, OCR confirmation, further evaluation requests and processing
  (forced or not) are refused (409). Faculty reviews are **not** refused during a run.
- The answer image is sent to Gemini only for drawings, and only with `VISUAL_EVALUATION_ENABLED`.
- `force=true` evaluates again whatever is stored. If the provider then fails, the earlier AI proposal is in **Evaluation runs**
  and no longer in the marks: nothing shows an old proposal as the result of a new run. Marks a person decided stay.
- A student sees results only for the student record linked at registration; the roll number on an uploaded sheet
  must match the invitation's (compared without regard to case or width).

### Future reliability work

- **Claim ownership for multiple workers:** record an owner (worker/instance id) and a heartbeat or lease on
  `EVALUATING` / `PROCESSING` claims, so startup recovery releases only claims whose owner is gone. Needs a schema
  change; required before running more than one worker.
- **Atomic replacement of extracted answers:** run OCR before touching the stored answers and replace them only once
  extraction has succeeded, so a failed forced reprocess keeps the previous answers.
