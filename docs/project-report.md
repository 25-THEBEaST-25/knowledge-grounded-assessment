# Project report: abstract, scope, modules and diagrams

The parts of the major-project report that describe the system as a whole. Every diagram here shows the code of this repository, not a
plan. Details are in the documents linked from each section, which are not repeated here.

## Contents

1. [Abstract](#1-abstract)
2. [Problem, objectives and scope](#2-problem-objectives-and-scope)
3. [Existing and proposed system](#3-existing-and-proposed-system)
4. [Modules](#4-modules)
5. [Use cases](#5-use-cases)
6. [Data flow](#6-data-flow)
7. [Classes of the evaluation](#7-classes-of-the-evaluation)
8. [Sequences](#8-sequences)
9. [Database](#9-database)
10. [Results: what was tested and what was not](#10-results-what-was-tested-and-what-was-not)
11. [Limitations and future scope](#11-limitations-and-future-scope)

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

The [problem statement](../README.md#problem-statement) and the [objectives](../README.md#objectives) are in the README.

| In scope | Out of scope |
| --- | --- |
| Tests with a question paper, model answers and a rubric, at one college | Papers with a choice ("answer any two") |
| Printed and handwritten sheets as PDF, Word, PNG or JPEG | Audio, video, and answers typed into the application |
| Text answers and choice questions; drawings, maths and code if switched on | Running a student's code, solving algebra |
| A proposal with its evidence, and a person's decision | Marks without a person |
| Direct CO, PO and PSO attainment from published results | Surveys, and a view of a programme across several faculty members |
| Demonstration and evaluation | Use for real marks, before the open points of the [production checklist](deployment.md#production-readiness-checklist) are settled |

## 3. Existing and proposed system

How answers are marked today, by hand and with other products, is in the [existing system analysis](existing-systems.md); research is in the
[literature survey](literature-survey.md). Both are drafts whose sources the team still has to check. The [proposed system](proposed-system.md) has the
workflow, who decides what, advantages and limitations.

## 4. Modules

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

## 5. Use cases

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

## 6. Data flow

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

## 7. Classes of the evaluation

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

## 8. Sequences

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

## 9. Database

The [ER diagrams with every table and column](database.md) are generated from the models. A smaller diagram and the rules that the schema enforces are in
[architecture.md](architecture.md#4-database-layer-and-important-entities).

## 10. Results: what was tested and what was not

How to run every suite, and what passing tests do not show, is in [testing.md](testing.md).

| Question | State |
| --- | --- |
| Does the workflow do what it should, and refuse what it must? | Automated tests of the backend on SQLite, those that depend on the database also on PostgreSQL, and browser tests of the pages |
| Are the figures for CO, PO and PSO right? | Checked against a class worked out by hand ([obe-attainment.md](obe-attainment.md)) |
| Do the real services work? | A real Qdrant and the real PaddleOCR (printed text) run in GitHub Actions. Gemini: see [gemini-verification.md](gemini-verification.md) |
| How well is handwriting read? | **Not measured.** The [method](handwriting-validation.md) exists; a labelled set of sheets does not |
| How good are the proposals, compared with faculty? | **Not measured** |
| How much time does it save? | **Not measured** |

## 11. Limitations and future scope

The full lists are in the README: [known limitations](../README.md#known-limitations) and [future scope](../README.md#future-scope).
