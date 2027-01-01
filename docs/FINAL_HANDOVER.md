# Final handover

31 December 2026. What has been verified, on which commit, and the exact actions that only people can take from here. This is the project's own check, **not an independent review**. The full classification is in the [final report](FINAL_PROJECT_COMPLETION_REPORT.md); how each run was repeated is in the [test report](test-report.md#results).

**Verified commit:** `b13c77444528cdbefe74a17b02a528faaf8fafbd`, the tip of `feat/completion`.

| Suitable for | |
| --- | --- |
| Demonstration | **Yes**, with made-up data |
| Academic submission | **Yes, after the team** checks the literature survey and completes the college's formal pages |
| A pilot with real students | **No** |
| Production | **No.** It has never run on a public server |

## What is verified on `b13c774`

Every figure here comes from a GitHub Actions run on this commit or from the source; nothing is assumed.

| Check | Result | Evidence |
| --- | --- | --- |
| Backend on SQLite | 2,751 passed, 0 failed, 1,268 skipped | CI run 53015149423 (job `backend`); equal on the development computer |
| Backend on PostgreSQL 16 and 17 | 1,217 passed (47 + 1,170), 0 failed, 3 skipped each | CI run 53015149423 |
| Migrations up, down, up, `alembic check` on PostgreSQL 17 | passed | CI run 53015149423 (job `migrations`) |
| Browser (Chromium, production build) | 141 passed, 0 failed | CI run 53015149423 (job `e2e`) |
| Real Qdrant 1.20.4 | 6 passed | Real services run 53015149457 |
| Real PaddleOCR 3.7.0, printed text | 8 passed, 2 skipped | Real services run 53015149457 |
| Real ClamAV 1.4.7 | 1 passed | Real services run 53015149457 |
| TypeScript, ESLint, `next build`, ruff, gitleaks | no error | CI run 53015149423 (job `static`, `frontend`) |
| Dependencies (`pip-audit`, `npm audit`) | one open advisory, accepted | Known-vulnerabilities run 53015149413 |

All twelve jobs passed at the first attempt. The one accepted advisory is in `PIL.ImageMath`, a Pillow module SNAPTIX never imports; the image services set a decompression-pixel limit and open only JPEG, PNG and WEBP. No fixed release exists yet; re-check when one ships. Details: [security audit](SECURITY_AUDIT.md#findings).

The evaluation workflow is a real LangGraph with saved state and a node that hands a low-confidence answer to a person. Marks are set by rules, never by the AI. The data-migration tool refuses a target that is not empty, works in one transaction it rolls back on any error, and checks every table's row count before it commits.

## What is not covered

- How well handwriting is read, and how well the default model `gemini-3.6-flash` judges real answers. No labelled sheets, no billing key.
- A public server, many users over a network, a real mail server.
- An independent review. This report is the project's own.

## Exact remaining human actions

These cannot be done from a tool that only reads and tests, and none has been done. In order:

| | Action | Who | For |
| --- | --- | --- | --- |
| 1 | Protect `main` ([how](release-checklist.md#2-protect-main-repository-owner-once)). It is **not protected now**; this is the recorded step before the first merge | Repository owner | Merge |
| 2 | Review the [exact commit](review-guide.md) `b13c774`, by somebody who did not write it | Team | Merge |
| 3 | Merge #85 into `release/candidate-1`, then #84 into `main`, with merge commits ([order](release-checklist.md#5-merge)). Both are open and mergeable | Repository owner | Merge |
| 4 | Read the sources of the [literature survey](literature-survey.md) and compare what is said about them | Team | Submission |
| 5 | Complete the college's formal pages (certificate, declaration, names) and its rule on help by an AI | Team, project guide | Submission |
| 6 | Rehearse the talk with two browsers and a clock ([guide](DEMO.md)) | Presenters | Demonstration |
| 7 | A Gemini key with billing, then the [six steps](gemini-verification.md#steps) | Repository owner | Pilot |
| 8 | Handwritten sheets with consent, marked by two faculty members | Team, project guide | Pilot |
| 9 | Compare the attainment method with the college's | Person responsible for OBE | Pilot |
| 10 | A server, its [incident plan](INCIDENT_RESPONSE.md) names, a contract for the AI service | College | Pilot |

## What must not change without the team

- `main` stays as it is until the owner protects it and merges; no tool merges it.
- The release train is #85 (`feat/completion` → `release/candidate-1`) then #84 (`release/candidate-1` → `main`). Leave both open for the human review above.
- Papers with a choice ("answer any two") are **not supported**; that decision stands.
- No change to a published mark or result without a person deciding and the student being told.
