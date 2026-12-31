# Requirements

What SNAPTIX must do (functional), how well it must do it (non-functional), and where each requirement is built and checked. "Checked by"
names files in `backend/tests/` without `test_` and `.py`, or browser tests in `frontend/e2e/`. A requirement that nobody has measured says so.

- [Functional requirements](#functional-requirements)
- [Non-functional requirements](#non-functional-requirements)
- [What the system needs to run](#what-the-system-needs-to-run)

## Functional requirements

| No. | The system must | Built in | Checked by |
| --- | --- | --- | --- |
| **Accounts** | | | |
| FR1 | create accounts only from a single-use invitation of an admin, or of an owner for a student on their roster | `invitations` | `invitations`, `accounts` |
| FR2 | give each request the rights of the account's role and of its membership in the assessment | `api/access.py` | `route_policies`, `assessment_access`, `access.spec.ts` |
| FR3 | let an admin deactivate accounts and set members, without seeing answer sheets or marks | `api/accounts.py` | `invitations`, `assessment_access` |
| **Preparing an assessment** | | | |
| FR4 | read questions, model answers and rubric criteria from PDF, Word, text and scanned files, and report what it could not read | `ingestion_service`, `materials_service` | `ingestion`, `material_extraction`, `model_answers` |
| FR5 | let the owner correct everything that was read, and use nothing before the owner approved it | `materials_service`, `content_lock` | `assessment_workflow`, `show_and_approve_lock` |
| FR6 | index approved material only, and search only within one assessment | `rag_service` | `scoped_retrieval`, `in_memory_index`, `qdrant_server` |
| FR7 | protect questions and instructions that students have seen: changes need a reason, are recorded, and students are told | `content_lock`, `student_notices` | `content_lock`, `instructions`, `student_notices` |
| **Answer sheets** | | | |
| FR8 | show students on the roster the assessment, and let them hand in one sheet while uploads are open | `student_portal` | `student_portal`, `students.spec.ts` |
| FR9 | accept PDF, Word, PNG and JPEG sheets, and refuse other or damaged files with a reason | `submission_service`, `document_sandbox` | `multimodal_answers`, `document_audit`, `security_hardening` |
| FR10 | read the sheet with OCR, split it into answers, and flag what is doubtful or missing | `answer_sheet`, `ocr_service`, `answer_mapping` | `multimodal_answers`, `question_numbers`, `missing_question_marker` |
| FR11 | evaluate nothing before a person has confirmed the text | `submission_service` | `ocr_correction_reevaluation`, `submission.spec.ts` |
| FR12 | keep the earlier sheet when the owner allows a new one, and count only the current one | `replacements` | `replacements`, `replacement.spec.ts` |
| **Evaluation** | | | |
| FR13 | run the evaluation as a workflow with checked state and recorded steps | `evaluation_graph`, `orchestrator` | `evaluation_graph`, `workflow_diagram` |
| FR14 | have the AI judge each approved criterion and quote the answer, and never give marks | `text_evaluator` | `ai_proposals`, `evidence_provenance` |
| FR15 | read each answer twice, separately, and propose nothing if the readings differ | `consensus_judge` | `second_reading`, `second-reading.spec.ts` |
| FR16 | calculate marks from the approved rubric by fixed rules, never above the maximum | `assessment_engine` | `deterministic_rubric_scoring`, `max_marks_integrity` |
| FR17 | compare choice questions by rules, without the AI | `choice_evaluator` | `choice_evaluator`, `choice-questions.spec.ts` |
| FR18 | propose no marks after a failure, and never a 0 in their place | `orchestrator` | `ai_failures`, `gemini_provider_errors` |
| FR19 | treat answers and material as data, never as instructions to the AI | `prompt_data` | `prompt_injection_workflow`, `prompt_data` |
| **Decision and results** | | | |
| FR20 | let a person accept, modify or reject every proposal, with a comment for a change, and keep earlier decisions | `review_service` | `review_and_audit_trail`, `review.spec.ts` |
| FR21 | publish only when every answer is decided for the texts as they are now | `review_service` | `ai_proposals`, `published_lock` |
| FR22 | show students only published results, with final marks and comments | `api/assessments.py`, `student_portal` | `assessment_access`, `portal.spec.ts` |
| FR23 | let only the owner unpublish, with a reason for the record and a message to the student | `review_service` | `published_lock`, `published.spec.ts` |
| FR24 | record who did what and when | `audit` | `audit_scope`, `review_and_audit_trail` |
| **Outcomes and reports** | | | |
| FR25 | calculate CO attainment from published results by the rule the college enters, and suggest no values | `attainment` | `attainment`, `attainment_reference_class` |
| FR26 | calculate PO and PSO attainment by the method the college chooses | `programme_attainment` | `programme_attainment`, `attainment_by_hand` |
| FR27 | weigh assessments, compare with target levels, list weak outcomes and compare terms, if faculty enter what is needed | `attainment`, `weak_outcomes`, `trend` | `weights_and_targets`, `trend` |
| FR28 | say why a figure is missing, and never show missing data as 0 | `attainment`, `programme_attainment` | `attainment`, `dashboard_against_database` |
| FR29 | export CSV files and a printable report that state their rule, method and gaps | `report_csv`, `plan_report` | `class_results`, `programme-attainment.spec.ts` |

## Non-functional requirements

| No. | Quality | Requirement | State |
| --- | --- | --- | --- |
| NFR1 | Correctness of figures | Attainment equals a separate calculation in exact fractions | Checked with made-up and random classes (`attainment_by_hand`, `dashboard_against_database`) |
| NFR2 | Traceability | Each mark leads back to the answer, the evidence, the sources, the model and the person | Checked (`evidence_provenance`) |
| NFR3 | Reliability | One failed answer loses no other; a stopped server loses at most the answer in progress | Checked, also with a killed process (`evaluation_graph`) |
| NFR4 | Consistency | Two people working at once cannot overwrite each other unnoticed | Checked on PostgreSQL with real parallel connections (`evaluation_concurrency_postgres`, `upload_concurrency`) |
| NFR5 | Security | Every route has a tested rule for who may use it; passwords and codes are stored as hashes only | Checked (`route_policies`, `passwords`). No outside security review: [security.md](security.md#remaining-risks) |
| NFR6 | Privacy | The student's name and number are taken out before text goes to the AI provider | Checked (`personal_data`), with [known gaps](ai-workflow.md#what-the-ai-provider-is-told-about-the-student) |
| NFR7 | Speed | Pages do not ask the database once per student or question | Checked (`query_counts`); times on one computer are in [performance.md](performance.md). No load test on a server |
| NFR8 | Portability | Runs on SQLite and PostgreSQL 16 and 17 with the same rules | Checked in CI on all three |
| NFR9 | Maintainability | Documents that can go out of date are compared with the code | The API, the tables, the graph and the demonstration are (`api_reference`, `schema_reference`, `workflow_diagram`, `demonstration`) |
| NFR10 | Usability | Pages work with the keyboard and on a narrow screen; errors say what to do next | Partly checked in the browser (`usability.spec.ts`). **Not tried with a screen reader or with real users** |
| NFR11 | Accuracy of reading and judging | Handwriting is read, and answers are judged, well enough to help | **Not measured**: [the method exists](handwriting-validation.md), labelled sheets do not |
| NFR12 | Backup | A backup is proven to restore | Checked (`backup`). Not tried on a server |

## What the system needs to run

| | For a demonstration | For one server |
| --- | --- | --- |
| Software | Python 3.11 to 3.13, Node.js 20.9 or later | Docker with Compose, or the same with PostgreSQL 16 |
| Database | SQLite file | PostgreSQL |
| Search index | none, or in memory | Qdrant |
| AI | Gemini key; without it no proposals for text answers | a key of a project with billing |
| Memory | The API with the OCR models loaded used about 2 GB on the development computer | not measured |
| Browser | current Chrome; tests run in Chromium only | the same |
