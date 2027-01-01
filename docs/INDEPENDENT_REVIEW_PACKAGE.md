# Independent review package

1 January 2027. Everything an independent reviewer needs to judge SNAPTIX without a verbal explanation from the developer. Start here, then follow the links.

**Commit to review:** `b13c77444528cdbefe74a17b02a528faaf8fafbd` (`feat/completion`). The step-by-step reviewer procedure is [review-guide.md](review-guide.md); this page is the map and the evidence index.

## 1. Reviewer instructions

1. Get the exact commit and run the checks — [review-guide.md §1](review-guide.md#1-get-the-exact-commit-10-minutes).
2. Confirm the rules that protect students — [review-guide.md §2](review-guide.md#2-the-rules-that-protect-students-2-hours).
3. Try to break it — [review-guide.md §3](review-guide.md#3-try-to-break-it-1-to-2-hours).
4. Remove a rule and watch a test fail — [review-guide.md §4](review-guide.md#4-take-a-rule-out-30-minutes).
5. Decide — [review-guide.md §5](review-guide.md#5-your-decision).

The developer's own gate and verdict are in the [release-gate report](FINAL_RELEASE_GATE_REPORT.md); treat them as claims to check, not as conclusions.

## 2. Architecture overview

- Whole system, frontend, backend layers, two evaluation paths: [architecture.md](architecture.md).
- Diagram: [architecture/system-architecture.svg](../architecture/system-architecture.svg).
- API surface: [api.md](api.md).
- Vocabulary: [GLOSSARY.md](../GLOSSARY.md).

## 3. Evaluation and marking workflow

- How an answer is evaluated, and who decides: [ai-workflow.md](ai-workflow.md).
- The rule that the **AI never sets a mark** — a person or a rule does: [ai-workflow.md](ai-workflow.md), enforced in `backend/app/services/evaluation_graph.py` and tested by `backend/tests/test_max_marks_integrity.py`, `test_second_reading.py`.
- Choice questions, drawings, maths and code are marked by rule or by a person, not by the AI.

## 4. Data flow and database

- Entities, relationships and the integrity rules in the schema: [database.md](database.md).
- Backup and restore, with a tested drill: [DATABASE_RECOVERY.md](DATABASE_RECOVERY.md).

## 5. LangGraph implementation and state

The evaluation is a real LangGraph `StateGraph` compiled as `answer_evaluation`, with saved state that survives a killed process. Nodes load the answer, check material, plan, retrieve context, read twice, validate and compare the readings, store a proposal, assess confidence, and either **flag for a person** or offer a candidate mark, then record the outcome. Conditional edges and what the shape guarantees: [ai-workflow.md](ai-workflow.md). Source: `backend/app/services/evaluation_graph.py`. Tests: `backend/tests/test_evaluation_graph.py` (includes a restart after a killed process).

## 6. Security and threat model

- What is protected and the trust boundaries: [THREAT_MODEL.md](THREAT_MODEL.md).
- Application measures, accounts, remaining risks: [security.md](security.md).
- The 31 December audit and this round's scans: [SECURITY_AUDIT.md](SECURITY_AUDIT.md), [SECURITY_REVIEW_SUMMARY.md](SECURITY_REVIEW_SUMMARY.md).

## 7. Running the tests

- Every command to reproduce each suite: [testing.md](testing.md#running-them).
- What passed, skipped and why, per commit: [test-report.md](test-report.md#results).
- Fastest confidence check: follow [review-guide.md §1](review-guide.md#1-get-the-exact-commit-10-minutes).

## 8. Known limitations and unverified claims

Read before deciding — these are the honest gaps: [limitations.md](limitations.md).

- Handwriting accuracy is **unknown** (no labelled sheets).
- The default model `gemini-3.6-flash` is **not verified** (needs a billing key; last real run was `gemini-3.5-flash-lite` on 30 December 2026 — [gemini-verification.md](gemini-verification.md)).
- Real embeddings and a separate Qdrant server were each tried, never both at once.
- No public server, no many-user load over a network, no real mail server, no screen-reader testing with users.
- This package and all reports are the project's **own** check, not an independent one.

## 9. PR review checklist

For the gate PRs (#90 docs, #85 and #84 the release train):

- [ ] Commit under review is `b13c774` (or the exact tip named in the PR).
- [ ] CI is green on that commit, not an older one (check the run SHA).
- [ ] No published mark or result is changed by the diff.
- [ ] Marks are still set by rule or by a person, never by the AI.
- [ ] No secret is added (gitleaks is part of CI).
- [ ] Documentation claims match the code and the test counts.
- [ ] Choice papers remain unsupported.
- [ ] `main` is protected before any merge into it.
- [ ] The reviewer is not the author; approval is recorded.

## 10. Claim → evidence map

| Claim | Evidence |
| --- | --- |
| 2,751 pass / 1,268 skip on SQLite | CI run 53015149423 (job `backend`); reproduced locally 1 Jan 2027 |
| PostgreSQL 16 & 17 green (1,217, 3 skip) | CI run 53015149423 |
| Browser suite 141 green | CI run 53015149423 (job `e2e`) |
| Real Qdrant / PaddleOCR / ClamAV green | CI run 53015149457 |
| No secrets in history | gitleaks 8.30.1, 265 commits, 1 Jan 2027 |
| No medium/high static findings | bandit `-ll` on `backend/app`, 1 Jan 2027 |
| 1 dependency advisory, unreachable | pip-audit + `test_security_hardening.py` (ImageMath guard) |
| AI never sets a mark | `evaluation_graph.py`, `test_max_marks_integrity.py` |
| LangGraph survives a killed process | `test_evaluation_graph.py` |
| Authorization enforced per route | `test_route_policies.py`, `test_assessment_access.py` |
| Personal data withheld from the AI provider | `test_personal_data.py` |
| Prompt-injection attempts earn no credit | `test_prompt_injection_workflow.py` |
| OBE figures match a second calculation | `test_dashboard_against_database.py`, [OBE_VALIDATION.md](OBE_VALIDATION.md) |
