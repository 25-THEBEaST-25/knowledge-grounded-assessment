# Test and security report

What was tested, on which commit, with which result, and what no test covers. How to repeat each run: [testing.md](testing.md).

- [Results](#results)
- [With the real services](#with-the-real-services)
- [CO, PO and PSO](#co-po-and-pso)
- [Security](#security)
- [Defects found on 30 and 31 December](#defects-found-on-30-and-31-december)
- [Not tested](#not-tested)

## Results

Commit `b13c77444528cdbefe74a17b02a528faaf8fafbd`, the tip of `feat/completion`, 31 December 2026, tested again in full by GitHub. After the completion round at `24e68a3`, pull requests #86, #87 and #89 added tests, a fresh-checkout guard and a migration tool, and #88 changed only documents; the figures below are from `b13c774`. At `24e68a3` the backend on SQLite was 2,744 passed and 1,259 skipped.

| Suite | Passed | Failed | Skipped | Services | Where |
| --- | --- | --- | --- | --- | --- |
| Backend on SQLite | 2,751 | 0 | 1,268 | AI, OCR and embeddings scripted | GitHub Actions, and the development computer |
| Backend, PostgreSQL 16 cases | 1,217 (47 + 1,170) | 0 | 3 | real PostgreSQL, the rest scripted | GitHub Actions |
| Backend, PostgreSQL 17 cases | 1,217 (47 + 1,170) | 0 | 3 | real PostgreSQL, the rest scripted | GitHub Actions |
| Migrations on PostgreSQL 17: up, down, up, `alembic check` | all | 0 | 0 | real PostgreSQL | GitHub Actions |
| Browser (Chromium, production build) | 141 | 0 | 0 | AI, OCR and embeddings scripted | GitHub Actions, and the development computer |
| Real Qdrant 1.20.4 | 6 | 0 | 0 | real Qdrant, embeddings are word counts | GitHub Actions |
| Real PaddleOCR 3.7.0, printed text | 8 | 0 | 2 | real OCR | GitHub Actions |
| Real ClamAV 1.4.7 | 1 | 0 | 0 | real scanner | GitHub Actions |
| TypeScript, ESLint, `next build`, ruff, gitleaks | no error | – | – | – | GitHub Actions |
| Known vulnerabilities (`pip-audit`, `npm audit`) | none but one, accepted | – | – | public databases | GitHub Actions |

Runs on `b13c774`: CI 53015149423, Real services 53015149457, Known vulnerabilities 53015149413. All twelve jobs passed at the first attempt. Environment: Ubuntu with Python 3.13 on GitHub; an Apple M5
with 16 GB, macOS and Python 3.13 here. The commands are in [testing.md](testing.md#running-them).

**Skipped:** on SQLite the cases for PostgreSQL and for real services, which the other rows run. The 3 on PostgreSQL and the 2 of PaddleOCR are cases that need two real services at once; no job runs them.
In the scripted suites the AI's replies are written by us: they show what SNAPTIX does with a reply, not how well Gemini judges.

## With the real services

A browser went through the whole [demonstration](DEMO.md) on 30 December 2026: from the invitation of the faculty member to PO attainment and the reports. LangGraph, PaddleOCR, the
search index (in memory) and SQLite were real, the names and printed answers made up.

| Run | Result |
| --- | --- |
| With `gemini-3.5-flash-lite` | Passed. 7 of 7 proposals equal the guide. For 2 answers the model was overloaded (503), and SNAPTIX proposed nothing. One answer is not on its sheet, so the AI was not asked |
| Without the AI | Passed. A person enters the marks; choice questions are compared by rules. All attainment figures are the same |
| Without the AI, on 31 December, after the changes of that day | Passed, all 11 steps and the second paper |
| A new copy of commit `e4c631d`, installed from nothing with the lock files, without the AI | Passed, all 11 steps |
| A recorded rehearsal, opened again without a key for the AI | Sign-in, results, original sheets, attainment and reports were there |

The marks, proposals and times are in [gemini-verification.md](gemini-verification.md). The **default model has not passed**: it judged two answers as the guide does and was overloaded for two.

## CO, PO and PSO

| Check | Result |
| --- | --- |
| A class of ten worked out on paper, with an absent student, an unpublished result, an unmapped question and a CO without questions ([table](obe-attainment.md#8-a-whole-class-by-hand)) | The pages and CSV files show the same figures |
| A second calculation in SQL and exact fractions, for classes made at random (`test_dashboard_against_database`) | Every figure of every page and file is the same |
| 11 rules changed on purpose, one at a time (for example `>=` to `>`) | A test noticed each of the 11 |
| Boundaries: a share exactly at a cut-off, a mark exactly at the target, rounding just below | Counted as the rule says |
| No student, no maximum, no strength, no published result, an answer without a decision | No figure and the reason. Never 0, never a division by zero |
| The demonstration, before and after the fifth sheet ([table](DEMO.md#what-is-prepared)) | As worked out by hand |

## Security

| Area | What was checked | Result |
| --- | --- | --- |
| Rights | Every route has a listed rule, and each rule is tested by calling the route (`test_route_policies`, `test_assessment_access`) | passed |
| Sign-in | Limits, session end, cookies, CSRF, invitations used twice (`test_accounts`, `test_invitations`) | passed |
| Uploads | Wrong type, damaged, too large, too many pages, unpacking to a huge size, parser that never ends (`test_security_hardening`, `test_multimodal_answers`) | refused with a reason |
| Downloads | Only for members of the assessment, sent as a download, with `nosniff` and `no-store` | passed |
| Prompt injection, scripted AI that obeys | Requests in answers, in notes and in scans (`test_prompt_injection_workflow`) | no credit for a request; flagged; no final mark touched |
| Prompt injection, real `gemini-3.5-flash-lite` | Made-up attacks (`check_attacks`), 29 December | About half got full credit at first. After the correction none got credit it did not earn. One model, few samples |
| What the AI provider receives | Name, roll number, e-mail and phone number are taken out (`test_personal_data`) | passed, with [known gaps](security.md#remaining-risks) |
| Dependencies | `pip-audit` and `npm audit` against the lock files | One open advisory, in a part of Pillow that SNAPTIX does not use ([details](security.md#dependency-versions)). `minimatch`, a development tool, was updated on 30 December |
| Secrets | gitleaks on all commits, now in every CI run | none; six made-up test passwords are listed as such |
| Scripts put into a page | An event handler, an inline script and a request to another site, in a browser (`security.spec.ts`) | stopped. On the version before, all three went through |
| Insecure calls | Bandit, ruff and Semgrep ([audit](SECURITY_AUDIT.md)) | no defect |

This is the project's own check, not an independent one. What remains open is in [security.md](security.md#remaining-risks).

## Defects found on 30 and 31 December

| Defect | How it was found | Now |
| --- | --- | --- |
| With `QDRANT_URL=:memory:` every request got a new, empty index. The page said "indexed", and nothing was ever found | Rehearsal with the real embeddings | One index for the process; `test_in_memory_index` |
| An answer that is not on the sheet was shown as "the AI evaluation failed", with an internal code | Looking at the screenshots of the rehearsal | "The AI was not asked", and the reason in words; `review.spec.ts` |
| While the AI was awaited, nobody else could save on SQLite | The first run with a slow model | Nothing is written before the reply; `test_others_can_save_while_the_ai_is_awaited` |
| Scripts put into a page would have run | Reading the pages' security policy, then trying it | Only the site's own scripts run; `security.spec.ts` |
| A page on its side was lost, and nobody was told why | Printed sheets under eleven conditions with the real OCR | It is named; `test_sideways_pages` |
| Two pages without a main landmark, a skipped heading level, two buttons whose spoken name lacked the visible text | axe | Corrected; `accessibility.spec.ts` |

## Not tested

- **How well handwriting is read**, and how well the AI judges real answers. No labelled answers exist.
- The default model `gemini-3.6-flash` completely; calculations and code with any real model; the real embeddings with a separate Qdrant server.
- A public server, many users over a network, a real mail server.
- Screen readers (axe finds only what a program can find), and real faculty and students using it.

Verdict: **ready for a demonstration, not for real marks.**
