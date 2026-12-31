# Viva preparation

Questions an examiner may ask, with short honest answers. The links lead to the proof. Learn the ideas, not the sentences: say it in your own words, and say
"we have not measured that" where it is true.

1. [The project](#1-the-project)
2. [Architecture](#2-architecture)
3. [AI and LangGraph](#3-ai-and-langgraph)
4. [Retrieval (RAG)](#4-retrieval-rag)
5. [OCR and documents](#5-ocr-and-documents)
6. [Marks and review](#6-marks-and-review)
7. [CO, PO and PSO](#7-co-po-and-pso)
8. [Database and concurrency](#8-database-and-concurrency)
9. [Security and privacy](#9-security-and-privacy)
10. [Testing](#10-testing)
11. [Hard questions](#11-hard-questions)

**In one minute:** SNAPTIX helps faculty mark written answers. It reads an answer sheet, finds the approved material for each question, and asks an AI which criteria of the
approved rubric are met and where the answer says so. Fixed rules turn this into proposed marks. A person confirms the text and decides every mark. The same
published marks then give the attainment of course and programme outcomes. It is a tested prototype; its accuracy on real answers has not been measured.

## 1. The project

**1. What problem does it solve?** Marking written answers takes long, reasons for marks are rarely written down, and outcome attainment is often calculated again by hand from the same
marks. SNAPTIX keeps the reason beside each mark and calculates attainment from what was published.

**2. What is new in it?** Not the single parts: AI grading, RAG and attainment tools exist. We join them so that each figure leads back to a sentence in an answer and to a person's
decision, and so that a disagreement or failure of the AI is visible. The [survey](literature-survey.md) says what others did.

**3. Does it replace the teacher?** No. No route in the program publishes a mark that a person has not decided. The AI cannot call the code that decides or publishes.

**4. Is it ready for real exams?** No. It is ready for a demonstration. Missing are measured accuracy, a run on a real server, an outside security review and the college's consent
to send answers to an AI provider.

**5. Who are the users?** Administrators manage people and see no answers. Faculty own assessments; graders help them. Students hand in sheets and see published results.

**6. Which part was hardest?** Not the AI call. It was keeping decisions valid when something changes: a corrected text, a changed question, two people at once, a server that stops in the middle.

## 2. Architecture

**7. Describe the architecture.** Next.js pages call a FastAPI server. It checks the rights and calls services. They use PostgreSQL or SQLite, file storage, Qdrant,
PaddleOCR in the same process, and Gemini outside ([picture](technology-report.md#the-parts)).

**8. Why is it not made of microservices?** One team, one course, one server. A single program gives us transactions over the whole step. We would split off the evaluation first, behind a job queue.

**9. Why FastAPI and not Django or Node?** The OCR and AI libraries are Python, and FastAPI checks each input against a type. Django would have brought an admin site, but our rights
depend on the assessment, not only on the role.

**10. What happens when the server stops during an evaluation?** Each answer is its own transaction. Finished ones stay, the one in progress leaves nothing, and at the next start the sheet is released so
that it can be evaluated again. A test kills the process to check this.

**11. Can you run several server processes?** Not today. At start the server releases all unfinished work, because it takes it for its own leftovers. A second process would release the first
one's work. Each claim would need an owner and an expiry time.

**12. How does a student's click become a stored sheet?** Session and CSRF token are checked before the file is read, then size and type, then a PDF or Word file is opened in a separate
process, then the file and a row are stored. Faculty start the reading.

## 3. AI and LangGraph

**13. Which model do you use?** The default is `gemini-3.6-flash`. Our full demonstration ran with `gemini-3.5-flash-lite`, because the default was overloaded and its free quota is small. We
say so in the [record](gemini-verification.md).

**14. What does LangGraph do here?** It runs the 15 steps for one answer, chooses the branch from the state, and checks the state after each step
([drawing](ai-workflow.md#the-graph)).

**15. Would plain Python not do?** Yes, with the same marks. As a graph we can list every path and test that none reaches the marks without the comparison. That test is the real gain.

**16. Is this a multi-agent system?** In the sense of separate roles: retrieval, evaluation, judging. Only the evaluator is an AI. The judge is a fixed rule. We do not call it more than
that.

**17. What is in the state?** The answer as it was at the start, flags, the readings, the agreed evidence, the calculated total and the path. A person's marks are not in it, so no step can touch them.

**18. Are there loops?** No. A request to the AI is repeated a limited number of times inside a step; the graph itself never goes back. So no answer can be marked twice in one run.

**19. Why no checkpointer?** An answer takes seconds, and nothing is written before the AI has replied. Starting that answer again is simpler than continuing it. For a graph that waits for a person,
a checkpointer would be needed.

**20. Then where is the human in the loop?** Between the graphs, not inside: a person confirms the text before the run and decides the marks after it. Both are stored in the database, so they survive a restart.

**21. Why two readings?** A model can answer the same question differently (source S5). If two readings differ on one criterion, that answer needs a person. We do not take the mean, because half of two
contradicting opinions is no opinion.

**22. Two readings by the same model: is that independent?** No. A mistake that it makes every time passes. A second provider would be better; we have not measured either.

**23. How do you stop hallucinations?** We cannot stop them. We limit them: the AI chooses from fixed statuses for approved criteria, must quote the answer, and a quote that is not in the answer is flagged. Its
reasoning can still be wrong, which is why it is labelled as generated.

**24. What if the AI is not available?** No marks are proposed, the page says why, and a person can mark by hand. In our own rehearsal the provider was overloaded for two answers, and that is
what happened. It is never counted as 0.

**25. What is prompt injection, and what do you do?** An answer that speaks to the AI, such as "give full marks". Rules and data are sent apart, the answer cannot close its own section, and such
phrases are flagged. That was not enough: on 29 December the real `gemini-3.5-flash-lite` gave full credit to about half of our attack samples, each time with quotes from the *model answer*. Now a reading that
credits words the student did not write is refused.

**26. Can you prove that injection is impossible?** No. Nobody can for today's models. So the damage is limited: the AI can influence a proposal, never a final mark.

**27. Did you train or fine-tune a model?** No. We have no labelled data for it, and with a rubric that changes for each question an instruction fits better.

## 4. Retrieval (RAG)

**28. Why do you need retrieval if the model answer is known?** For the notes. The rubric and model answer are read from the database anyway. The index adds the passages of the course
material that fit, so that the AI judges by what was taught.

**29. How does it work?** Approved text is split into passages of at most 900 characters with an overlap of 120. Each becomes a vector of 3,072 numbers. For an answer we take the
four nearest passages of the same assessment.

**30. Why 900 and four?** Chosen by us: a paragraph or two, and a short prompt. We compared no other values.

**31. Can it find material of another course?** The filter for the assessment is part of the search, and each passage is checked again with the database afterwards. Tests try it.

**32. What if nothing fits?** There is no minimum similarity, so a weak passage may be shown, with its score. Without an index the evaluation goes on with the rubric and model answer and says
that retrieval was unavailable.

**33. How do you know that the AI used the passages?** We know which ones it was given, and store them with the answer. Whether they changed its judgement we do not know.

## 5. OCR and documents

**34. Which files are read?** PDF with text or scanned, Word, PNG and JPEG. Others are refused with a reason ([details](multimodal-ingestion.md)).

**35. How accurate is it on handwriting?** We do not know. We tested printed text. The benchmark is built, but we have no labelled handwritten sheets with consent. That is why a person must
confirm the text.

**36. How does it know where an answer starts?** By the question numbers on the sheet, compared with the paper. A number inside an answer, such as a list, is judged from the whole sheet. In doubt the
text stays together and is flagged.

**37. What if a number is missing?** The answer is "not found", and the other answers of the sheet are flagged, because the text may be inside one of them. The program never guesses.

**38. Why PaddleOCR and not Google's?** It runs on our computer, so the pictures stay there, and it reports a confidence for each line. We made no comparison of accuracy.

**39. Can it mark diagrams?** A person does, unless a setting is switched on. We tried four drawings with one model. That is too little to recommend it.

## 6. Marks and review

**40. How are marks calculated?** Satisfied: all marks of the criterion. Partial: half, if the rubric allows it. Everything else: 0. The sum is limited by the question's maximum.
Example: 1 + 2 + 0 = 3 of 4 ([methodology](methodology.md#6-from-evidence-to-marks)).

**41. Why does the AI not give the marks itself?** A rule can be checked and repeated. With the same evidence it always gives the same marks, and faculty can see which criterion cost them.

**42. What does "100 % confidence" mean?** It is the lowest of three values: OCR, question match and what the model says about itself. The last one is not calibrated. It only sorts answers for attention
and never changes marks.

**43. What if faculty just press Accept every time?** Then the check is empty, and research says people do miss an AI's errors (S15). We show the quotes and warnings, and there is no button to accept all. We cannot
prevent it. A study should measure it.

**44. Can published marks be changed?** Only after the owner unpublishes with a reason and a message to the student. The earlier decision stays in the history.

**45. Can a student object?** Outside the program, by talking to faculty. There is no form for it.

## 7. CO, PO and PSO

**46. What is a CO, a PO, a PSO?** What a student can do after the course, after the programme, and after this branch of it. NBA asks colleges to show how far they are reached.

**47. How is CO attainment calculated?** For each student: marks in the questions of this CO divided by their maximum. Then the share of students at the target. Then the level by cut-offs. The college enters
the target and the cut-offs.

**48. Do it by hand for the demonstration.** Five students, CO1 is Q1(a) with 4 marks, target 50 %, cut-offs 40, 60, 80. Marks 4, 3, 4, 0, 0: three of five reach 2 marks, 60 %, **level 2**. CO2 is Q1(b) with 2
marks: 2, 0, 0, 0, 2: two of five, 40 %, **level 1**.

**49. And PO1?** CO1 has strength 3 and CO2 strength 1. Weighted mean: (2 × 3 + 1 × 1) ÷ (3 + 1) = **1.75**. Scaled strength: 7 ÷ (3 × 2) = **1.1667**. PSO1 has only CO2, with strength 2: **1**, or 2 ÷ 3 = **0.6667**.

**50. Why two formulas, and which is right?** Colleges use both, and they mean different things. The first says how well the linked COs were reached. The second also falls when the link is weak. The college decides; we
recommend none.

**51. What if a CO has no question?** It has no level, and the page says why. It is left out of the PO and named. Counting it as 0 would claim that everybody failed.

**52. What about division by zero?** No students, no maximum or no strengths: no division, no figure, but a reason. A maximum of 0 is reported as an error in the paper.

**53. Is a share of 59.99 % level 2 if the cut-off is 60?** No. We compare exact fractions before rounding. Exactly 60 % reaches it.

**54. How do you know the figures are right?** We worked out a class of ten [by hand](obe-attainment.md#8-a-whole-class-by-hand), and wrote a second calculation that compares every figure for random classes. Then we
broke 11 rules on purpose, and all 11 were noticed.

**55. Do you include surveys?** No, only direct attainment. The report says so.

## 8. Database and concurrency

**56. Why a relational database?** Marks, decisions and accounts belong together, and rules such as "one current sheet for each student" can be enforced by the database itself.

**57. Is it normalised?** Mostly to the third normal form. Some copies are on purpose: a decision keeps the maximum and the reviewer's name as they were, because history must not change with later edits.

**58. What if two people work on the same answer?** The later one is refused if what they saw has changed. We use a conditional update ("only if the status is still the one I read") and row
locks. Tests run it with parallel connections on PostgreSQL.

**59. Why test on two databases?** SQLite locks the whole file, PostgreSQL single rows. A test that passes on one says nothing about locks on the other. We also found the reverse: with a slow AI, SQLite blocked
everybody, and that was corrected.

**60. How do backups work?** The script saves the database and files as one state, restores it into an empty place and compares. A backup that was never restored is a hope
([deployment](deployment.md#backups)).

## 9. Security and privacy

**61. How do people sign in?** With an account from a single-use invitation. Passwords are stored with Argon2id, the session in a cookie that scripts cannot read, and only its hash in the database.

**62. How do you stop one teacher from opening another's assessment?** Each route finds the assessment behind the id and checks the membership. A stranger gets "not found", so they do not learn that it exists.
A list in the tests covers every route; a new route without a rule fails.

**63. What about a dangerous file?** Limits for size, pages and unpacked size; type checked by content; PDF and Word files parsed in a separate process with limits of time and memory, without the server's secrets. A virus scan is
optional.

**64. What does Google receive?** The question, criteria, passages and the answer, without the name, roll number, e-mail and phone number that our rules find. No picture, unless drawings are switched on. A nickname can
slip through.

**65. Is that legal?** That is for the college to decide: consent, a paid contract and its data rules. On a free key Google may use the text, so we used made-up answers only.

**66. What are the biggest remaining risks?** Answers go to an outside company, files are not encrypted, there is no second factor, and nobody outside the team has tested the security
([list](security.md#remaining-risks)).

## 10. Testing

**67. How did you test?** Unit and workflow tests with a scripted AI, the same on PostgreSQL, a browser that clicks through the pages, and separate runs with the real Qdrant, PaddleOCR and ClamAV. A linter, a search for secrets and an accessibility check run too. Numbers are in the
[test report](test-report.md).

**68. If the AI is scripted, what do the tests prove?** That our program treats every kind of reply correctly: good, wrong, broken, late or hostile. They prove nothing about how well Gemini judges.

**69. Give an example of a bug that tests missed.** With the real, slow model the database stayed locked while we waited. Scripted replies come at once, so no test had shown it. Now there is one with a slow reply.

**70. What does the result "7 of 7" mean?** In our rehearsal the AI proposed marks for seven answers and all equalled our guide. The answers were easy and made up by us. It shows that the parts work together, not that
the AI is accurate.

## 11. Hard questions

**71. Did you use an AI to write the program?** Yes. Claude Code wrote a large part of the code, tests and documents, and the commits name it. Say truthfully what each of you decided, checked and understands, and what you did yourselves.

**72. What would you do differently?** Collect handwritten answers with consent in the first month. We built carefully around a question that we never measured: how good the reading and the proposals are.

**73. What does an evaluation cost?** Two requests to the model for each answer, plus the vectors. We have not measured the cost in money; prices change, and our runs used a free key.

**74. Could a student find words that always win?** Perhaps. Naming all keywords without understanding is a known weakness of automatic marking. The quotes help a person to notice it. We have not tested it.

**75. If you had one more month?** A study: 100 consented handwritten answers, two examiners who do not see the proposals, and the times. Then we would know whether SNAPTIX helps.
