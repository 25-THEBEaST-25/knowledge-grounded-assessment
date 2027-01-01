# Security review summary

1 January 2027, commit `b13c774`. An automated-scan and code-inspection pass over SNAPTIX. This is **not a full independent penetration test** and is the project's own check. No new vulnerability was found, so **no fix is claimed**. The deeper documents are [SECURITY_AUDIT.md](SECURITY_AUDIT.md), [THREAT_MODEL.md](THREAT_MODEL.md) and [security.md](security.md).

## Scans run on 1 January 2027

| Scan | Tool | Result |
| --- | --- | --- |
| Secrets, whole history | gitleaks 8.30.1 with the repo config | no leaks in 265 commits |
| Lint | ruff | all checks passed |
| Static analysis | bandit `-ll` on `backend/app` | 0 medium, 0 high; 6 low (asserts, try/except/pass) |
| Dependencies | pip-audit on `backend/requirements.txt` | 1 advisory (see below) |

These agree with the GitHub Actions `static` and `audit-python`/`audit-frontend` jobs on `b13c774` (run 53015149423 / 53015149413), which also run `npm audit` (clean) and gitleaks in CI.

## The one dependency advisory

`pillow 13.0.0`, `CVE-2026-137940`, no fixed release on PyPI. The flaw is an integer overflow in `PIL.ImageMath`.

- SNAPTIX never imports `ImageMath` — only `Image`, `ImageOps`, `ImageFilter`, `UnidentifiedImageError`.
- `backend/tests/test_security_hardening.py` asserts no source file imports `ImageMath`, so a future import fails CI.
- Images are opened only as JPEG, PNG and WEBP (`document_worker.py`, `ocr_service.py`), so the crafted-TIFF vector is excluded, under a 25-megapixel decompression-bomb guard (`ocr_service.py`).

**Residual risk:** none reachable on the current code. Re-check when Pillow ships a fix and pin to it. Tracked in [security.md](security.md#dependency-versions).

## Code-level review of the common classes

Inspected against `b13c774`; each row names the mechanism and its test. No defect was reproduced.

| Class | Finding | Mechanism / evidence |
| --- | --- | --- |
| Authentication | Argon2 password hashing, session end, CSRF token | `backend/app/services/passwords.py`, `sessions.py`, `api/accounts.py` |
| Authorization / IDOR | Each route has a listed rule, tested by calling it; queries scope by owner (e.g. `owner_user_id == actor.user_id`) | `test_route_policies.py`, `test_assessment_access.py`, `test_legacy_endpoint_auth.py` |
| SQL injection | ORM (`select`/`update`/`.where`) throughout; the only raw `text()` is a constant `SELECT version_num FROM alembic_version` with no user input | `backend/app/services`, `main.py`, `cli.py` |
| Cross-site scripting | Event handler, inline script and cross-site request all blocked in a real browser | `frontend/e2e/security.spec.ts` |
| CSRF | Token checked on state-changing account routes | `api/accounts.py`, `services/sessions.py` |
| CORS | Configurable allowlist via `origins.allowed()`, not a wildcard | `backend/app/main.py` |
| Rate limiting | Dedicated limiter applied to sign-in, uploads, evaluation and scanning | `backend/app/http_limits.py` and callers |
| Unsafe uploads / parsing | Wrong type, damaged, oversized, too many pages, zip-bomb and non-terminating parser all refused with a reason | `test_security_hardening.py`, `test_multimodal_answers.py` |
| Prompt injection | Requests embedded in answers, notes and scans earn no credit and are flagged; no final mark is touched | `test_prompt_injection_workflow.py`, `injection_samples.py` |
| Data leakage between users | Downloads only for members of an assessment; personal data withheld from the AI provider | `test_personal_data.py`, [security.md](security.md#remaining-risks) |
| Evaluation / attainment correctness | AI never sets a mark; OBE figures match a second independent calculation | `test_max_marks_integrity.py`, `test_dashboard_against_database.py` |

## Honest limits of this review

- One model only (`gemini-3.5-flash-lite`) was ever used against real prompt-injection samples, on 29 December 2026, with few samples ([test-report.md](test-report.md#security)).
- This is automated scanning plus code reading, not an adversarial pentest by an independent party.
- Known residual risks before real students (encrypted disk and backups, a second factor or the college sign-in, a contract and consent for the AI service, a protected `main`, proxy limits) are unchanged and listed in [security.md](security.md#remaining-risks) and [SECURITY_AUDIT.md](SECURITY_AUDIT.md#findings).

**No security change is pushed by this review.** The remaining security actions are people's decisions, listed in [FINAL_HANDOVER.md](FINAL_HANDOVER.md#exact-remaining-human-actions).
