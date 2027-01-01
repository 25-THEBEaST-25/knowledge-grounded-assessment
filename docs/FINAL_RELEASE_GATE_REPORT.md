# Final release-gate report

1 January 2027. The release-readiness gate for SNAPTIX, assembled from live GitHub evidence and scans run on this date. It is the project's own gate, **not an independent review** — the independent review is [item 2 below](#what-only-people-can-decide) and has not happened.

**Gated commit:** `b13c77444528cdbefe74a17b02a528faaf8fafbd`, the tip of `feat/completion`.

## Verdict

| Use | Ready? |
| --- | --- |
| Academic demonstration, with made-up data | **Yes** |
| Academic submission | **Yes, after** the team checks the literature survey and completes the college's formal pages |
| A pilot with real students | **No** — needs a billing key, labelled handwriting, a server and institutional sign-off |
| Production | **No** — has never run on a public server |

Nothing below upgrades a claim beyond its evidence. The classification of all 41 parts is in the [final completion report](FINAL_PROJECT_COMPLETION_REPORT.md#everything-classified); the ordered list of human actions is in the [final handover](FINAL_HANDOVER.md#exact-remaining-human-actions).

## Evidence on `b13c774`

Every figure is from a GitHub Actions run on this commit or from a scan on 1 January 2027. Nothing is carried over unverified.

### Tests (GitHub Actions, run 53015149423 / 53015149457 / 53015149413, all green, first attempt)

| Suite | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| Backend on SQLite | 2,751 | 0 | 1,268 |
| Backend on PostgreSQL 16 | 1,217 (47 + 1,170) | 0 | 3 |
| Backend on PostgreSQL 17 | 1,217 (47 + 1,170) | 0 | 3 |
| Migrations up/down/up + `alembic check` (PostgreSQL 17) | all | 0 | 0 |
| Browser (Chromium, production build) | 141 | 0 | 0 |
| Real Qdrant 1.20.4 | 6 | 0 | 0 |
| Real PaddleOCR 3.7.0 (printed) | 8 | 0 | 2 |
| Real ClamAV 1.4.7 | 1 | 0 | 0 |
| TypeScript, ESLint, `next build`, ruff, gitleaks | no error | – | – |
| `pip-audit`, `npm audit` | 1 accepted advisory | – | – |

The backend-on-SQLite figure was also reproduced on the development computer this round, and the documentation branch's own CI run (53104286729) is green on all seven jobs. How to repeat every run: [testing.md](testing.md#running-them). Why cases skip: [test report](test-report.md#results).

### Security scans run independently on 1 January 2027

| Scan | Tool | Result |
| --- | --- | --- |
| Secrets, whole history | gitleaks 8.30.1, repo config | **no leaks in 265 commits** |
| Lint | ruff | all checks passed |
| Static analysis | bandit (`-ll`, `backend/app`) | **0 medium, 0 high** (6 low: asserts/try-pass) |
| Dependencies | pip-audit on `backend/requirements.txt` | 1 advisory (Pillow 13.0.0, `CVE-2026-137940`, no fix) |

The one advisory is in `PIL.ImageMath`, which SNAPTIX never imports; a regression test (`backend/tests/test_security_hardening.py`) fails if any source file adds that import, and images are opened only as JPEG/PNG/WEBP (the crafted-TIFF vector is excluded) under a 25-megapixel bomb guard. Full posture: [security review summary](SECURITY_REVIEW_SUMMARY.md).

## Release train (live status, 1 January 2027)

| PR | From → into | State | CI | Note |
| --- | --- | --- | --- | --- |
| #90 | `docs/evidence-sync-b13c774` → `feat/completion` | OPEN, mergeable | green (CI run 53104286729, 7 jobs) | This documentation set. Review first |
| #85 | `feat/completion` → `release/candidate-1` | OPEN, mergeable | green | Merge **second** |
| #84 | `release/candidate-1` → `main` | OPEN, mergeable | green | Merge **third**; rolls up #57–#83 |

The full dependency graph and the exact merge order are in the [release dependency matrix](RELEASE_DEPENDENCY_MATRIX.md).

## What only people can decide

These cannot be done by a tool that reads and tests, and none has been done:

1. **Protect `main`.** It is **not protected now** (`GET …/branches/main/protection` returns 404). Owner's step before the first merge — [how](release-checklist.md#2-protect-main-repository-owner-once).
2. **Independent review** of `b13c774` by someone who did not write it — [guide](review-guide.md).
3. **Merge** #90, then #85, then #84, with merge commits — [order](release-checklist.md#5-merge).
4. Literature-survey source check; the college's formal pages; the rule on help by an AI.
5. A Gemini **billing** key, then the [six verification steps](gemini-verification.md#steps); labelled handwriting marked by two faculty; the OBE method compared with the college's; a server.

## What must not change without the team

- No merge of #84, #85 or #90 without the independent review and owner approval; no self-approval; no push to `main`; no force-push or history rewrite.
- Choice papers ("answer any two") stay unsupported.
- No published mark or result changes without a person deciding and the student being told.

**Recommended next action:** the repository owner protects `main`, then routes an independent reviewer to `b13c774` using [review-guide.md](review-guide.md) and [INDEPENDENT_REVIEW_PACKAGE.md](INDEPENDENT_REVIEW_PACKAGE.md).
