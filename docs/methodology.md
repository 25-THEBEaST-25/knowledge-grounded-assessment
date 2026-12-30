# Methodology and algorithms

How SNAPTIX was built, and the rules it calculates by. Each algorithm names the module that holds it. None of these rules is learned from data;
where a number is a choice and not a measurement, it says so.

1. [How the project was built](#1-how-the-project-was-built)
2. [Splitting a sheet into answers](#2-splitting-a-sheet-into-answers)
3. [Finding approved passages](#3-finding-approved-passages)
4. [Evaluating one answer](#4-evaluating-one-answer)
5. [Comparing the two readings](#5-comparing-the-two-readings)
6. [From evidence to marks](#6-from-evidence-to-marks)
7. [Confidence](#7-confidence)
8. [CO, PO and PSO attainment](#8-co-po-and-pso-attainment)
9. [How it was checked](#9-how-it-was-checked)

## 1. How the project was built

In small steps, each on a branch of its own with its tests, and joined through pull requests that run every test on SQLite and PostgreSQL. Three rules
shaped the design:

- **The AI supplies evidence, rules calculate, a person decides.** So the AI cannot be the reason for a mark that nobody checked.
- **A failure is reported and never turned into a value.** No text, no mark and no attainment figure is made up.
- **What a person decided is never changed silently.** A changed question or text asks for a new decision.

## 2. Splitting a sheet into answers

`answer_sheet`, `question_numbers`, `answer_mapping`

```text
pages  = pages of the PDF, pictures and typed text of the Word file, or the one picture
lines  = for each page: OCR lines with confidence and position, in reading order
for each line that may start with a question number ("Q1(a)", "1 a)", "Ans 2"):
    decide for the whole sheet whether these numbers are questions or a list inside an answer
    unclear -> keep the text together and flag the answers around it
answer = text from its number to the next one, also over a page break
question of the paper with no number on the sheet -> "not found", and every answer of this sheet is flagged:
    the missing answer may stand inside one of them
text above the first number -> heading (often the name): shown to faculty, never sent to the AI
```

OCR confidence of an answer is the mean over its lines. One line below 0.5 flags the answer even if the mean is good.

## 3. Finding approved passages

`rag_service`

```text
on approval:  split question, model answer, rubric and notes into passages of at most 900 characters, overlapping by 120
              vector = gemini-embedding-001(passage); store it with assessment, question and kind
on evaluation: query = question + answer (without identifiers, at most 2000 characters)
              the 4 passages with the highest cosine similarity, only of this assessment, only of this question or the notes
              drop any passage that is not approved now
```

There is no minimum similarity. The numbers 900, 120 and 4 are choices; no experiment compared them with others.

## 4. Evaluating one answer

`evaluation_graph`, `orchestrator`. The drawing, conditions and state are in [ai-workflow.md](ai-workflow.md#the-graph).

```text
stop if the stored proposal is still valid, or the question waits for approval
no answer, approved rubric or model answer        -> no marks, a person decides
type = fixed patterns on question and answer      (TEXT, MATH, CODE, VISUAL, MCQ or MIXED; no AI)
MCQ with one clear option                         -> compare the option with the model answer
otherwise                                         -> retrieve; reading 1; reading 2 with the same input
a reading fails, or its reply breaks the format   -> no marks
the readings differ on any criterion              -> no marks
the answer or question changed meanwhile          -> discard everything
otherwise                                         -> marks by section 6, as a proposal
```

## 5. Comparing the two readings

`consensus_judge`. A criterion agrees if it has one and the same status in both readings. One criterion that differs is enough for no proposal at all. Statuses are never averaged,
and neither reading is preferred. Of two readings that agree, the lower confidence is kept.

## 6. From evidence to marks

`assessment_engine`

| Status the AI gave the criterion | Marks |
| --- | --- |
| `SATISFIED` | all of the criterion |
| `PARTIAL` | half, only if the approved rubric allows partial credit; else 0 |
| `MISSING`, `INCORRECT` | 0 |
| `UNCERTAIN`, or none | 0, and a flag for the person |

`proposal = min(sum of the criteria, maximum of the question)`

**Example**, sheet `23CS002` of the [demonstration](DEMO.md#the-class), Q1(a) for 4 marks: "Client sends SYN" (1) `SATISFIED`, "Server replies SYN-ACK" (2, partial credit)
`SATISFIED`, "Client sends ACK" (1) `MISSING`: 1 + 2 + 0 = **3 of 4**.

## 7. Confidence

`policy`: `overall = min(OCR, question match, AI)`. From 0.90 the answer is a candidate, from 0.75 a review is recommended, below it is mandatory; any flag makes it
mandatory. The three limits are **provisional engineering values**, and the AI's own confidence is only a hint. Confidence changes no marks and publishes nothing:
a person decides every answer.

## 8. CO, PO and PSO attainment

`attainment`, `programme_attainment`. Every value in capitals is entered by the college.

```text
student's percentage for a CO = marks in its questions / maximum of these questions x 100    (published results of current sheets)
share  = students with percentage >= TARGET / students with a result for this CO x 100
level  = 3 if share >= CUT-OFF 3, else 2 if >= CUT-OFF 2, else 1 if >= CUT-OFF 1, else 0
with WEIGHTS: level = sum(level in each assessment x its weight) / sum(weights)

weighted mean:    PO = sum(CO level x STRENGTH) / sum(STRENGTH)
scaled strength:  PO = sum(CO level x STRENGTH) / (3 x number of COs used)
```

Shares are compared before they are rounded, in exact fractions. A CO without a level is left out and named; it does not count as 0. Without any CO, student or maximum there is
no division: the figure is missing, with its reason. Worked examples: [the demonstration](DEMO.md#the-presentation-15-minutes) (five students, for the viva) and
[a class of ten](obe-attainment.md#8-a-whole-class-by-hand).

## 9. How it was checked

Automated tests, a second calculation written separately, and rules taken out on purpose to see a test fail. What was done and what came out is in the
[test and security report](test-report.md). What was **not** measured: the accuracy on handwriting, the agreement of proposals with faculty, and the time saved.
