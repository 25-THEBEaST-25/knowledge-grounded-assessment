# Log of the completion round of 31 December 2026

What was looked at, found, changed and checked, in this order. State before: [AUTONOMOUS_COMPLETION_BASELINE.md](AUTONOMOUS_COMPLETION_BASELINE.md). State after:
[FINAL_PROJECT_COMPLETION_REPORT.md](FINAL_PROJECT_COMPLETION_REPORT.md). The work was done by Claude Code on the owner's instruction, on `feat/completion`. Nothing was merged, force-pushed or
deleted, no paid service was used, and only made-up data.

| Phase | Looked at | Found | Done | Commit |
| --- | --- | --- | --- | --- |
| 0 Baseline | Code, last CI run, new scans | The gaps in the baseline | A plan by risk | – |
| 1 Application | All pages with axe (WCAG 2.2 A and AA) and in a browser | No main landmark on two pages, one heading level skipped, spoken names that did not contain the visible text of two buttons | Corrected; every page is checked by a test | `c024375` |
| 2 AI and workflow | Steps, retries, saved state, what a scripted hostile reply can do | Nothing new | Nothing changed. **No new call to Gemini**: most of the free quota was used, and few samples would not have changed the statement | – |
| 3 Reading sheets | Printed made-up sheets under eleven conditions with the real OCR | A page on its side was lost and nobody was told why | A flag for it. The [error rates](handwriting-validation.md#printed-text-measured) and the program that measures them | `8573193` |
| 4 OBE | Formulas; the class worked out on paper calculated again by a separate program | Nothing wrong | [OBE_VALIDATION.md](OBE_VALIDATION.md) | documents |
| 5 Database | `alembic check`; a restore drill on a copy of a demonstration | Nothing wrong | [DATABASE_RECOVERY.md](DATABASE_RECOVERY.md); tests on PostgreSQL 17 | `24e68a3`, documents |
| 6 Security | Bandit, ruff, Semgrep, gitleaks, pip-audit, npm audit; scripts put into a page | Scripts were not restricted; actions named by movable tags; no search for secrets | All three corrected; [audit](SECURITY_AUDIT.md), [threat model](THREAT_MODEL.md), [incident plan](INCIDENT_RESPONSE.md) | `c024375`, `24e68a3` |
| 7 Automation | Hermes's options and sandbox, read only | A sandbox that limits only writing does not protect secrets from being read | `scripts/check.sh`, [guide](HERMES_AUTOMATION.md). Hermes itself was **not** changed | `24e68a3` |
| 8 Tests | Everything again | See the final report | – | – |
| 9 Performance | 10, 40 and 100 people at once | One worker serves them all, more slowly; nobody is refused | The [figures](performance.md#many-people-at-once) and a repeatable measurement | `8573193` |
| 10 Documents | Statements against the code | Several were out of date | Corrected; the reports in Word built again | documents |
| 11 Demonstration | Setting it up twice | No safe way to begin again | `scripts/demo.sh reset`, which keeps the old one | `24e68a3` |
| 12 CI | Workflows | No time limits, no recordings of failures, no limit on parallel runs | Added; PostgreSQL 16 and 17; actions by commit | `24e68a3` |
| 13 Deployment | Files and checklist | Never run on a public server | Nothing: that needs a server and a permission | – |

## Things that went wrong on the way

- The first Semgrep run was given a folder that does not exist and reported "no finding" for zero files. It was noticed by the count of files, and repeated.
- An injected script really did run on the version before (`364a66c`), and a request to another address went out. That was tried in a browser, not assumed.
- `npm install` removed the `libc` entries from the lock file. They were put back, because containers on Linux need them.
- GitHub started jobs late on the morning of 31 December; its status page confirmed it.
