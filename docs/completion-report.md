# Project completion report

State of SNAPTIX on 30 December 2026, for the team and the project guide. The audit of 31 December, with every part classified, is the
[final report](FINAL_PROJECT_COMPLETION_REPORT.md).

**Verdict: ready for the demonstration and the submission. Not ready for real students' marks.** Everything in the scope is built and tested with made-up data. How well it reads
handwriting and how well its proposals agree with faculty has not been measured.

- [What is finished](#what-is-finished)
- [What is not](#what-is-not)
- [The submission package](#the-submission-package)
- [What needs a decision](#what-needs-a-decision)

## What is finished

| Area | State | Proof |
| --- | --- | --- |
| Accounts, roles, invitations | Complete and tested | [test report](test-report.md#security) |
| Assessments, material, approval, versions | Complete and tested | [requirements](requirements.md), FR4 to FR7 |
| Answer sheets: PDF, Word, PNG, JPEG; printed text | Complete and tested with the real OCR | [ingestion](multimodal-ingestion.md) |
| Evaluation of text answers with LangGraph, RAG, two readings and rules | Works in the full demonstration with one real model | [record](gemini-verification.md) |
| Choice questions | Complete and tested, without the AI | FR17 |
| Review, publishing, unpublishing, history | Complete and tested | FR20 to FR24 |
| CO, PO and PSO attainment, weights, targets, trend, reports | Complete; figures checked in three independent ways | [test report](test-report.md#co-po-and-pso) |
| Demonstration of 15 minutes, also without the AI or internet | Rehearsed by a program; a person still has to rehearse the talk | [guide](DEMO.md) |

## What is not

| Area | State |
| --- | --- |
| Handwriting | Works technically; accuracy unknown |
| The default model `gemini-3.6-flash` | Verification begun, stopped by overload |
| Drawings, calculations, code | Built, off by default, hardly or never tried with a real model. A person marks them |
| Literature survey, existing systems | Written; the team has to check what is said about each source |
| Operation on a server | Files are prepared; never run on a public server |

All limits and what would remove them: [limitations.md](limitations.md).

## The submission package

| | Document |
| --- | --- |
| Academic report, all chapters | [project-report.md](project-report.md) |
| Requirements | [requirements.md](requirements.md) |
| Architecture and technology | [technology-report.md](technology-report.md), [architecture.md](architecture.md) |
| Algorithms and methodology | [methodology.md](methodology.md), [ai-workflow.md](ai-workflow.md), [obe-attainment.md](obe-attainment.md) |
| Database: ER diagrams and schema | [database.md](database.md) |
| Literature and existing systems | [literature-survey.md](literature-survey.md), [existing-systems.md](existing-systems.md), [proposed-system.md](proposed-system.md) |
| Tests and security | [test-report.md](test-report.md) |
| User manual with screenshots | [user-guide.md](user-guide.md) |
| Demonstration | [DEMO.md](DEMO.md) |
| Viva | [viva.md](viva.md) |
| Limitations and future enhancements | [limitations.md](limitations.md) |
| Deployment, backup and restore | [deployment.md](deployment.md) |

## What needs a decision

Nothing here happens by itself. In this order:

| | Decision or action | Who | Why |
| --- | --- | --- | --- |
| 1 | One person who did not write the code reviews the [exact commit](review-guide.md) | Team | Nobody independent has read it yet |
| 2 | Protect `main` on GitHub ([how](release-checklist.md#2-protect-main-repository-owner-once)) | Repository owner | Today anyone with write access can change `main` directly |
| 3 | Merge #85 into the release branch, then #84 into `main`, with merge commits ([order](release-checklist.md#5-merge)) | Repository owner | `main` does not contain this state |
| 4 | Check the literature survey and the existing systems against the sources | Team | Only links, titles and arXiv authors were compared by a program |
| 5 | Rehearse the talk with two browsers and a clock | Presenters | The program needs no time to speak |
| 6 | A Gemini key with billing, then the [six steps](gemini-verification.md#steps) for the default model | Repository owner | The free quota is too small, and free keys are not for students' work |
| 7 | Collect handwritten sheets with consent, marked by two faculty members | Team, project guide | Without them there is no statement about accuracy |
| 8 | May faculty invite students themselves (`STUDENT_INVITES_BY_FACULTY`)? | Project guide | [A known risk](security.md#remaining-risks) if they may |
| 9 | Does AI marking of drawings, calculations and code stay off? | Project guide | It was hardly tried. Recommendation: off |
