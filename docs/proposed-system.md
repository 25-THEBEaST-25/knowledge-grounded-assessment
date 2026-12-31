# Proposed system

This document describes the solution SNAPTIX proposes: how an answer sheet becomes a published result, who decides what,
and what speaks for and against the design. It describes the code in this repository. **Nothing here is a measured benefit:**
no use in a real exam is recorded, and neither the accuracy of SNAPTIX nor the time it takes has been measured.

Technical detail is in [architecture.md](architecture.md) and [assessment-workflow.md](assessment-workflow.md). Words such
as *owner*, *AI proposal* and *reading* are defined in the [glossary](../GLOSSARY.md). Sources written S1 to S18 are in the
[literature survey](literature-survey.md); products are compared in the [existing system analysis](existing-systems.md).
Both are drafts whose sources the team still has to check.

## Contents

1. [The problem in short](#1-the-problem-in-short)
2. [The idea](#2-the-idea)
3. [Proposed workflow](#3-proposed-workflow)
4. [Who does what](#4-who-does-what)
5. [How one answer is evaluated](#5-how-one-answer-is-evaluated)
6. [Course plans and CO attainment](#6-course-plans-and-co-attainment)
7. [Advantages](#7-advantages)
8. [Limitations](#8-limitations)

---

## 1. The problem in short

Marking handwritten answers by hand is slow, marks can vary between examiners, and students often get a total with little
explanation. Leaving the marks to an AI is no replacement: handwriting is misread, language models can be inconsistent or
manipulated, and faculty must stay responsible. The full statement is in the [README](../README.md#problem-statement).

## 2. The idea

**The AI proposes, fixed rules calculate, a person decides.**

- The AI judges an answer against each criterion of a rubric the owner approved, and quotes the answer. It is never asked
  for a mark.
- Fixed rules in Python turn those judgements into marks. The result is an **AI proposal**, which does not count.
- A person decides the **final marks** of every answer. Students see them only after somebody publishes the result.

Where the software cannot give a sound proposal it gives none and says why, instead of showing 0 or a guess.

## 3. Proposed workflow

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 340}}}%%
flowchart TD
    A["OWNER<br/>uploads question paper, model answers,<br/>rubric and notes; checks and approves them"]
    B["OWNER or STUDENT<br/>uploads the answer sheet"]
    C["AI and RULES<br/>PaddleOCR reads the sheet,<br/>rules split the text into answers"]
    D["GRADER or OWNER<br/>compares the text with the scan,<br/>corrects and confirms it"]
    A --> B --> C --> D --> E

    subgraph E["Evaluation of one answer"]
        Q["1. Question agent: RULES<br/>what kind of answer is it?"]
        R["2. Retrieval agent: SEARCH<br/>finds approved passages"]
        S1["3. Semantic agent: AI<br/>first reading"]
        S2["3. Semantic agent: AI<br/>second, separate reading"]
        J{"4. Consensus judge: RULES<br/>same status for<br/>every criterion?"}
        M["RULES<br/>calculate the marks"]
        Q -- "text, or partly text" --> R
        R --> S1 --> J
        R --> S2 --> J
        J -- "yes" --> M
    end

    M --> P["AI proposal"]
    J -- "no" --> N["No AI marks<br/>(empty, not 0)"]
    Q -- "a choice question" --> O["RULES<br/>compare the options"] --> M
    Q -- "only code, calculation or drawing,<br/>unless switched on" --> N
    P --> F["GRADER or OWNER<br/>decides the final marks of every answer"]
    N --> F
    F --> G["OWNER, or a GRADER the owner allows<br/>publishes the result"]
    G --> H["STUDENT<br/>sees final marks and comments"]
    G --> K["RULES<br/>calculate CO attainment"]
    L["FACULTY, in their course plan<br/>outcomes, question mapping, rule"] --> K
```

1. **Prepare.** The owner uploads the question paper, model answers, rubric and any reference notes. The software detects
   questions, marks and criteria; the owner corrects them and approves. A question without a text or a model answer is not
   approved. One without a rubric can be approved, but gets no AI proposal.
2. **Collect.** The owner uploads the scans or photos. If the owner opens uploads, students on the roster send their own
   sheet, once. The owner can permit one student to replace a sheet.
3. **Read.** PaddleOCR extracts the text, and rules assign it to questions by markers such as `Q1(b)`. Uncertain text and
   questions that were not found are flagged.
4. **Confirm.** A grader or the owner checks the text beside the scan, corrects it and confirms it for the whole sheet.
   Evaluation is refused until then, and any later correction needs a new confirmation.
5. **Evaluate.** Each answer goes through the four steps in [section 5](#5-how-one-answer-is-evaluated).
6. **Decide.** A grader or the owner accepts the proposal, enters other marks, or rejects the answer. The last two need a
   comment. An answer without a proposal can only be marked by hand.
7. **Publish.** This is refused until every answer has final marks. A published result is locked. To correct it, somebody
   allowed to publish must first unpublish it with a reason.
8. **Learn.** Students see their published marks and comments, and their own progress over time. Faculty see attainment for
   their course plan and an overview of their assessments.

Two more cases, not in the diagram, give no AI marks: the evaluation fails, or it cannot start because the rubric is missing or
no answer was found. A failed evaluation can be repeated; otherwise a person marks the answer.

## 4. Who does what

| Who | Does | Does not |
| --- | --- | --- |
| **AI** | PaddleOCR reads the handwriting. Gemini judges each rubric criterion (`SATISFIED`, `PARTIAL`, `MISSING`, `INCORRECT` or `UNCERTAIN`) and quotes the answer. Its embeddings are used to search the approved material | Give marks, change the rubric, accept or publish anything |
| **Fixed rules** | Split the sheet into answers, classify them, compare the two readings, calculate and limit marks, flag doubts, add totals, refuse steps that are not allowed yet, calculate attainment | Judge what an answer means, choose between two readings, decide final marks |
| **Owner** (faculty) | Prepares and approves the material, uploads sheets, manages the roster, graders and student access, publishes and unpublishes. May do everything a grader does | Change a published result without unpublishing it |
| **Grader** (faculty) | Checks and confirms the text, starts evaluation, decides marks. Publishes and unpublishes only if the owner allows it | Change the material, upload sheets, choose the team |
| **Student** | Uploads their own sheet if the owner opens uploads; sees their published results, comments and progress | See AI proposals, readings, unpublished results or other students' data |
| **Admin** | Manages accounts and who belongs to an assessment | See answer sheets or marks |

An assessment can have several graders, or none. The software records who decided each mark. It does not require a second
person.

## 5. How one answer is evaluated

The four parts are called agents, but they are ordinary steps in a fixed order. Only the third judges an answer.

| Step | What it does | Code (`backend/app/services/`) |
| --- | --- | --- |
| 1. Question agent | Rules look for signs of code, calculation, drawings and multiple choice, and record which evaluators the answer needs. Choice questions are compared by rules; maths, code and drawings go to the AI only if switched on | `orchestrator.classify_response`, `create_plan` |
| 2. Retrieval agent | Finds up to four passages in the material approved for this assessment. If the search is unavailable or finds nothing, this is recorded and shown, and the evaluation uses the model answer and rubric alone | `rag_service.retrieve` |
| 3. Semantic agent | Gemini gets the question, the student's answer, the model answer, the criteria and the passages, **twice in separate calls**. Neither reading knows of the other. Each is checked: a missing criterion makes it invalid, and a quote that is not in the answer is flagged | `text_evaluator.evaluate` |
| 4. Consensus judge | Rules compare the two readings, criterion by criterion | `consensus_judge.differing_criteria` |

**If the readings agree**, meaning that every criterion has the same status in both, rules calculate the marks
(`assessment_engine.score_response`). `SATISFIED` earns the criterion's full marks. `PARTIAL` earns half, if the rubric
allows partial credit. Anything else earns nothing, and `UNCERTAIN` is also flagged. The total cannot exceed the question's
maximum.

**If they differ on any criterion**, there are no AI marks. The judge does not average the readings or pick one. The person who
decides the marks sees both side by side, with the criteria that differ. The proposal cannot be accepted, because there is none.

**If either reading fails**, the evaluation of that answer fails: no marks, and it can be evaluated again.

An answer that mixes text with code, a calculation or a drawing request is judged on its text only, unless the evaluator for the
rest is switched on. It is flagged either way.

The second reading can be switched off (`SECOND_READING_ENABLED=false`). Each answer is then read once and nothing is
compared. More detail:
[Two readings and the consensus judge](assessment-workflow.md#two-readings-and-the-consensus-judge).

## 6. Course plans and CO attainment

A **course plan** belongs to one faculty member and one subject, and nobody else can open it. It covers the assessments in
that subject which they own at that moment. In it they enter:

- course outcomes (COs), programme outcomes (POs) and programme-specific outcomes (PSOs);
- a matrix of how strongly each CO supports each PO or PSO (1 to 3);
- which CO each question assesses (at most one);
- the **attainment rule**: a target mark in percent, and the cut-offs for levels 1, 2 and 3.

**Faculty enter the rule.** SNAPTIX has no default values and suggests none, because the method is the college's academic
policy. Until the rule is entered there are no attainment figures. After that, for each CO:

1. A student's final marks on the CO's questions are added up and divided by the maximum for those questions.
2. The student reaches the target if this percentage is at least the target mark. A student with an answer whose marks nobody
   decided, possible only in very old results, is left out of the CO, and the page says how many were.
3. The share is the number of students who reached it, divided by the other students with at least one such question.
4. The level is the highest cut-off the share reaches, or 0 if it reaches none.

Only published results of current sheets count. The figures are calculated whenever they are asked for and are not stored, so
unpublishing a result removes it at once. Every level is shown with its number of students. Questions without a CO are listed,
not guessed, and missing data is shown as missing, not as level 0.

**PO and PSO attainment** is calculated from the matrix and the CO levels by one of two common formulas. Which one applies is the
college's decision: faculty choose it, and until then nothing is calculated ([formulas and example](obe-attainment.md)).

Two simpler views use the same marks. Faculty see, over all assessments they own or grade, how many sheets wait for a person,
how many results are published and their mean percentage. Students see their own percentage per assessment and per question, with no comparison with others.

Code: `course_plans.py` and `attainment.py` in `backend/app/services/`.

## 7. Advantages

Each advantage is a property of the design, with the place it follows from. The last column says what it does **not** show.
File names without a path are in `backend/app/services/`.

| Advantage | Follows from | What it does not show |
| --- | --- | --- |
| **Reading errors can be corrected before the AI judges the answer.** Evaluation is refused until a person confirms the text | Code: `submission_service.ensure_ready_for_evaluation`. Reason: reading errors carry over into grading (S11) | That every error is noticed. How often PaddleOCR misreads our students' handwriting is unknown |
| **The arithmetic is repeatable and can be checked.** The same statuses and rubric always give the same marks, within the maxima | Code: `assessment_engine.py`. Reason: a model asked for scores favoured some numbers (S5), and judging rubric items with calculated scores has been studied (S7) | That the statuses are right |
| **An unsure AI is visible.** If two readings differ, a person sees both and no marks are suggested | Code: `consensus_judge.py`. Reason: models can disagree with themselves (S5) | That agreement means correct: a model can agree with itself and still be far from the examiner (S4) |
| **No result reaches a student before a person has decided every answer** | Code: `review_service.publish_result`. In two products we compared, checking the AI is left to the instructor ([limitation 2](existing-systems.md#limitations-the-existing-systems-share)) | That the person looks closely. Teachers "anchor strongly" on a mark they are shown (S15) |
| **A proposed mark can be traced and questioned.** The person who decides sees status, quote, reasoning and sources per criterion, beside the scan | Code: `read_models.response_view`, `text_evaluator.quote_in_answer` | That the AI's written reasoning explains how it really decided. The page labels it as generated |
| **Decisions leave a history.** Reviews are added, never overwritten, and a published result cannot be changed silently | Code: `review_service.record_review`, `unpublish_result`; `audit.py` | Protection from somebody with direct access to the database |
| **The AI is given the course's own material**, limited to what was approved for this assessment | Code: `rag_service.py`. Reason: retrieval raised accuracy in one small study, though agreement stayed low (S9) | That retrieval improves marking here: this is untested |
| **Failures are not turned into marks.** A failed evaluation, an unsupported kind of answer or a disagreement gives an empty proposal, never 0 | Code: `orchestrator._finalize`, `review_service.response_marks` | That every doubt leaves the marks empty: one criterion the AI calls `UNCERTAIN` earns 0 in the proposal, and is flagged |
| **Students get more than a total:** marks and rubric criteria per question, and the comment of the person who decided | Code: `my_results` in `backend/app/api/assessments.py` | That every answer has a comment: one is required only when marks are changed or rejected |
| **Attainment comes from the marks that were published**, without copying them into another tool | Code: `attainment.py`. None of the marking products' pages we read describes CO attainment ([limitation 5](existing-systems.md#limitations-the-existing-systems-share)) | PO or PSO attainment. At least one other product offers CO and PO attainment (vendor claim) |
| **The college keeps its own attainment policy** | Code: `course_plans.set_rule`. Reason: two ways of calculating gave different results for one course, and there was "no common ground" on the method (S18) | Whether the chosen rule is a good one |

None of these is claimed to be unique. The [existing system analysis](existing-systems.md#findings) finds that the contribution
is the combination: confirmed text, evidence per criterion, marks from fixed rules and a compulsory human decision.

## 8. Limitations

**What is not known**

- **Accuracy is not measured**, neither for reading handwriting nor for the AI proposals. The
  [benchmark](handwriting-validation.md) for handwriting exists, but no genuine answer sheets have been evaluated with it.
- **No time saving is claimed.** A person still confirms every sheet and decides every answer, so the work grows with the
  number of students. Two readings also need twice the Gemini calls of one.
- **Two readings are not two examiners.** The same model gets the same prompt twice and can make the same mistake twice. How
  often the readings differ, or agree on a mistake, is not known.
- **Confidence thresholds are provisional** defaults, not calibrated values. They only decide what is flagged.

**What it cannot do**

- **Drawings, calculations and code are left to a person** unless the college switches their evaluators on, and nobody has measured how
  well those judge. The rules that recognise them look for simple patterns and can be wrong.
- **The AI does not see the page**, except the pictures of a drawing if that is switched on. It gets the extracted text, so layout,
  sketches and crossed-out words can be lost.
- **A missed question marker** leaves an answer inside the one before it. The sheet is flagged, but a person has to sort it out.
- **A rubric cannot be replaced** once it was used for marking.
- **Attainment is direct only**, without surveys, and covers one faculty member's own courses.

**What can go wrong**

- **Text in an answer can try to influence the AI.** The student's answer is marked as untrusted data in the prompt, and it
  cannot change the rubric, the maxima or the arithmetic. It could still sway the status of a criterion and so the proposed
  marks. A warning in the prompt was the weaker of two defences tested in S17, and both readings get the same text. The
  person who decides is the real safeguard.
- **People can confirm or accept without looking.** The software requires the step but cannot tell how carefully it was done.
- **The marker sees the student's name** and roll number.
- **Answers leave the college.** Answer text and course material are sent to Google Gemini. This needs the college's approval
  before real student data is used.

**What it is not ready for**

- It is a prototype: one server process, local file storage, no single sign-on. No automated test uses the
  live Gemini service or PaddleOCR on real handwriting, so the tests check the software and not the quality of the AI.
- It has fewer functions than established products, for example no grouping of similar answers and no regrade requests:
  see [where existing systems are ahead](existing-systems.md#where-existing-systems-are-ahead-of-snaptix).

The full list is under
[known limitations and technical debt](assessment-workflow.md#known-limitations-and-technical-debt) and in the
[security notes](security.md#remaining-risks).
