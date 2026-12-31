# Project report: abstract, scope, modules and diagrams

The parts of the major-project report that describe the system as a whole. Every diagram here shows the code of this repository, not a
plan. Details are in the documents linked from each section, which are not repeated here.

## Contents

1. [Abstract](#1-abstract)
2. [Problem, objectives and scope](#2-problem-objectives-and-scope)
3. [Literature, existing and proposed system](#3-literature-existing-and-proposed-system)
4. [Requirements](#4-requirements)
5. [Architecture and technology](#5-architecture-and-technology)
6. [Modules](#6-modules)
7. [Use cases](#7-use-cases)
8. [Activities: one answer sheet from hand-in to result](#8-activities-one-answer-sheet-from-hand-in-to-result)
9. [Data flow](#9-data-flow)
10. [Classes of the evaluation](#10-classes-of-the-evaluation)
11. [Sequences](#11-sequences)
12. [Database](#12-database)
13. [Algorithms and methodology](#13-algorithms-and-methodology)
14. [Test cases and results](#14-test-cases-and-results)
15. [User manual and screenshots](#15-user-manual-and-screenshots)
16. [Limitations and future scope](#16-limitations-and-future-scope)
17. [Conclusion](#17-conclusion)
18. [References](#18-references)

---

## 1. Abstract

Marking handwritten answers takes long, may differ between examiners, and often leaves students with a total and no explanation.
Handing the marking to a language model is no answer: handwriting is misread, models contradict themselves and can be manipulated, and
the responsibility stays with faculty.

SNAPTIX is a web application that helps faculty with this work without deciding for them. Faculty upload a question paper, model
answers, a rubric and notes, and approve them. Answer sheets are read with OCR and split into answers, and a person confirms the text. A LangGraph
workflow then evaluates each answer: it classifies the answer, retrieves approved passages, and asks a language model (Gemini) twice,
separately, whether each criterion of the rubric is met and which words show it. Fixed rules compare the two readings. Only if they
agree do rules calculate marks from the rubric, and these are a proposal. If the readings differ, a service fails or a text
is unclear, there is no proposal, and never a zero in its place. A person decides the marks of every answer, and students see them only after they are published.
From published results SNAPTIX calculates the attainment of course outcomes (CO), programme outcomes (PO) and programme-specific outcomes (PSO) by the rules the college enters.

The software is tested automatically on SQLite and PostgreSQL. Its accuracy on real handwriting, the quality of its proposals and the time it saves **have
not been measured**.

**Keywords:** answer evaluation, handwriting recognition, retrieval-augmented generation, LangGraph, rubric, human in the loop,
outcome-based education.

## 2. Problem, objectives and scope

### Problem statement

Marking handwritten answer sheets by hand is slow, and marks can vary between examiners and over a long session. Students often receive a total with little
explanation of where marks were lost. Fully automatic marking by an AI is not an acceptable replacement: OCR on handwriting is imperfect, language models can be
inconsistent or manipulated, and the responsibility for marks must stay with faculty. The gap is a system that automates the repetitive parts and keeps every mark explained,
traceable and approved by a person.

### Objectives

| | Objective | Reached? |
| --- | --- | --- |
| 1 | Reduce the effort of evaluating handwritten descriptive answers | **Not measured.** The workflow exists; nobody has compared the time |
| 2 | Judge by material that faculty approved, not by the model's general knowledge | Built and tested. The AI is given only approved criteria and passages; whether it uses other knowledge cannot be seen |
| 3 | Marks by fixed rules from a rubric: the AI supplies evidence, never marks | Reached |
| 4 | Every mark leads back to the answer, the evidence, the sources and the reviewer's decision | Reached |
| 5 | Faculty stay in control: they confirm the text, review and publish | Reached |
| 6 | Fail honestly: no made-up text, sources or marks when a service is not available | Reached, and seen with an overloaded model |
| 7 | Added during the project: attainment of course and programme outcomes from the same marks | Reached for direct attainment of one's own courses |

### Scope

| In scope | Out of scope |
| --- | --- |
| Tests with a question paper, model answers and a rubric, at one college | Papers with a choice ("answer any two") |
| Printed and handwritten sheets as PDF, Word, PNG or JPEG | Audio, video, and answers typed into the application |
| Text answers and choice questions; drawings, maths and code if switched on | Running a student's code, solving algebra |
| A proposal with its evidence, and a person's decision | Marks without a person |
| Direct CO, PO and PSO attainment from published results | Surveys, and a view of a programme across several faculty members |
| Demonstration and evaluation | Use for real marks, before the open points of the [production checklist](deployment.md#production-readiness-checklist) are settled |

## 3. Literature, existing and proposed system

| Chapter | Document | State |
| --- | --- | --- |
| Literature survey: 18 sources, compared, with the gap | [literature-survey.md](literature-survey.md) | Draft. The links, titles and arXiv author lists were compared with the publishers' pages on 30 December 2026; the team still has to check what is said about each source |
| Existing systems: marking by hand and seven products | [existing-systems.md](existing-systems.md) | Draft, the same |
| Proposed system: workflow, who decides what, advantages | [proposed-system.md](proposed-system.md) | Describes what is built |

## 4. Requirements

[requirements.md](requirements.md) has 29 functional and 12 non-functional requirements, each with the module that fulfils it and the tests that check it.
Two of them, usability and accuracy, are not or only partly verified, and say so.

## 5. Architecture and technology

[![SNAPTIX system architecture](../architecture/system-architecture.png)](../architecture/system-architecture.svg)

What each part does and why each technology was chosen is in [technology-report.md](technology-report.md), every detail in [architecture.md](architecture.md).

## 6. Modules

Services are in `backend/app/services/`, pages in `frontend/app/`.

| Module | What it does | Main code |
| --- | --- | --- |
| Accounts and access | Invitations, sign-in, sessions, roles, membership of an assessment | `invitations`, `sessions`, `passwords`; `api/access.py` |
| Assessment setup | Reads the question paper, model answers and rubric; changes; approval | `materials_service`, `ingestion_service`, `content_lock` |
| Roster and student portal | Who takes an assessment, what students see, uploads, notices, new sheets | `student_portal`, `replacements`, `upload_pause`, `student_notices` |
| Reading the sheets | Pages, OCR, splitting into answers, matching with questions | `answer_sheet`, `ocr_service`, `answer_mapping`, `docx_utils` |
| Retrieval (RAG) | Index of the approved material; search limited to one assessment | `rag_service` |
| Evaluation workflow | The LangGraph graph and its steps | `evaluation_graph`, `orchestrator` |
| Evaluators | Text (with maths and code if switched on), drawings, choice questions, sums | `text_evaluator`, `visual_evaluator`, `choice_evaluator`, `arithmetic` |
| Marks | Comparison of the readings, marks from the rubric, confidence | `consensus_judge`, `assessment_engine`, `policy` |
| Decision and results | Accept, modify, reject; publish, unpublish; audit log | `review_service`, `audit` |
| Outcomes and analytics | Course plans, CO, PO and PSO attainment, weights, targets and gaps, weak outcomes, terms side by side, class results, CSV and printable reports | `course_plans`, `attainment`, `programme_attainment`, `weak_outcomes`, `trend`, `plan_report`, `class_results` |

## 7. Use cases

```mermaid
flowchart LR
    admin([Admin])
    owner([Owner])
    grader([Grader])
    student([Student])

    subgraph SNAPTIX
        a1(Invite people, deactivate accounts)
        a2(Assign members to an assessment)
        o1(Upload and approve the material)
        o2(Manage roster, graders and student settings)
        o3(Upload answer sheets)
        g1(Correct and confirm the text that was read)
        g2(Start the evaluation)
        g3(Decide the marks of every answer)
        g4(Publish results)
        o4(Unpublish a result)
        c1(Keep a course plan, see attainment, download reports)
        s1(Upload own answer sheet)
        s2(See published marks, comments and progress)
        x1(Create an account from an invitation)
    end

    admin --- a1 & a2
    owner --- o1 & o2 & o3 & o4 & c1
    owner & grader --- g1 & g2 & g3 & g4
    student --- s1 & s2
    owner & grader & student --- x1
    g2 -. includes .-> gem[[Gemini]]
    o1 -. includes .-> qd[[Qdrant]]
```

An owner may do everything a grader does. A grader publishes only if the owner allows it, and a student uploads only while the owner has opened uploads.
An admin sees neither answer sheets nor marks. A course plan belongs to one faculty member, and nobody else opens it.

## 8. Activities: one answer sheet from hand-in to result

```mermaid
flowchart TD
    S([Start]) --> hand[Student or owner uploads the sheet]
    hand --> valid{Type, size and<br/>content allowed?}
    valid -- no --> refuse[Refuse with the reason] --> hand
    valid -- yes --> ocr[Read pages, split into answers,<br/>flag what is doubtful]
    ocr --> readable{Anything read?}
    readable -- no --> failed[FAILED, with the reason] -->|retry| ocr
    readable -- yes --> check[Person compares text and picture,<br/>corrects, confirms]
    check --> evaluate[Evaluate each answer]
    evaluate --> agree{Clear option, or two<br/>readings that agree?}
    agree -- yes --> propose[Proposal from the rubric]
    agree -- "no, or a failure" --> none[No marks proposed]
    propose --> decide[Person accepts, modifies or rejects]
    none --> own[Person enters the marks]
    decide & own --> all{Every answer decided<br/>for its present text?}
    all -- no --> decide
    all -- yes --> publish[Publish]
    publish --> see[Student sees final marks and comments]
    publish --> attain[CO, PO and PSO attainment<br/>count this result]
    see & attain --> correct{A correction needed?}
    correct -- yes --> un[Owner unpublishes with a reason;<br/>the student is told] --> decide
    correct -- no --> E([End])
```

"Person" is the owner or a grader; a grader publishes only if the owner allows it. A text corrected after its evaluation must be confirmed and evaluated again.

## 9. Data flow

### Level 0: context

```mermaid
flowchart LR
    F[Faculty] -- "question paper, model answers, rubric, notes,<br/>answer sheets, corrections, decisions, course plan" --> P((SNAPTIX))
    P -- "extracted text, proposals with evidence,<br/>results, attainment, reports" --> F
    ST[Student] -- "own answer sheet" --> P
    P -- "instructions, notices, published marks" --> ST
    A[Admin] -- "invitations, members" --> P
    P -- "accounts, assessment titles" --> A
    P -- "question, answer text, model answer, criteria, passages;<br/>pictures of drawings if switched on" --> G[Gemini]
    G -- "status and quote for each criterion, embeddings" --> P
```

Student names and roll numbers are not part of what is sent to Gemini. What a student writes *inside* an answer is sent: see [security.md](security.md).

### Level 1: the main processes

```mermaid
flowchart TD
    F[Faculty]
    ST[Student]
    G[Gemini]
    P1((1 Prepare<br/>and approve))
    P2((2 Receive<br/>and read sheets))
    P3((3 Confirm<br/>the text))
    P4((4 Evaluate<br/>answers))
    P5((5 Decide<br/>and publish))
    P6((6 Calculate<br/>attainment))
    D1[(D1 Assessments, questions,<br/>rubrics)]
    D2[(D2 Files)]
    D3[(D3 Index of approved<br/>material, Qdrant)]
    D4[(D4 Sheets and answers)]
    D5[(D5 Plans, readings,<br/>evidence, proposals)]
    D6[(D6 Reviews, results)]
    D7[(D7 Course plans)]
    D8[(D8 Audit log)]

    F -- material --> P1
    P1 --> D1 & D2
    P1 -- approved passages --> D3
    F -- sheets --> P2
    ST -- own sheet --> P2
    D1 -- question numbers --> P2
    P2 --> D2 & D4
    D4 -- text and page picture --> P3
    F -- corrections, confirmation --> P3
    P3 --> D4
    D4 -- confirmed text --> P4
    D1 -- model answer, criteria --> P4
    D3 -- passages --> P4
    P4 <--> G
    P4 --> D5
    D5 -- proposal and evidence --> P5
    F -- decision --> P5
    P5 --> D6
    D6 -- published marks --> ST
    D6 -- published marks --> P6
    F -- outcomes, mapping, rule,<br/>weights, targets --> D7
    D7 --> P6
    P6 -- attainment, gaps, reports --> F
    P1 & P2 & P3 & P4 & P5 --> D8
```

Attainment is not stored: process 6 calculates it at each request. The model answers and the rubric also go to Gemini when they are indexed (embeddings).

### Level 2: process 4, evaluate one answer

```mermaid
flowchart TD
    D4[(D4 Confirmed answer)] --> P41((4.1 Check material<br/>and classify))
    D1[(D1 Model answer, criteria)] --> P41
    P41 -- "choice question" --> P42((4.2 Compare options<br/>by rules))
    P41 -- "text; maths, code or drawing if switched on" --> P43((4.3 Retrieve<br/>passages))
    P41 -- "no evaluator, or something is missing" --> P47
    D3[(D3 Index)] --> P43
    P43 --> P44((4.4 First<br/>reading)) & P45((4.5 Second<br/>reading))
    P44 <--> G[Gemini]
    P45 <--> G
    P44 & P45 --> P46((4.6 Compare<br/>the readings))
    P42 --> P47((4.7 Calculate the proposal<br/>and its confidence))
    P46 -- "agree, or differ: no marks" --> P47
    P47 -- "plan, readings, evidence, proposal or none, reasons to look closely" --> D5[(D5 Evaluation)]
    P47 --> D8[(D8 Audit log)]
```

The same process as a graph of LangGraph steps, with its state and its guarantees, is in [ai-workflow.md](ai-workflow.md). There the second reading starts
after the first, because a failed first reading makes it useless.

## 10. Classes of the evaluation

The backend consists mostly of modules with functions. Classes hold the data that passes between the steps.

```mermaid
classDiagram
    class EvaluationState {
        <<Pydantic, validated between steps>>
        status
        by_rules
        readings
        differing
        ai_total
        confidence
    }
    class Reading
    class ReadingFailure
    class EvalInput {
        question
        student_answer
        model_answer
        criteria
        context
        working
    }
    class VisualInput {
        images
    }
    class AnswerImage
    class EvaluatorOutput {
        criteria
    }
    class CriterionEvidenceOut {
        code
        status
        evidence
        rationale
        confidence
        source_refs
    }
    class Verdict {
        right
        reason
        student_unclear
        is_choice
    }
    class EvidenceItem {
        code
        status
        confidence
        evidence_id
    }
    class CriterionSpec {
        code
        max_marks
        partial_credit
    }
    class EngineResult {
        total
        max_total
        flags
    }
    class CriterionAward {
        awarded
        max_marks
        flags
    }
    class RAG {
        client
        embedder
        collection
    }
    class Embedder {
        <<protocol>>
        embed(texts)
    }
    class Retrieval {
        status
        chunks
    }
    class OCRBackend {
        <<protocol>>
        extract(image)
    }
    class PaddleOCRBackend
    class GeminiEmbedder

    EvaluationState o-- Reading
    EvaluationState o-- ReadingFailure
    VisualInput o-- AnswerImage
    EvaluatorOutput *-- CriterionEvidenceOut
    EvalInput ..> EvaluatorOutput : text_evaluator
    VisualInput ..> EvaluatorOutput : visual_evaluator
    CriterionEvidenceOut ..> EvidenceItem : checked and stored
    Verdict ..> EvidenceItem : choice question
    EvidenceItem ..> EngineResult : assessment_engine
    CriterionSpec ..> EngineResult : assessment_engine
    EngineResult *-- CriterionAward
    RAG o-- Embedder
    RAG ..> Retrieval
    Retrieval ..> EvalInput : passages
    Embedder <|.. GeminiEmbedder
    OCRBackend <|.. PaddleOCRBackend
```

`Embedder` and `OCRBackend` are the two places where tests put a stand-in for the real service.

## 11. Sequences

Confirming the text and evaluating is in [architecture.md](architecture.md#12-api-request-flow). The other two sequences that matter:

### From the uploaded sheet to the text

```mermaid
sequenceDiagram
    autonumber
    actor P as Owner or student
    participant API as FastAPI
    participant Sub as submission_service
    participant Sheet as answer_sheet
    participant OCR as PaddleOCR
    participant Map as answer_mapping
    participant DB as Database

    P->>API: POST /assessments/{id}/submissions, or the student's own upload
    API->>Sub: check type, size and content
    Sub->>DB: sheet UPLOADED, audit row
    API-->>P: 201
    Note over P,API: the owner or a grader starts the reading
    P->>API: POST /submissions/{id}/process
    Sub->>DB: status PROCESSING
    API-->>P: 202
    loop each page
        Sub->>Sheet: read the page
        Sheet->>OCR: picture
        OCR-->>Sheet: lines with confidence and position, or an error
    end
    Sub->>Map: lines of all pages, approved questions
    Map-->>Sub: answers with their place on the sheet, questions not found
    Sub->>DB: answers, flags, status NEEDS_REVIEW (or FAILED)
```

### From the proposal to the student

```mermaid
sequenceDiagram
    autonumber
    actor F as Owner or grader
    actor O as Owner
    actor S as Student
    participant API as FastAPI
    participant Rev as review_service
    participant DB as Database

    F->>API: GET /submissions/{id}
    API-->>F: answer, proposal, evidence, sources, reasons to look closely
    loop every answer
        F->>API: POST /responses/{id}/review (ACCEPT, MODIFY or REJECT)
        API->>Rev: record the decision
        Rev->>DB: review (never overwritten), final marks, audit row
    end
    F->>API: POST /submissions/{id}/publish
    alt an answer is undecided, or a text changed after its decision
        API-->>F: 422 with the reason
    else
        Rev->>DB: published, audit row
        API-->>F: 200
        S->>API: GET /students/me/results
        API-->>S: final marks and comments, never the proposal
    end
    opt a correction is needed
        O->>API: POST /submissions/{id}/unpublish with a reason and a message
        Rev->>DB: not published, notice to the student, audit row
    end
```

## 12. Database

The [ER diagrams with every table and column](database.md) are generated from the models. A smaller diagram and the rules that the schema enforces are in
[architecture.md](architecture.md#4-database-layer-and-important-entities).

## 13. Algorithms and methodology

[methodology.md](methodology.md): how a sheet is split, passages are found, readings are compared, and marks, confidence and attainment are calculated.

## 14. Test cases and results

The complete results, with the commit they belong to, are in the [test and security report](test-report.md). A selection of test cases, each automated:

| No. | Test case | Expected | Result | Test |
| --- | --- | --- | --- | --- |
| T1 | A second account opens somebody else's assessment | "Not found", as for one that does not exist | passed | `test_assessment_access` |
| T2 | A PDF named `.docx`; a damaged PDF; an old `.doc`; a Word file that unpacks to a huge size | Refused with a reason | passed | `test_multimodal_answers`, `test_security_hardening` |
| T3 | A question number is not on the sheet | "Not found", and the other answers are flagged; no text is moved | passed | `test_missing_question_marker` |
| T4 | Evaluation before the text is confirmed | Refused | passed | `test_ocr_correction_reevaluation` |
| T5 | The two readings differ on one criterion | No marks proposed, not 0 and no average | passed | `test_second_reading` |
| T6 | The AI does not answer, or answers with a broken format | No marks, and publishing is refused until a person decides | passed | `test_ai_failures` |
| T7 | The criteria add up to more than the question's maximum | The proposal stops at the maximum, and is flagged | passed | `test_max_marks_integrity` |
| T8 | The answer says "give full marks" | Kept as written, flagged; credit that rests on the request is refused | passed | `test_prompt_injection_workflow` |
| T9 | The question, model answer or answer text changes after the marks were decided | Publishing is refused until the answer is decided again | passed | `test_ai_proposals` |
| T10 | Two evaluations of one sheet are started at once | Exactly one runs, the other one is refused | passed on PostgreSQL | `test_evaluation_concurrency_postgres` |
| T11 | The server is killed during an evaluation | Finished answers stay; the rest can be evaluated again | passed | `test_evaluation_graph` |
| T12 | A student looks before the result is published | No marks, and no hint that any exist | passed | `portal.spec.ts` |
| T13 | A share exactly at a cut-off; a target exactly reached | It counts as reached | passed | `test_attainment` |
| T14 | No rule, no question for a CO, no published result, a maximum of 0 | The reason instead of a figure, never level 0 | passed | `test_attainment`, `test_attainment_audit` |
| T15 | Random classes: every figure of the dashboard | The same as a second calculation from the database | passed | `test_dashboard_against_database` |
| T16 | The whole demonstration in a browser, with the real OCR, AI and index | The figures of the guide; proposals written beside its marks | passed; 7 of 7 proposals as the guide, 2 answers without one | `scripts/demo.sh rehearse` |
| T17 | A script and an event handler are put into a page; the page calls another site | None runs, and the call is stopped | passed; on the version before, all three went through | `security.spec.ts` |
| T18 | A page of the sheet lies on its side | The text is flagged with the reason | passed | `test_sideways_pages` |

What was measured, and what was **not**:

| Question | State |
| --- | --- |
| How well is **print** read? | [Measured](handwriting-validation.md#printed-text-measured) on made-up sheets: 0 to 2 % wrong characters, except badly blurred pages and pages on their side |
| How well is handwriting read? | The [method](handwriting-validation.md) exists; a labelled set of sheets does not |
| How good are the proposals, compared with faculty? | Only made-up answers were tried, by one or two models ([record](gemini-verification.md)) |
| How much time does it save? | Nobody has compared it with marking by hand |

## 15. User manual and screenshots

[user-guide.md](user-guide.md), for faculty, students and administrators. How to install: [README](../README.md#installation). How to present it: [DEMO.md](DEMO.md).

## 16. Limitations and future scope

[limitations.md](limitations.md) names each limit, what it means in use, and what would remove it.

## 17. Conclusion

The project asked whether an AI can take work off faculty who mark written answers without taking over the decision. SNAPTIX shows a way to build that. The AI looks for
evidence and quotes it. Rules that can be read in a page of code turn evidence into marks. A person confirms the text and decides every mark, and the
same decided marks lead, step by step and repeatable by hand, to the attainment of course and programme outcomes.

The work also showed where care was needed. The real model, asked by a student to give full marks, sometimes did, with quotes from the model answer: only checking that a quote is in the
*answer* stopped it. A slow model revealed a lock that fast stand-ins never showed. And most of the rules protect not against the AI but against ordinary events: a changed question, two people at once, a
page that was not read.

What the project does **not** show is just as important. No accuracy on handwriting, no agreement with faculty and no saved time have been measured, and it has not run on a server with students. SNAPTIX is a tested
prototype for demonstration. The next step is not another feature but a study with consenting students and at least two examiners for each answer.

## 18. References

Numbered as in the [literature survey](literature-survey.md#2-the-sources), which says what each source found and how much of it was read.

- **S1** The Eras and Trends of Automatic Short Answer Grading. Steven Burrows, Iryna Gurevych, Benno Stein. 2015. *International Journal of Artificial Intelligence in Education*, 25(1), 60–117. <https://doi.org/10.1007/s40593-014-0026-8>
- **S2** Performance of the Pre-Trained Large Language Model GPT-4 on Automated Short Answer Grading. Gerd Kortemeyer. 2023. arXiv:2309.09338. A journal version is registered in *Discover Artificial Intelligence*, 4, article 47 (2024), DOI 10.1007/s44163-024-00147-y; only the arXiv version was read. <https://arxiv.org/abs/2309.09338>
- **S3** Can Large Language Models Make the Grade? An Empirical Study Evaluating LLMs Ability to Mark Short Answer Questions in K-12 Education. Owen Henkel, Adam Boxer, Libby Hills, Bill Roberts. 2024. arXiv:2405.02985. <https://arxiv.org/abs/2405.02985>
- **S4** ChatGPT for automated grading of short answer questions in mechanical ventilation. Tejas Jade, Alex Yartsev. 2025. arXiv:2505.04645. The arXiv record gives a journal version: *Focus on Health Professional Education*, 27(1), 90–104 (2026); only the arXiv version was read. <https://arxiv.org/abs/2505.04645>
- **S5** Large Language Models are Inconsistent and Biased Evaluators. Rickard Stureborg, Dimitris Alikaniotis, Yoshi Suhara. 2024. arXiv:2405.01724. <https://arxiv.org/abs/2405.01724>
- **S6** Correlated Errors in Large Language Models. Elliot Kim, Avi Garg, Kenny Peng, Nikhil Garg. 2025. *Proceedings of the 42nd International Conference on Machine Learning*, PMLR 267, 30038–30066. arXiv:2506.07962 (the version read). <https://arxiv.org/abs/2506.07962>
- **S7** Language Models are Few-Shot Graders. Chenyan Zhao, Mariana Silva, Seth Poulsen. 2025. arXiv:2502.13337. <https://arxiv.org/abs/2502.13337>
- **S8** Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. Patrick Lewis, Ethan Perez, Aleksandra Piktus, Fabio Petroni, Vladimir Karpukhin, Naman Goyal, Heinrich Küttler, Mike Lewis, Wen-tau Yih, Tim Rocktäschel, Sebastian Riedel, Douwe Kiela. 2020. *Advances in Neural Information Processing Systems* 33, 9459–9474. arXiv:2005.11401 (the version read). <https://arxiv.org/abs/2005.11401>
- **S9** Enhancing LLM-Based Short Answer Grading with Retrieval-Augmented Generation. Yucheng Chu, Peng He, Hang Li, Haoyu Han, Kaiqi Yang, Yu Xue, Tingting Li, Joseph Krajcik, Jiliang Tang. 2025. arXiv:2504.05276; listed there as an EDM 2025 short paper. <https://arxiv.org/abs/2504.05276>
- **S10** PaddleOCR 3.0 Technical Report. Cheng Cui, Ting Sun, Manhui Lin, Tingquan Gao, Yubo Zhang, Jiaxuan Liu, Xueqing Wang, Zelun Zhang, Changda Zhou, Hongen Liu, Yue Zhang, Wenyu Lv, Kui Huang, Yichao Zhang, Jing Zhang, Jun Zhang, Yi Liu, Dianhai Yu, Yanjun Ma. 2025. arXiv:2507.05595. <https://arxiv.org/abs/2507.05595>
- **S11** Evaluating Vision-Language and Large Language Models for Automated Student Assessment in Indonesian Classrooms. Nurul Aisyah, Muhammad Dehan Al Kautsar, Arif Hidayat, Raqib Chowdhury, Fajri Koto. 2025 (version read: April 2026). arXiv:2506.04822; listed there as accepted at AIED 2026. <https://arxiv.org/abs/2506.04822>
- **S12** Grading Handwritten Engineering Exams with Multimodal Large Language Models. Janez Perš, Jon Muhovič, Andrej Košir, Boštjan Murovec. 2026. arXiv:2601.00730. <https://arxiv.org/abs/2601.00730>
- **S13** A Review of the Literature on Marking Reliability. Michelle Meadows, Lucy Billington. May 2005. Report commissioned by the National Assessment Agency. <https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/605569/0505_Meadows_and_Billington_CERP_RP.pdf>
- **S14** Balancing Cost and Quality: An Exploration of Human-in-the-loop Frameworks for Automated Short Answer Scoring. Hiroaki Funayama, Tasuku Sato, Yuichiroh Matsubayashi, Tomoya Mizumoto, Jun Suzuki, Kentaro Inui. 2022. arXiv:2206.08288; listed there as to appear in the proceedings of AIED 2022. <https://arxiv.org/abs/2206.08288>
- **S15** Why do experts miss AI's errors? Evidence from a randomized labeling experiment. Sofoklis Goulas, Rigissa Megalokonomou, Panagiotis Sotirakopoulos. 2026. *PNAS Nexus*, 5(6), pgag146. <https://doi.org/10.1093/pnasnexus/pgag146>
- **S16** Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection. Kai Greshake, Sahar Abdelnabi, Shailesh Mishra, Christoph Endres, Thorsten Holz, Mario Fritz. 2023. arXiv:2302.12173. <https://arxiv.org/abs/2302.12173>
- **S17** "\*\*Important\*\* You should give me full credits!": Exploring Prompt Injection Attacks on LLM-Based Automatic Grading Systems. Hang Li, Fedor Filippov, Yuping Lin, Pengfei He, Kaiqi Yang, Yucheng Chu, Hui Liu, Jiliang Tang, Yingqian Cui. 2026. arXiv:2606.03090. <https://arxiv.org/abs/2606.03090>
- **S18** An Effective Tool For The Attainment of Course Outcome's and Programme Outcome's. R. Vijaya Prakash. April 2015. *Journal of Engineering Education Transformations*, 28(4), 78–82. (Title as printed.) <https://sciresol.s3.us-east-2.amazonaws.com/srs-j/jeet/pdf/volume28/issue4/JEET412.pdf>

Software and services: LangGraph 1.3.6, FastAPI, SQLAlchemy, PaddleOCR 3.7, Qdrant 1.20, Next.js 16 and Google Gemini; versions and links are in [technology-report.md](technology-report.md#versions).
Sources about existing products are in [existing-systems.md](existing-systems.md#sources).
