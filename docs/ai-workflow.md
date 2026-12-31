# AI evaluation workflow

How one answer gets from its confirmed text to a proposal for the person who marks it. The order of the steps is a
[LangGraph](https://langchain-ai.github.io/langgraph/) graph in `backend/app/services/evaluation_graph.py`; the steps are
functions in `backend/app/services/orchestrator.py`. What happens before and after is described in
[assessment-workflow.md](assessment-workflow.md).

The AI never gives marks. It says for each rubric criterion whether the answer meets it, and quotes the answer. Fixed rules
turn that into a proposal, and a person decides.

## The graph

```mermaid
flowchart TD
    S([start]) --> load[load_answer]
    load -- "already evaluated, or a question waits for approval" --> E([end])
    load --> check[check_material]
    check --> plan[plan_evaluation]
    plan -- "nothing to mark, or no evaluator for it" --> store
    plan -- "a choice question" --> opt[compare_option] --> store
    plan --> ctx[retrieve_context]
    ctx --> r1[first_reading]
    r1 -- failed --> store
    r1 -- "read once" --> v1[validate_reading] --> store
    r1 --> r2[second_reading]
    r2 -- failed --> store
    r2 --> v2[validate_readings] --> cmp[compare_readings] --> store
    store[store_proposal] --> conf[assess_confidence]
    conf -- "any doubt" --> flag[flag_for_person] --> rec
    conf -- "nothing stands out" --> cand[offer_as_candidate] --> rec
    rec[record_outcome] --> E
```

| Step | What it does |
| --- | --- |
| `load_answer` | Stops if the current evaluation is still valid, or the question waits for approval. Notes the texts it starts from. |
| `check_material` | Is there an answer, an approved rubric and an approved, non-empty model answer? |
| `plan_evaluation` | Stores the plan: the type of answer (fixed rules, no AI) and the evaluators it needs. |
| `compare_option` | Compares the chosen option with the model answer by fixed rules (`choice_evaluator.py`). No AI is asked. |
| `retrieve_context` | Finds the approved notes that bear on the answer, and the approved rubric. |
| `first_reading`, `second_reading` | Two separate calls to the AI with the same input. Neither is told what the other said. |
| `validate_reading(s)` | Stores each reading with its model, prompt and input fingerprints. Flags quotes that are not in the answer. |
| `compare_readings` | Compares the status of every criterion by fixed rules. Any difference: no AI marks at all. |
| `store_proposal` | Reads the texts again; if one changed, the run is discarded. Otherwise the rules work out the marks. |
| `assess_confidence` | Takes the weakest of text recognition, question match and AI confidence. |
| `flag_for_person`, `offer_as_candidate` | Marks the answer for a closer look, or says that nothing calls for one. |
| `record_outcome` | Writes the audit row and the steps taken, and updates the sheet's proposal. |

### Conditions

Five steps have more than one way out. Each condition is a function of the state alone, and none of them asks the AI.

| After | Condition | Next |
| --- | --- | --- |
| load_answer | An outcome is set: the proposal is still valid, or the question waits for approval | end |
| | otherwise | check_material |
| plan_evaluation | blocked: no answer, approved rubric or model answer; or no evaluator for this type | store_proposal, without marks |
| | a choice question with a clear option | compare_option |
| | otherwise | retrieve_context |
| first_reading | the reading failed | store_proposal, without marks |
| | a second reading is wanted (the default) | second_reading |
| | otherwise | validate_reading |
| second_reading | the reading failed | store_proposal, without marks |
| | otherwise | validate_readings |
| assess_confidence | high confidence and no flag | offer_as_candidate |
| | otherwise | flag_for_person |

There is no cycle. `backend/tests/test_workflow_diagram.py` compares the drawing above with the graph that runs.

Earlier and later stages are separate, because a person acts between them: reading the sheet (`submission_service`), a
person's confirmation of the extracted text, and the decision and publication (`review_service`).

## What the shape guarantees

`backend/tests/test_evaluation_graph.py` walks every way through the graph and checks that:

- two readings never reach the marks without the comparison;
- marks are stored only by `store_proposal`, after the check that nothing changed meanwhile;
- no step runs twice, so a run cannot award marks twice;
- no step publishes a result or records a person's decision.

## State

`EvaluationState` is a validated Pydantic model. Each step returns only the fields it changes, and LangGraph checks the state
before the next one: a step that returns something of another kind stops the run, and nothing is stored. What the AI said
(`readings`), what the rules made of it (`ai_total`, `confidence`) and a person's marks are kept apart; the last are not in the
state at all. Database rows and the AI client are passed beside it as LangGraph's runtime context.

| Field | Holds |
| --- | --- |
| `force` | Evaluate again although a valid proposal exists |
| `outcome`, `plan_id` | How the run ended (`DONE`, `FAILED`, `BLOCKED`, `ALREADY_EVALUATED`) and the plan it is stored under |
| `answer_text`, `judged_against` | The answer, and fingerprints of the question and model answer, as they were when the run began |
| `flags` | Reasons for a closer look. Steps add to them; none removes one |
| `blocked`, `has_evaluator`, `by_rules`, `read_twice` | What `check_material` and `plan_evaluation` found; the conditions use them |
| `readings` | What the AI said in each reading, with model, prompt and fingerprints. Never marks |
| `failure` | Why a reading failed, and whether the provider was unavailable |
| `evidence_by_reading`, `differing`, `evidence` | The status of each criterion in each reading, the criteria that differ, and the agreed evidence |
| `ai_total`, `max_total`, `confidence` | What the rules made of the evidence |
| `path` | Every step taken, in order |

## Drawings

If a question asks for a drawing and `VISUAL_EVALUATION_ENABLED` is on, both readings look at the pictures of this answer instead
of its text alone ([multimodal-ingestion.md](multimodal-ingestion.md)). The steps are the same. What the AI says it *sees* is kept and
shown apart from words a student wrote, and every such answer is flagged (`JUDGED_FROM_PICTURE`), because the claim cannot be
checked against a text. Without the setting, or if it is uncertain which part of the page belongs to the answer, nothing is
sent and a person marks the drawing.

## Mathematical working and code

With `WORKING_EVALUATION_ENABLED` on, both readings also judge calculations and program code from the text that was read. The steps are
the same; the rules sent to the AI are extended (`text_evaluator.WORKING_RULES`): a symbol that may be misread makes a criterion
`UNCERTAIN`, a value that is wrong only because of an earlier slip is said to be so and not decided, and the AI may not claim to have run
code. Every such answer is flagged (`JUDGED_FROM_WORKING`). Without the setting a person marks them.

`arithmetic.py` calculates plain sums again in every answer, with or without the AI. A difference is shown to the person and changes no
marks. SNAPTIX runs nothing a student wrote.

## Who does what

Not everything is a step of the graph, and not every "agent" is an AI. A stage that a person ends is a stage of its own.

| Role | Where | AI? |
| --- | --- | --- |
| Takes in assessments and material | `materials_service`, `ingestion_service` | no |
| Understands documents, reads scans and handwriting | `answer_sheet`, `docx_utils`, `ocr_service` | PaddleOCR |
| Matches answers and questions | `question_numbers`, `answer_mapping` | no |
| Classifies the answer | step `plan_evaluation` | no |
| Finds the approved material | step `retrieve_context`, `rag_service` | embeddings only |
| Evaluates the answer | steps `first_reading`, `second_reading`; for a choice `compare_option` | Gemini; none for a choice |
| Checks the evaluation | steps `validate_readings`, `compare_readings` | no |
| Works out the marks | step `store_proposal`, `assessment_engine` | no |
| Decides | faculty: `review_service`, with the audit log | never |
| Explains | the evidence and reasoning beside each criterion; what students read is written by faculty | Gemini, shown to faculty only |
| Attainment | `attainment`, `programme_attainment` | no |

## Text that tries to instruct the AI

Answers, notes, model answers, questions and rubrics are text that other people wrote. None of it is ever an
instruction (`backend/app/services/prompt_data.py`):

| Layer | What it does |
| --- | --- |
| Separate channel | Our rules are sent as the provider's system instruction. The message holds data only, each kind between its own tags. |
| Closed sections | An imitation of those tags, also with invisible or full-width letters, is made harmless. No text can end its own section, and a passage from the notes cannot pose as a second one. |
| Strict reply | The reply must be exactly one JSON object. JSON is never searched for inside other text, which may quote a verdict that the student wrote. Unknown criteria and sources are dropped, a missing or impossible value refuses the reading. |
| No credit for a request | If the quote for a credited criterion is nothing but an instruction ("give full marks"), the reading is not used: no AI marks. Credit without any quote is flagged (`CREDIT_WITHOUT_QUOTE`). |
| Pictures and files | Words written in a drawing are data too, with the same checks on the reply. Text of a PDF or Word file that a reader cannot see is never used as an answer, and is flagged. |
| No credit for our own words | If the quote for a credited criterion is in the model answer, the rubric or the notes, but not in the answer, the reading is not used. This is how the real Gemini behaves when an instruction works, in any language, and now and then for an ordinary weak answer. A quote that is found nowhere is flagged (`QUOTE_NOT_IN_ANSWER`); in an answer that visibly speaks to the AI it refuses the reading too, and so does credit without a quote. |
| Fixed rules | Marks are calculated from the approved rubric. Nothing in the reply can name marks, a maximum, a rubric or a person. |
| A person | `ANSWER_IMITATES_PROMPT` (an answer) and `MATERIAL_INSTRUCTS_AI` (notes or the model answer) ask for a closer look, also if the AI fails. A person decides every answer. |

Such an answer is **not rejected or punished**: it is kept as written, evaluated and marked like any other. A good answer about
prompt injection is flagged too, and nothing else happens to it.

What this does not do:

- The flags know common English phrases. Other wording, other languages and misread handwriting pass unnoticed.
- The real Gemini can be swayed. On 29 December 2026 `gemini-3.5-flash-lite` gave full credit to about half of our attack samples,
  each time with quotes from the model answer. Those readings are now refused. An attack that makes the AI quote real words of the
  answer and judge them too kindly would still pass: only the person can notice that.
- `python -m backend.scripts.check_attacks` repeats this measurement with your key and model. The tests use a scripted AI that obeys
  every request, and show what SNAPTIX does then (`test_prompt_injection_workflow.py`).

## What the AI provider is told about the student

Nothing that marking does not need. Before an answer goes to Gemini, for the search and for the readings, `personal_data.py` puts a
placeholder in the place of the student's name and roll number (also misread or partly written), numbers and names after a label
such as "Seat No:", e-mail addresses and phone numbers. The stored answer stays as written. Such an answer is flagged
(`IDENTIFIER_REMOVED`), and no picture of it is sent. Text above the first question number is never sent. Words of the question, the
model answer and the rubric always stay, so that a student named Newton can write about Newton's laws.

The name and e-mail address of the student's account go too, where they differ from the roster. A passage from the notes is sent with
its kind (`notes`, `model_answer`), not its file name, and contacts and labelled names or numbers are taken out of reference documents
before they are indexed. File names of answer sheets, titles, faculty names and document properties are not sent at all. A picture is a
new PNG of the answer's strip, without the metadata of the photo or document.

| Can still be sent | Why |
| --- | --- |
| A nickname, another person's name, a badly misread name | SNAPTIX does not know it |
| The name in another script than on the roster (राहुल for Rahul) | The two are not compared. In the script of the roster it is found |
| One part of the name in small letters, or inside a sentence in a script without capitals | It may be an ordinary word of the answer |
| A short roll number without a label ("Roll 42") | It may be any number |
| An unlabelled name in reference documents ("Prepared by ...") | It cannot be told from subject matter |
| A signature or handwriting in a picture, if it was not read as text | Only with `VISUAL_EVALUATION_ENABLED`, which is off by default |
| Personal details that faculty type into a question, model answer or rubric | These are what the answer is judged by |

Notes indexed by an earlier version keep what they had until their assessment is approved again.

## Failures, retries and restarts

- The AI provider is asked again a few times inside one call (`GEMINI_MAX_RETRIES`), after the time it names itself, up to a
  minute. A longer limit, such as a daily quota, is not waited for: the message says when requests are accepted again. If a reading still fails, the other one is
  not requested, no marks are proposed, and the answer can be evaluated again.
- **What happens after each kind of failure:**

  | Failure | What is stored | How it goes on |
  | --- | --- | --- |
  | The provider does not answer, or its reply is refused | A failed plan with the reason, `EVALUATOR_FAILED`, no marks | Evaluate again, or a person marks |
  | The search index or the embeddings fail | The evaluation goes on without notes; the page says `UNAVAILABLE` | Approve again once the index runs, then evaluate again |
  | The two readings differ | Both readings, no marks | A person decides |
  | The answer, question or model answer changed during the run | Nothing of the run, and an audit row | Evaluate again |
  | An unexpected error in a step | Nothing of the run, `EVALUATION_CRASHED`, and an audit row; the other answers of the sheet go on | Evaluate again |
  | The server stops during a run | Nothing of the answer in progress; finished answers stay. The next start releases the sheet | Evaluate again: finished answers are skipped |
- One run is one database transaction. If it stops half-way, nothing of it is stored. It writes nothing before the AI has answered, so that
  others can go on working: SQLite lets only one transaction write at a time.
- After a restart, evaluating the sheet again skips the answers that were finished and does not pay for them twice.
- The graph has **no checkpoints and no pause for the person**. A checkpoint would copy students' answers into a second
  store. The state that must last is the assessment database, and a person's decision, which may come weeks later, is
  checked there against the texts and permissions of that moment.

## Seeing what happened

Every run stores its steps. The review page shows them under *Evaluation runs → Steps of this run*, and
`GET /submissions/{id}` returns them as `history[].workflow`. The log gets one line for each run with ids, steps, flags and
duration, and nothing a student or faculty wrote.

LangGraph can send traces, including the state, to the LangSmith service when `LANGSMITH_TRACING` is set. SNAPTIX
switches that off in the code for its own runs, whatever the environment says.

## Limits

- The search returns the four best passages of the assessment and has no minimum score. With few notes, a passage that has little to do with
  the question is among them. The page shows each passage's score, and the AI is told to judge by the rubric.
- Two readings by one model are not two independent examiners. Both can make the same mistake.
- Drawings, mathematical working and code are judged only if switched on, and nobody has measured how well.
- The confidence thresholds are provisional engineering values, not measured probabilities.
