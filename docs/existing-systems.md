# Existing system analysis

> **Draft (28 December 2026). The team must check the sources before this is used in the report.** Every link was
> opened on that date, but products and web pages change. Statements marked **vendor claim** come from the company
> that sells the product and were not verified. "Not documented" means *we did not find it in the pages listed here*.
> It does **not** mean that the product lacks the feature.

This document looks at how descriptive answers are marked today, by hand, on screen and with software, and compares
that with SNAPTIX as it is now. SNAPTIX is described in [architecture.md](architecture.md) and
[assessment-workflow.md](assessment-workflow.md); the words used are in the [glossary](../GLOSSARY.md).

## Contents

- [Method](#method)
- [How answers are marked today](#how-answers-are-marked-today)
- [Existing products and tools](#existing-products-and-tools)
- [Tools for outcome attainment](#tools-for-outcome-attainment)
- [Comparison](#comparison)
- [Limitations the existing systems share](#limitations-the-existing-systems-share)
- [Findings](#findings)
- [Limits of this analysis](#limits-of-this-analysis)
- [Sources](#sources)

---

## Method

1. **Selection.** Two ways of working (on paper and on screen) and seven products or tools that assess written
   answers. They were chosen because they handle handwriting, use AI, are open source or are sold to Indian
   universities, and because there was a page we could open and read. This is not a complete market survey.
2. **Sources.** In order of preference: the product's own documentation or source code, independent research, a
   university that uses the product, a public body, then the press. A marketing page is used only where nothing better
   was found.
3. **Reading.** Each page was opened, not only its search result. Where a site refused to be opened (Crowdmark's and
   Gradescope's help centres, for example), nothing is claimed from it and a university's page is used instead.
4. **Questions asked of every system.** Can it take scanned handwriting? What does the AI do, if there is any? Who
   decides the marks? What must happen before students see them? Does it report outcome attainment?
5. **SNAPTIX** is described from its README, architecture and workflow documents and source code on 28 December 2026.
   This includes CO attainment and the second AI reading of each answer, which were added that day. What is only planned,
   and PO attainment, is not counted as built.

No product was installed or tested, and no accuracy was measured.

---

## How answers are marked today

### Manual marking on paper

An examiner reads each answer book and writes marks against a marking scheme. It needs no equipment, works for any
kind of answer (diagrams, mathematics, code), and the examiner can make sense of untidy work.

The main source here is a review of research on marking reliability, written for the English exams regulator Ofqual
[[1]][s1]. It reports that:

- High marker accuracy can be reached on questions with a clearly defined answer. Agreement is lower on essay
  questions, partly because examiners can legitimately differ.
- The mark for one answer can be affected by the same student's other answers (the "halo effect") and by the quality
  of the answers marked just before it.
- Evidence on handwriting is mixed. Some experiments found higher marks for neater writing; more recent studies of
  experienced examiners suggest a smaller effect.
- Marking twice can help for subjective questions, but costs time, money and examiners. If the second examiner can see
  the first one's marks, the two are not independent.
- More tightly defined mark schemes are associated with more accurate marking.

Adding up and copying marks by hand is a further source of error, which on-screen marking removes [[1]][s1] [[2]][s2].

### On-screen marking

Answer books are scanned and a person marks the images on a computer. The software adds up the marks; it does not
judge the answer.

**What it improves.** The same review found on-screen marking about as reliable as marking on paper, even for long
answers. It also removes addition and transcription errors, prevents answers being left unmarked, lets different
examiners mark different questions, and allows examiners to be monitored while they work [[1]][s1].

**A current Indian example.** The Central Board of Secondary Education (CBSE) used it for Class XII in 2026. Its FAQ
says that scans are checked for quality, examiners mark question by question against the marking scheme, the system
totals the marks, and head examiners can check answer books at random. To "Are computers checking the answers?" it
replies "No" [[2]][s2]. The government broadcaster reported nearly 40 crore scanned pages [[3]][s3].

**What can go wrong.** The scan and the logistics become the weak point:

- *CBSE, 2026.* Students and parents complained of missing pages, incomplete answer sheets and unreadable scans, and
  the Ministry of Education ordered a review of the platform [[4]][s4]. The minister was reported as acknowledging
  issues and saying that grievances would be handled in re-evaluation [[3]][s3]. CBSE's FAQ denies that blurred images
  were used, pointing to its three levels of checking [[2]][s2]. These are complaints and replies, not measured error
  rates.
- *University of Mumbai, 2017.* A news site published a law student's account of results held back, students marked
  absent for papers they had written, and answer scripts lost or badly scanned after a rushed introduction with little
  training [[5]][s5]. It is one person's account and should be backed by an official source before the report relies
  on it.

---

## Existing products and tools

### Gradescope

Online marking of paper, digital and programming work, used by universities.

- **Input:** scanned or photographed paper, bubble sheets, online answers and code [[6]][s6] [[7]][s7].
- **AI:** for some question types it groups similar answers for the instructor to review and mark together. This needs
  an institutional licence [[6]][s6]. Stanford's guide says it recognises handwriting to match scans to student names
  and to group similar answers, and that these features do not use generative AI [[7]][s7].
- **Marks:** a person applies a rubric. A change to the rubric is applied to work that was already marked [[6]][s6]
  [[8]][s8].
- **Also:** anonymous marking and transfer of scores to Canvas [[7]][s7]; several markers at once and regrade requests
  from students [[8]][s8]; statistics per question and per rubric item [[6]][s6].
- **Limitation found:** a 2024 paper from an Indian research group says Gradescope gives no assistance for marking
  paragraph-type answers [[9]][s9]. That is the authors' view at the time and may have changed.

### Crowdmark

Online marking of paper and online assessments by a team.

- **Input:** scanned booklets (with QR codes or without), PDF and image uploads, typed text, multiple choice
  [[10]][s10] [[11]][s11].
- **Marks:** a person marks question by question, and several can work at once. Comments, with scores, can be reused,
  and student names can be hidden [[11]][s11] [[12]][s12].
- **Automation:** booklets can be matched to students automatically [[10]][s10].
- **Also:** charts of performance per question and grade transfer to Canvas or Brightspace [[11]][s11] [[12]][s12].
- **AI:** Crowdmark's own site refused to be opened, and the university pages do not describe AI marking. We therefore
  make no statement about it. **The team should read Crowdmark's help pages in a browser.**

### Moodle: quiz and assignment

An open-source learning management system with two ways to mark written answers.

- **Quiz essay question:** gets no grade "until it has been reviewed by a teacher and manually graded". Teachers can
  store notes for graders and accept file uploads [[13]][s13].
- **Assignment:** PDF submissions can be annotated on screen, and names can be replaced by participant numbers (Moodle
  warns this is not fully anonymous) [[14]][s14]. Rubrics give a grade from the level chosen for each criterion
  [[15]][s15].
- **Release:** the optional marking workflow takes marks through marking, review and "ready for release" before
  students can see them [[16]][s16].
- **Several markers per submission** are possible, with simple direct grading only. They can see each other's marks,
  so the marks are not independent [[17]][s17].
- **AI:** the pages read describe no AI marking of essays in Moodle itself. A separate plugin, *AI Text*, sends the
  answer to an external language model with a prompt and an optional marking scheme written by the teacher. Its
  feedback can also be shown to a person who marks by hand [[18]][s18].
- **Handwriting:** students can upload files, but reading handwriting is not documented in the pages read.

### PrairieLearn

A platform for homework and exams with public source code. Its community edition is under the AGPL; the AI marking
code is in the enterprise directory, whose licence requires a subscription for production use [[19]][s19]
[[19]][s19c].

- **Input:** typed answers, code, PDFs and photos, including handwritten work and diagrams [[20]][s20].
- **AI:** a language model applies the instructor's rubric item by item and writes an explanation. For each separate
  image it must also give a transcription. Instructors can override it, and the AI's and the person's choices are
  shown side by side, with their disagreements [[20]][s20].
- **Marks:** the documentation says instructors should review AI output before relying on it, but a submission marked
  by the AI is given the status "Graded" [[20]][s20]. Rubrics can change during marking, and affected scores are
  recalculated [[21]][s21].
- **Measured results:** a 2026 study of handwritten mathematics, by the people who built the tool (then a prototype),
  reports 95% accuracy per rubric item for its best low-cost model (89% to 99% depending on the question). 87% of that
  model's errors came from misread handwriting, and it sometimes "read" a correct answer that was not there. The
  authors consider it good enough for practice work, and say high-stakes use needs greater reliability [[22]][s22].

### Graide

A commercial marking and feedback platform that started at the University of Birmingham [[23]][s23] and is now part of
Inspera [[24]][s24].

- **Input:** scans of handwritten solutions; designed first for mathematical subjects [[25]][s25]. The university says
  a newer platform marks essays and reports in all subjects [[23]][s23].
- **AI:** it learns from the marking a person has already done and suggests feedback, with a confidence, for similar
  answers. The marker confirms or rejects each suggestion, and the module lead keeps the final moderation [[25]][s25].
  The company says it does not use a large language model (vendor claim) [[24]][s24].
- **Results:** "89% time reduction", from 11.2 to 1.2 minutes per script (vendor claim) [[24]][s24]. Two of the four
  authors of the paper cited here work for Graide.

### Pensieve Grader

A commercial AI platform for handwritten science and engineering work. The only source read is a preprint by the
company's own staff, so everything here is a **vendor claim** [[26]][s26].

- **Input:** scans in bulk or uploaded by students, matched by handwritten name. Code, text, drawings and multiple
  choice.
- **AI:** transcribes the answer, can generate the rubric, chooses rubric items, and gives a confidence for the
  transcription and for the grade.
- **Marks:** the instructor decides how much to check. The paper says that for homework instructors "may choose to
  rely entirely on the AI grader", and for exams they can review only the less certain grades.
- **Results:** 95.4% accuracy for high-confidence grades only, and 65% less grading time on average. The time saved is
  *estimated with a formula*, not measured by comparing two groups of markers.

### Eklavvya

An Indian on-screen marking product with an AI option. Only marketing pages were read, so everything here is a
**vendor claim** [[27]][s27] [[28]][s28].

- **On-screen marking:** scripts are masked, scanned, allocated to examiners, marked, moderated and totalled.
- **AI answer checking:** reads handwriting, scores against model solutions and rubrics, and explains the score. The
  page lists nine languages, "diagram evaluation", re-evaluation and human oversight.
- **Read the figures with care:** the AI page quotes "independent research" for 31% less time per response and 33% per
  answer sheet, without naming it. The same two figures are in a paper about a *different* prototype, which only
  highlighted keywords for human markers [[9]][s9]. That this is the research meant is our inference. The on-screen
  marking page gives the time saved in evaluation once as "more than 80%" and once as "around 60%".

---

## Tools for outcome attainment

Marks are also used to calculate how far course outcomes (COs) and programme outcomes (POs) were reached.

- **Spreadsheets and handbooks.** SRM Institute's handbook gives the procedure step by step with spreadsheet formulas:
  enter marks per question, tag each question with its CO, find the share of students who reach a target percentage,
  and turn it into a level from 1 to 3. The percentages it shows are examples, and course coordinators set the targets
  [[29]][s29]. Veer Surendra Sai University of Technology also enters marks in sheets and wants its levels ratified by
  the Board of Studies [[30]][s30]. **The method is each institution's own policy**, so software should not assume
  one.
- **Moodle** has two related features. *Outcomes* are graded on scales, with a report of averages [[31]][s31].
  *Competencies* can be linked to courses and activities, and completed by activity completion or rated by a teacher
  [[32]][s32]. Attainment levels from the share of students above a target are not documented on those two pages.
- **Canvas Outcomes** links outcomes to rubrics and quiz banks and calculates each student's mastery by a chosen
  method. Departments can get combined reports for all their courses [[33]][s33].
- **IonCUDOS**, an Indian product, maps COs to POs and reports CO and PO attainment, including the self-assessment
  report for the National Board of Accreditation (vendor claim) [[34]][s34]. How its figures are calculated is not
  documented on the page read.

The National Board of Accreditation's own manual could not be opened from its site, so nothing is quoted from it.

---

## Comparison

ND = not documented in the pages we read. It does not mean "no".

| System | Scanned handwriting | What the AI does | Who decides the marks | Before students see marks | Outcome attainment | Sources |
| --- | --- | --- | --- | --- | --- | --- |
| Manual marking | Read by the examiner | None | Examiner | Depends on the institution | Separate, for example in spreadsheets | [[1]][s1] [[29]][s29] |
| On-screen marking (CBSE) | Yes, as images | None ("No") | Examiner; random checks by head examiners | Scan checks, marking, then results | ND | [[2]][s2] |
| Gradescope | Yes | Matches names, groups similar answers for some question types | A person, with a rubric | Instructor returns the graded work | ND | [[6]][s6] [[7]][s7] [[8]][s8] |
| Crowdmark | Yes | ND (site could not be opened) | A person, question by question | Instructor returns the results | ND | [[10]][s10] [[11]][s11] [[12]][s12] |
| Moodle | File upload; reading handwriting ND | ND in Moodle itself; plugin sends answers to a language model | Teacher; with the plugin, the AI can grade | Optional marking workflow with release | Outcomes and competencies; attainment levels ND | [[13]][s13] [[14]][s14] [[16]][s16] [[18]][s18] [[31]][s31] [[32]][s32] |
| PrairieLearn | Yes | Applies the rubric, transcribes images, explains | AI, unless a person overrides; review is advised | Marked "Graded" by the AI; a review queue is optional | ND | [[20]][s20] [[21]][s21] |
| Graide | Yes | Learns from the marker, suggests feedback | A person confirms; module lead moderates | Moderation by the module lead | ND | [[24]][s24] [[25]][s25] |
| Pensieve Grader* | Yes | Transcribes, makes rubrics, grades, rates its confidence | AI or person; the instructor chooses | Manual confirmation can be switched on | ND | [[26]][s26] |
| Eklavvya* | Yes | Reads, scores and explains | AI with "human oversight" (extent ND) | Moderation | ND | [[27]][s27] [[28]][s28] |
| **SNAPTIX** (prototype) | Yes, but accuracy on real handwriting **not measured** | Judges each rubric criterion of a *text* answer in two separate readings and quotes evidence; gives no marks | Fixed rules propose, unless the readings differ; **a person must decide every answer** | Every answer reviewed, then published | CO attainment from published results, with a rule faculty enter; PO attainment not calculated | [architecture](architecture.md) |

\* Vendor claims only.

---

## Limitations the existing systems share

1. **Everything depends on the page being read correctly.** For on-screen marking the complaints were about scans; for
   AI marking the problem is misread handwriting: in the PrairieLearn study most errors of the best model were reading
   errors, not marking errors [[4]][s4] [[22]][s22].
2. **Human review of AI marks is often a choice.** PrairieLearn advises it and Pensieve lets the instructor decide how
   much [[20]][s20] [[26]][s26]. Graide's described way of working, where a person confirms each suggestion, is
   stricter [[25]][s25].
3. **Evidence is thin and often from the vendor.** For Graide, Pensieve and Eklavvya, the time savings found here were
   published by the companies themselves. Percentages from different systems measure different things and must not be
   ranked.
4. **Software that only organises the work still leaves the reading to people.** A person must read every answer in
   full, so the time needed still grows with the number of students (our reasoning, not a measured result).
5. **Marking and outcome attainment are mostly described as separate jobs.** None of the marking products' pages we
   read describes CO attainment; colleges document it with spreadsheets, or buy another product.
6. **Answers leave the institution** when an outside AI service or a hosted platform is used. SNAPTIX has the same
   limitation.

---

## Findings

### Gaps that SNAPTIX addresses

| Gap | What SNAPTIX does today | How far this is new |
| --- | --- | --- |
| Reading errors turn into marking errors | AI evaluation cannot start until faculty have confirmed the text read from the sheet. The scan is shown beside it | Stricter than Pensieve, which *encourages* checking uncertain transcriptions. Others: ND |
| Review of AI marks is optional | A result cannot be published until a person has decided every answer. A failed evaluation gives no marks | Graide also describes a person confirming suggestions. SNAPTIX enforces it in the software |
| Unclear how the AI reached a mark | In the assessment workflow the AI returns a status and quoted evidence per criterion; fixed rules turn them into marks. The AI proposal is kept beside the person's decision | PrairieLearn also works per rubric item and explains itself. **This is not unique to SNAPTIX** |
| AI marks from general knowledge | The AI is given the approved model answer, rubric and reference material, and cites which passages it used. If retrieval is unavailable this is shown, and only the model answer and rubric are used | PrairieLearn and Eklavvya also use a reference or model answer. Citing retrieved course notes: ND elsewhere |
| Marks changed without a trace | Reviews are only added, never overwritten; a published result must be openly withdrawn, with a reason, before it changes | Moodle has a release step. An equivalent for withdrawing results: ND |
| CO attainment is a separate job | CO attainment is calculated from the published marks. Faculty map questions to COs and enter the target and levels themselves; without them there are no figures. PO attainment is not calculated | IonCUDOS already offers CO and PO attainment (vendor claim) |

The honest summary: no single feature of SNAPTIX is clearly unique. What it contributes is the **combination**, for
handwritten descriptive answers, of confirmed text, evidence per criterion, marks from fixed rules, and a compulsory
human decision, in open code that can be read and tested.

### Where existing systems are ahead of SNAPTIX

- **Proven use.** Gradescope says it is used at more than 2,600 universities (vendor claim) [[6]][s6], and CBSE marked
  a national exam on screen [[2]][s2]. SNAPTIX is a prototype, and no use in
  a real exam is recorded.
- **Measured accuracy.** PrairieLearn's authors published results on real student handwriting [[22]][s22]. SNAPTIX has
  none: see [handwriting-validation.md](handwriting-validation.md). Results of other systems say nothing about
  SNAPTIX.
- **Kinds of answers.** PrairieLearn documents AI marking of mathematics, diagrams and code [[20]][s20]. SNAPTIX
  evaluates text only and leaves the rest to faculty.
- **Using the image.** PrairieLearn gives the model the page image [[20]][s20]. SNAPTIX gives it only the extracted
  text, so layout and sketches are lost.
- **Changing a rubric.** Gradescope and PrairieLearn update work already marked [[6]][s6] [[21]][s21]. SNAPTIX refuses
  to replace a rubric that was used for marking.
- **Speed on large classes.** Grouping similar answers (Gradescope), reusable comments (Crowdmark) and suggestions
  learned from the marker (Graide). SNAPTIX has none of these.
- **Bulk scanning.** Crowdmark and Gradescope match scans to students. In SNAPTIX, faculty enter the roll number for
  each sheet they upload.
- **Fairness tools.** Gradescope, Crowdmark and Moodle can hide names from the marker. SNAPTIX shows name and roll
  number on the review page.
- **Student requests.** Gradescope has regrade requests [[8]][s8]. SNAPTIX has no such function.
- **Connections and scale.** Gradescope and Crowdmark pass grades to learning management systems. SNAPTIX does not,
  has no single sign-on, and runs on one server process.

### What this suggests for the project

1. **Measure handwriting first.** Both the 2026 study and the experience with on-screen marking point to reading as
   the weakest step.
2. **Keep the human decision compulsory**; the evidence read here does not support unattended marking of exams.
3. **Possible next steps from this comparison:** hiding names during review, marking question by question across
   students, and rubric versions. These are suggestions for the team, not decisions.
4. **Leave attainment targets to the college**, because institutions define them differently.

---

## Limits of this analysis

- Based on public pages, not on using the products. Vendor pages show strengths and rarely mention weaknesses.
- Gradescope's and Crowdmark's help centres refused automated access. Moodle's documentation was read through a
  page-reading tool; its workflow stages were also checked in Moodle's source code.
- Several sources are American, Canadian or British. No independent source was found for Eklavvya or IonCUDOS.
- Sources [[5]][s5], [[24]][s24], [[26]][s26], [[27]][s27], [[28]][s28] and [[34]][s34] are the weakest and should be
  checked first.

---

## Sources

All opened on 28 December 2026.

| No. | Source | Type |
| --- | --- | --- |
| 1 | J. Tisi, G. Whitehouse, S. Maughan, N. Burdett, [*A Review of Literature on Marking Reliability Research*][s1], NFER for Ofqual, 2013. Executive summary and parts of sections 4 read | Independent review |
| 2 | CBSE, [*Know about On Screen Marking (OSM)*][s2], FAQ, May 2026 (date from the file name) | Public body, about its own system |
| 3 | Akashvani News, [*Education Minister Dharmendra Pradhan says CBSE's On-Screen Marking system is a progressive instrument*][s3], 28 May 2026 | Government broadcaster |
| 4 | Business Standard, [*CBSE uses same OSM tool for Class 12 rechecks; results expected by end-June*][s4], 10 June 2026 | Press |
| 5 | Newslaundry, [*Mumbai University: A consistent tale of inefficiency and woe*][s5], 29 September 2017 | Press, personal account |
| 6 | Gradescope, [home page][s6] | Vendor |
| 7 | Stanford Teaching Commons, [*Gradescope*][s7] | University |
| 8 | Southern Methodist University, [*Gradescope FAQs*][s8] | University |
| 9 | P. Sil, P. Chaudhuri, B. Raman, [*Can AI Assistance Aid in the Grading of Handwritten Answer Sheets?*][s9], arXiv:2408.12870, 2024. Abstract and parts of the text read | Research preprint |
| 10 | University of Victoria, [*Crowdmark help guide*][s10] | University |
| 11 | University of Saskatchewan, [*Crowdmark*][s11] | University |
| 12 | Toronto Metropolitan University, [*Handwritten assessment tool comparison guide*][s12] | University |
| 13 | MoodleDocs 5.2, [*Essay question type*][s13] | Product documentation |
| 14 | MoodleDocs 5.2, [*Using Assignment*][s14] | Product documentation |
| 15 | MoodleDocs 5.2, [*Rubrics*][s15] | Product documentation |
| 16 | Moodle source code, [assignment help texts (`assign.php`)][s16] | Source code |
| 17 | MoodleDocs 5.2, [*Using multiple markers*][s17] | Product documentation |
| 18 | M. Green, [*Moodle AI Text Question Type*][s18], README | Plugin documentation |
| 19 | PrairieLearn, [licence][s19], [enterprise licence][s19c] and [AI grading source directory][s19b] | Source code |
| 20 | PrairieLearn Docs, [*AI grading*][s20] | Product documentation |
| 21 | PrairieLearn Docs, [*Manual grading*][s21] | Product documentation |
| 22 | J. Levine, M. Aenlle, C. Zilles, M. West, M. Silva, [*Automated Grading of Handwritten Mathematics Using Vision-Capable LLMs*][s22], arXiv:2605.19043, 2026 | Research, by the tool's developers |
| 23 | University of Birmingham, [*Graide wins major contract with University of Birmingham following competitive public tender*][s23], 2025 | University it was spun out from, now a customer |
| 24 | Graide, [home page][s24] | Vendor |
| 25 | A. A. Tomlinson, N. K. Wilkin, M. Kainth, R. Stanyon, [*Coaching AI to be a Team Player*][s25], CEUR Workshop Proceedings vol. 3484, 2023 | Research, two authors from the vendor |
| 26 | Y. Yang, M. Kim, M. Rondinelli, K. Shao, [*Pensieve Grader*][s26], arXiv:2507.01431v2, 2025 | Preprint by the vendor |
| 27 | Eklavvya, [*AI Answer Sheet Checking*][s27] | Vendor |
| 28 | Eklavvya, [*Onscreen Marking System*][s28] | Vendor |
| 29 | SRM Institute of Science and Technology, School of Computing, [*CO-PO Attainment Handbook*][s29], May 2023 | University |
| 30 | R. K. Samal, Veer Surendra Sai University of Technology, [*Implementation of Outcome Based Education*][s30], slides, July 2024 | University |
| 31 | MoodleDocs 5.2, [*Outcomes*][s31] | Product documentation |
| 32 | MoodleDocs 5.2, [*Competencies*][s32] | Product documentation |
| 33 | Indiana University, [*Canvas Outcomes*][s33] | University |
| 34 | IonIdea, [*IonCUDOS*][s34] | Vendor |

[s1]: https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/605688/0613_JoTisi_et_al-nfer-a-review-of-literature-on-marking-reliability.pdf
[s2]: https://www.cbse.gov.in/cbsenew/documents/FAQ-OSM_18052026.pdf
[s3]: https://newsonair.gov.in/re-evaluation-process-to-begin-for-cbse-class-12-examination/
[s4]: https://www.business-standard.com/india-news/cbse-to-conclude-class-12-re-evaluation-by-thursday-results-by-end-june-126061001081_1.html
[s5]: https://www.newslaundry.com/2017/09/29/mumbai-university-examination-results-failure
[s6]: https://www.gradescope.com/
[s7]: https://teachingcommons.stanford.edu/opportunities/gradescope
[s8]: https://www.smu.edu/oit/services/gradescope/faq
[s9]: https://arxiv.org/html/2408.12870v1
[s10]: https://www.uvic.ca/learningandteaching/learning-technologies/tools/crowdmark/index.php
[s11]: https://teaching.usask.ca/learning-technology/tools/crowdmark.php
[s12]: https://www.torontomu.ca/courses/guide-to-tech/handwritten-compare-guide/
[s13]: https://docs.moodle.org/502/en/Essay_question_type
[s14]: https://docs.moodle.org/502/en/Using_Assignment
[s15]: https://docs.moodle.org/502/en/Rubrics
[s16]: https://raw.githubusercontent.com/moodle/moodle/main/public/mod/assign/lang/en/assign.php
[s17]: https://docs.moodle.org/502/en/Using_multiple_markers
[s18]: https://raw.githubusercontent.com/marcusgreen/moodle-qtype_aitext/main/README.md
[s19]: https://github.com/PrairieLearn/PrairieLearn/blob/master/LICENSE
[s19b]: https://github.com/PrairieLearn/PrairieLearn/tree/master/apps/prairielearn/src/ee/lib/ai-grading
[s19c]: https://raw.githubusercontent.com/PrairieLearn/PrairieLearn/master/apps/prairielearn/src/ee/LICENSE
[s20]: https://docs.prairielearn.com/aiGrading/
[s21]: https://docs.prairielearn.com/manualGrading/
[s22]: https://arxiv.org/html/2605.19043
[s23]: https://www.birmingham.ac.uk/news/2025/graide-wins-major-contract-with-university-of-birmingham-following-competitive-public-tender
[s24]: https://www.graide.co.uk/
[s25]: https://ceur-ws.org/Vol-3484/AIED-GEL23_paper_3_CEUR.pdf
[s26]: https://arxiv.org/html/2507.01431v2
[s27]: https://www.eklavvya.com/ai-answer-sheet-checking/
[s28]: https://www.eklavvya.com/onscreen-marking-system/
[s29]: https://webstor.srmist.edu.in/web_assets/downloads/2024/co-po-attainment-handbook-dsbs.pdf
[s30]: https://www.vssut.ac.in/IQAC/documentspdf/OBE-VSSUT.pdf
[s31]: https://docs.moodle.org/502/en/Outcomes
[s32]: https://docs.moodle.org/502/en/Competencies
[s33]: https://toolfinder.iu.edu/tools/canvas-outcomes
[s34]: https://www.ioncudos.com/
