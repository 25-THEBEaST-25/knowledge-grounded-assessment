# Security audit of 31 December 2026

What was looked at, with what, and what came out. Made by the project itself on its own code and on a local copy with made-up data: **no independent review and no test of a
public server.** The measures are in [security.md](security.md), the attackers in [THREAT_MODEL.md](THREAT_MODEL.md).

**Result: no critical or high finding is open.** One medium weakness was found and closed, and two low ones. What remains is a list of known limits that need a decision or a server.

## Checks

| Check | How | Result |
| --- | --- | --- |
| Insecure calls in Python | Bandit, ruff (`S`, `B`), Semgrep (Python, FastAPI, OWASP rules), all 123 files without the tests | No defect, and nothing of high severity. Every medium report was read: SQL put together from constants in two migrations and the benchmark, two messages that only look like SQL, an address that is checked before it is opened, and a developer's script that starts itself again |
| Pages | Semgrep (TypeScript, React, OWASP rules), 82 files | No finding |
| Docker, Compose, workflows | Semgrep | 19 warnings: actions named by a movable tag. **Fixed** |
| Secrets | gitleaks on all 259 commits it found | 6 hits, all passwords made up for tests, now listed as such. No real key |
| Python packages | pip-audit on the lock file | 1 open advisory, not reachable ([why](security.md#dependency-versions)) |
| JavaScript packages | npm audit | 0 |
| Scripts injected into a page | Browser test: an event handler, an inline script, and a request to another site | All three ran before. **Fixed**: all three are stopped |
| Rights of every route, another person's ids | `test_route_policies`, `test_assessment_access` | passed |
| Sign-in, session, CSRF, origins, invitations | `test_accounts`, `test_invitations`, `test_cors` | passed |
| Harmful files: wrong type, damaged, huge, endless; paths in names | `test_security_hardening`, `test_docx_content`, `test_image_safety` | passed |
| Requests hidden in answers, scripted AI | `test_prompt_injection_workflow` | passed |
| What Gemini is sent | `test_personal_data` | passed, with known gaps |
| The virus scan, real ClamAV | GitHub, `Real services` | passed |
| Addresses fetched on a user's word (SSRF) | Read: no route takes an address, and links in Word files are not followed | nothing found |
| Requests hidden in answers, real Gemini | **Not repeated in this round**; last on 29 December with one model | [record](test-report.md#security) |
| A running public server, its proxy and system | **Not tested**: there is none | – |

## Findings

| # | Severity | Finding | State |
| --- | --- | --- | --- |
| 1 | Medium | The Content-Security-Policy allowed every script. No way to inject one is known, but if there were one, it would have acted as the person signed in | **Fixed.** Each page allows only scripts with its own random nonce or from the site's own files, and connections only to the API. `frontend/proxy.ts`, `security.spec.ts`. Every browser test now fails if a page breaks the policy |
| 2 | Low | GitHub actions were named by a tag that its owner can move | **Fixed**: named by commit |
| 3 | Low | No check stopped a key from being committed | **Fixed**: gitleaks reads the whole history in CI. It reports a key after it was pushed; it cannot prevent the push |
| 4 | Medium | Answer sheets and backups are not encrypted on disk | Open: the server's disk must be encrypted |
| 5 | Medium | No second factor and no sign-in with the college's accounts | Open: a decision and an identity provider are needed |
| 6 | Medium | Answers go to an outside AI; the removal of names has gaps | Open: a contract, consent, a paid key |
| 7 | Medium | `main` is not protected: anyone with write access can change it without a review | Open: only the owner can switch it on |
| 8 | Low | Faculty can claim a roll number that no other course has yet | Open: `STUDENT_INVITES_BY_FACULTY`, a decision |
| 9 | Low | No limit for reading requests, and none for all accounts together | Open: belongs into the proxy |
| 10 | Low | Pictures are decoded inside the API process | Open: known limit |
| 11 | Informational | Styles written into a page are still allowed (`style-src 'unsafe-inline'`) | Accepted: bars get their width that way. A style cannot act as the user |
| 12 | Informational | The advisory about Pillow | Accepted until a fixed version exists |

The severity is the project's own estimate for a server used by one college. Findings 4 to 9 must be settled before real students use it.

## Doing it again

```bash
scripts/check.sh security          # ruff, gitleaks, pip-audit, npm audit; says SKIP for a tool that is not installed
python -m pytest -q backend/tests/test_security_hardening.py backend/tests/test_route_policies.py backend/tests/test_security_audit.py
cd frontend && SNAPTIX_PYTHON=../backend/.venv/bin/python npx playwright test e2e/security.spec.ts
```
