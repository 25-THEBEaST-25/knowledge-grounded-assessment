# Literature survey

> **Draft (28 December 2026): the team must check the sources before this is submitted.**
> Open each link, confirm the title, authors and year, and confirm that the source says what is written here.
> The source marked **abstract only** was not read beyond its abstract, and section 6 lists those read in part.
> SNAPTIX has measured no accuracy, on real handwriting or on marks, so no figure below describes SNAPTIX: every number
> belongs to the study it is quoted from.

This survey covers the research behind SNAPTIX: marking short written answers automatically, using language models as
graders, rubrics, retrieval, reading handwriting, how far human markers agree, human oversight, prompt injection, and
outcome attainment. What SNAPTIX does is described in [architecture.md](architecture.md) and
[assessment-workflow.md](assessment-workflow.md); the words are those of the [glossary](../GLOSSARY.md).

## Contents

1. [How the sources were chosen](#1-how-the-sources-were-chosen)
2. [The sources](#2-the-sources)
3. [Comparison table](#3-comparison-table)
4. [Synthesis by theme](#4-synthesis-by-theme)
5. [The gap SNAPTIX addresses](#5-the-gap-snaptix-addresses)
6. [Limits of this survey](#6-limits-of-this-survey)

---

## 1. How the sources were chosen

The sources were found by web search, one topic at a time, and each was opened before it was included. Primary sources
were preferred: the paper itself on arXiv, in conference proceedings or in a journal, or the commissioned report. News
coverage, slides and blog posts were not used. This is a selected survey, not a systematic review.

For every source, **Limits** separates what the authors say from what we add ("Our reading").

## 2. The sources

### Automated short-answer grading

#### S1. The Eras and Trends of Automatic Short Answer Grading

- **Authors, year, venue:** Steven Burrows, Iryna Gurevych, Benno Stein. 2015. *International Journal of Artificial
  Intelligence in Education*, 25(1), 60–117.
- **Link:** [DOI 10.1007/s40593-014-0026-8](https://doi.org/10.1007/s40593-014-0026-8),
  [pedocs record with abstract](https://www.pedocs.de/frontdoor.php?source_opus=17820). **Abstract only.**
- **What it did:** reviewed research on automatic short answer grading (ASAG) by history and by component.
- **What it found:** 35 ASAG systems "within 5 temporal themes that mark advancement in methodology or evaluation", and
  6 common dimensions "from preprocessing to effectiveness". It calls past efforts "generally ... ad-hoc and
  non-comparable until recently", and names an "era of evaluation" as the newest trend.
- **Limits:** our reading: it was published in 2015, before today's large language models.
- **For SNAPTIX:** marking short answers by computer is an established field, so SNAPTIX should not present that idea as
  new. The emphasis on evaluation is a reminder that SNAPTIX still has to be evaluated.

#### S2. Performance of the Pre-Trained Large Language Model GPT-4 on Automated Short Answer Grading

- **Authors, year, venue:** Gerd Kortemeyer. 2023. arXiv:2309.09338. A journal version is registered in *Discover
  Artificial Intelligence*, 4, article 47 (2024), DOI 10.1007/s44163-024-00147-y; only the arXiv version was read.
- **Link:** [arxiv.org/abs/2309.09338](https://arxiv.org/abs/2309.09338)
- **What it did:** graded the test items of two standard datasets, SciEntsBank and Beetle, with GPT-4 and no extra
  training, with and without a reference answer.
- **What it found:** GPT-4 was "comparable to hand-engineered models, but worse than pre-trained LLMs that had
  specialized training". On the two-way task F1 was 0.744 for SciEntsBank and 0.611 for Beetle. Withholding the
  reference answer gave 0.731 and 0.651, so on Beetle the reference answer lowered the score.
- **Limits:** the author made one run only and says another run or prompt could give different results. SciEntsBank covers
  school science for grades 3 to 6.
- **For SNAPTIX:** a general model can grade without training, but not at the level of the best specialised models.
  Giving the model a reference answer, as SNAPTIX does, does not guarantee better grading and has to be tested.

### Language models as graders, and their reliability

#### S3. Can Large Language Models Make the Grade? An Empirical Study Evaluating LLMs Ability to Mark Short Answer Questions in K-12 Education

- **Authors, year, venue:** Owen Henkel, Adam Boxer, Libby Hills, Bill Roberts. 2024. arXiv:2405.02985.
- **Link:** [arxiv.org/abs/2405.02985](https://arxiv.org/abs/2405.02985)
- **What it did:** compared GPT-3.5 and GPT-4 with teachers on 1,710 pupil answers to 12 Science and History questions
  from a UK quiz platform, each judged correct or incorrect.
- **What it found:** GPT-4 with few-shot prompting reached a Cohen's kappa of 0.70, "very close to human-level
  performance (0.75)". GPT-3.5 reached 0.45 at best. The teachers themselves disagreed on about 13% of answers.
- **Limits:** the authors suggest use in "low-stakes formative assessment" and ask for caution about the comparisons
  between subjects and levels. Our reading: the answers were typed, short, and judged right or wrong, with no partial
  marks.
- **For SNAPTIX:** this is one of the more favourable results for language models as graders, and it is for low-stakes
  quizzes. It does not carry over to handwritten university answers marked out of several marks.

#### S4. ChatGPT for automated grading of short answer questions in mechanical ventilation

- **Authors, year, venue:** Tejas Jade, Alex Yartsev. 2025. arXiv:2505.04645. The arXiv record gives a journal version:
  *Focus on Health Professional Education*, 27(1), 90–104 (2026); only the arXiv version was read.
- **Link:** [arxiv.org/abs/2505.04645](https://arxiv.org/abs/2505.04645)
- **What it did:** graded 557 short answers from 215 postgraduate students with ChatGPT and a rubric, and compared the
  marks with those of a human expert.
- **What it found:** ChatGPT marked lower, by 1.34 on a 10-point scale on average. Individual agreement was poor
  (ICC1 = 0.086) although its own repeated sessions agreed closely. Agreement was poorest for "evaluative and analytic
  items"; "checklist and prescriptive rubric items had less disagreement". The authors "caution against the use of LLMs
  in grading postgraduate coursework".
- **Limits:** the authors name the default configuration, the single subject and the convenience sample. Our reading: the
  comparison is with one human grader, and some figures differ slightly between the abstract and the body.
- **For SNAPTIX:** a model can agree with itself and still disagree with the examiner. Rubric criteria should be written
  as specific, checkable points, and vague criteria should be expected to do worse.

#### S5. Large Language Models are Inconsistent and Biased Evaluators

- **Authors, year, venue:** Rickard Stureborg, Dimitris Alikaniotis, Yoshi Suhara. 2024. arXiv:2405.01724.
- **Link:** [arxiv.org/abs/2405.01724](https://arxiv.org/abs/2405.01724)
- **What it did:** tested GPT-3.5 and GPT-4 as judges of text summaries, looking for bias and inconsistency.
- **What it found:** the models preferred text that was more predictable to them, favoured some scores such as 90 and 95,
  and let one score influence the next when several were given in one answer. GPT-4's agreement with itself across
  samples (Krippendorff's alpha 0.587) was lower than agreement between human annotators (0.659).
- **Limits:** our reading: the task was rating summaries, not marking students' answers, and the models are from 2023
  and 2024.
- **For SNAPTIX:** supports asking the model for a status per criterion and never for a number. It also points to a risk
  that remains: SNAPTIX asks for all criteria of an answer in one response, so one judgement could influence the next.

#### S6. Correlated Errors in Large Language Models

- **Authors, year, venue:** Elliot Kim, Avi Garg, Kenny Peng, Nikhil Garg. 2025. *Proceedings of the 42nd International
  Conference on Machine Learning*, PMLR 267, 30038–30066. arXiv:2506.07962 (the version read).
- **Link:** [arxiv.org/abs/2506.07962](https://arxiv.org/abs/2506.07962),
  [PMLR](https://proceedings.mlr.press/v267/kim25e.html)
- **What it did:** measured how often different language models make the same mistake, on two public leaderboards and a
  task of rating resumes.
- **What it found:** "substantial correlation in model errors": on one leaderboard, "models agree 60% of the time when
  both models err", where random choice would give one third. Models from the same company or with the same architecture
  were more alike, and more accurate models had more correlated errors.
- **Limits:** our reading: the tasks were multiple-choice questions and resume ratings, not marking. The study compares
  different models; it does not measure two readings by one model.
- **For SNAPTIX:** when two AI readings agree, that is weaker evidence than two examiners agreeing. The second reading
  designed for SNAPTIX (issue #20) uses the same model twice. It can show that the model is unsure; it cannot show that
  the model is right.

### Rubric-based evaluation

#### S7. Language Models are Few-Shot Graders

- **Authors, year, venue:** Chenyan Zhao, Mariana Silva, Seth Poulsen. 2025. arXiv:2502.13337.
- **Link:** [arxiv.org/abs/2502.13337](https://arxiv.org/abs/2502.13337)
- **What it did:** built a grading pipeline with GPT-4, GPT-4o and o1-preview, and tested graded examples and rubrics.
  With a rubric, the model makes "a series of binary decisions on each rubric item" and the score is computed from the
  item weights.
- **What it found:** graded examples improved accuracy, and choosing similar examples by retrieval beat choosing them at
  random. A rubric gave significantly higher accuracy on two of four proof questions and a "negligible influence" on the
  other two. Accuracy per rubric item was 86.4% to 89.9% with GPT-4o.
- **Limits:** the authors did not assess the quality of the feedback. Our reading: the rubric result comes from four
  mathematical induction questions.
- **For SNAPTIX:** this is close to SNAPTIX's scoring: the model judges each criterion and fixed arithmetic gives the
  marks. The measured benefit of a rubric is real but uneven. SNAPTIX does not use graded examples.

### Retrieval-augmented generation

#### S8. Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks

- **Authors, year, venue:** Patrick Lewis, Ethan Perez, Aleksandra Piktus, Fabio Petroni, Vladimir Karpukhin, Naman Goyal,
  Heinrich Küttler, Mike Lewis, Wen-tau Yih, Tim Rocktäschel, Sebastian Riedel, Douwe Kiela. 2020. *Advances in Neural
  Information Processing Systems* 33, 9459–9474. arXiv:2005.11401 (the version read).
- **Link:** [arxiv.org/abs/2005.11401](https://arxiv.org/abs/2005.11401),
  [NeurIPS](https://proceedings.neurips.cc/paper/2020/hash/6b493230205f780e1bc26945df7481e5-Abstract.html)
- **What it did:** introduced RAG: a text generator that first retrieves passages from a searchable index, here Wikipedia.
- **What it found:** RAG models "generate more specific, diverse and factual language" than a comparable model without
  retrieval. In a human comparison over 452 pairs, RAG was more factual in 42.7% of cases and the other model in 7.1%.
  The index can be replaced without retraining.
- **Limits:** the authors note that an external source "will probably never be entirely factual and completely devoid of
  bias". Our reading: the paper trains its own models for question answering; grading was not tested.
- **For SNAPTIX:** the origin of the retrieval step. SNAPTIX retrieves only from material the faculty approved for that
  assessment, which addresses the quality of the source but not whether the right passage is found.

#### S9. Enhancing LLM-Based Short Answer Grading with Retrieval-Augmented Generation

- **Authors, year, venue:** Yucheng Chu, Peng He, Hang Li, Haoyu Han, Kaiqi Yang, Yu Xue, Tingting Li, Joseph Krajcik,
  Jiliang Tang. 2025. arXiv:2504.05276; listed there as an EDM 2025 short paper.
- **Link:** [arxiv.org/abs/2504.05276](https://arxiv.org/abs/2504.05276)
- **What it did:** graded middle-school science answers with and without passages retrieved from curated educational
  material (the system is called GradeRAG).
- **What it found:** without graded examples in the prompt, accuracy rose on all nine combinations of question and
  dimension, for example from 0.739 to 0.957 and from 0.387 to 0.419. Kappa values "remain relatively low overall
  (ranging from 0.000 to 0.331)". Adding "more retrieved content does not guarantee improved performance".
- **Limits:** our reading: the test set is small (47, 31 and 46 answers to three questions, from two schools), and kappa
  fell in two of the nine combinations.
- **For SNAPTIX:** the closest published support for retrieval in grading, and it is modest. SNAPTIX retrieves up to four
  passages per answer; whether they help on its own material is untested.

### Reading handwriting

#### S10. PaddleOCR 3.0 Technical Report

- **Authors, year, venue:** Cheng Cui, Ting Sun, Manhui Lin, Tingquan Gao, Yubo Zhang, Jiaxuan Liu, Xueqing Wang, Zelun
  Zhang, Changda Zhou, Hongen Liu, Yue Zhang, Wenyu Lv, Kui Huang, Yichao Zhang, Jing Zhang, Jun Zhang, Yi Liu, Dianhai
  Yu, Yanjun Ma. 2025. arXiv:2507.05595.
- **Link:** [arxiv.org/abs/2507.05595](https://arxiv.org/abs/2507.05595)
- **What it did:** described the open-source PaddleOCR 3.0 toolkit, including the text recognition system PP-OCRv5.
- **What it found:** compared with earlier versions, PP-OCRv5 "reduces the recognition error rate by 26% on tasks
  involving non-standard handwriting forms". It ranked first on average over 17 scenarios, but was "slightly inferior to
  multimodal solutions in handwritten English recognition".
- **Limits:** our reading: the report is by the tool's own developers, and the per-scenario results are given in a chart.
  A 26% relative reduction does not say how many errors remain.
- **For SNAPTIX:** this is the OCR toolkit SNAPTIX uses (PaddleOCR 3.7). English handwriting is where the report itself
  places it behind larger models, which is a reason to keep faculty confirmation of the text and to run the
  [handwriting benchmark](handwriting-validation.md).

#### S11. Evaluating Vision-Language and Large Language Models for Automated Student Assessment in Indonesian Classrooms

- **Authors, year, venue:** Nurul Aisyah, Muhammad Dehan Al Kautsar, Arif Hidayat, Raqib Chowdhury, Fajri Koto. 2025
  (version read: April 2026). arXiv:2506.04822; listed there as accepted at AIED 2026.
- **Link:** [arxiv.org/abs/2506.04822](https://arxiv.org/abs/2506.04822)
- **What it did:** ran a full pipeline (read the handwriting, then grade with a rubric, then write feedback) on 646
  answer sheets, over 14,000 answers, from grade 4 classes in six schools.
- **What it found:** the vision model "struggles with handwriting recognition, causing error propagation in LLM grading".
  For English short answers the text read by GPT-4o matched the teachers' transcription exactly in 65.3% of cases; for
  Mathematics, 24.9%. With GPT-4o as grader, the mean absolute error of the English total (0 to 100) was 11.7 on its own
  reading of the page and 7.9 on the teachers' transcription.
- **Limits:** our reading: the pupils were in primary school, and the text was read by GPT-4o, not PaddleOCR. Not every
  grading score improved with the human transcription.
- **For SNAPTIX:** direct evidence that reading errors become marking errors. It supports the step in which faculty
  confirm or correct the extracted text before any evaluation runs.

#### S12. Grading Handwritten Engineering Exams with Multimodal Large Language Models

- **Authors, year, venue:** Janez Perš, Jon Muhovič, Andrej Košir, Boštjan Murovec. 2026. arXiv:2601.00730.
- **Link:** [arxiv.org/abs/2601.00730](https://arxiv.org/abs/2601.00730)
- **What it did:** graded scanned handwritten engineering quizzes, including circuit sketches, with three separate model
  calls per task, a further model call that merges them, fixed templates and "deterministic validation".
- **What it found:** with GPT-5.2 and Gemini-3 Pro, about an 8-point mean absolute difference from the lecturer's grades,
  and an estimated 17% of papers needing manual review at a disagreement threshold of 40 points. Removing the reference
  solution or simplifying the prompts led to "systematic over-grading".
- **Limits:** the authors call the evaluation "preliminary": one quiz and one human grader. The course had about 15
  students and the quiz three questions.
- **For SNAPTIX:** the most similar system here, and the most useful comparison. It also uses reference material, repeated
  readings and fixed checks. The differences are that it reads the image directly, handles diagrams, and lets a model
  merge the grades. SNAPTIX marks text only, does not average readings, and has a person review every answer.

### How far human markers agree

#### S13. A Review of the Literature on Marking Reliability

- **Authors, year, venue:** Michelle Meadows, Lucy Billington. May 2005. Report commissioned by the National Assessment
  Agency.
- **Link:** [PDF on gov.uk](https://assets.publishing.service.gov.uk/government/uploads/system/uploads/attachment_data/file/605569/0505_Meadows_and_Billington_CERP_RP.pdf).
  Read: the introduction, the sections on marking studies, mark schemes and double marking, and the conclusions.
- **What it did:** reviewed about a century of research on the reliability of marking, mainly of external examinations.
- **What it found:** "the inherent unreliability associated with assessment in general, and associated with marking in
  particular". In one early study, 142 teachers gave the same English paper between 50 and 98 per cent. In another, five
  markers of the same essay scripts differed by 19 marks out of 100 on average. Highly structured questions were marked
  most reliably and essays least; in studies of physics and electronic engineering, correlations between markers were
  usually 0.9 or above. More detailed mark schemes often help, but not always. In a study of multiple marking, the
  largest gain came from moving from one marker to two.
- **Limits:** the authors say that studies differ in so many ways that it is hard to conclude which factors matter. Our
  reading: the review is from 2005 and mostly about British examinations.
- **For SNAPTIX:** human marks are not a perfect reference. When SNAPTIX is validated, each answer needs at least two
  human markers, and the comparison should be with how far they agree with each other. The gain from a second marker was
  found for independent people, not for one model asked twice.

### Human oversight of AI marking

#### S14. Balancing Cost and Quality: An Exploration of Human-in-the-loop Frameworks for Automated Short Answer Scoring

- **Authors, year, venue:** Hiroaki Funayama, Tasuku Sato, Yuichiroh Matsubayashi, Tomoya Mizumoto, Jun Suzuki, Kentaro
  Inui. 2022. arXiv:2206.08288; listed there as to appear in the proceedings of AIED 2022.
- **Link:** [arxiv.org/abs/2206.08288](https://arxiv.org/abs/2206.08288)
- **What it did:** simulated sharing the work: the model keeps the answers it is confident about and sends the rest to a
  person. The confidence threshold is chosen on a development set to meet a target error.
- **What it found:** the framework "allows automatic scoring models and human graders to achieve the target scoring
  quality" in most settings. At the strictest setting, questions on which human graders agreed more could be scored
  automatically about twice as often as those on which they agreed less.
- **Limits:** the authors assume that trained human graders make no errors, and note that real graders do not match
  perfectly. Our reading: it was a simulation with a trained BERT model, not a language model given a prompt.
- **For SNAPTIX:** confidence is useful for directing attention only if the threshold is set on real marked answers.
  SNAPTIX's thresholds are provisional defaults and not calibrated, and confidence never lets an answer skip review.

#### S15. Why do experts miss AI's errors? Evidence from a randomized labeling experiment

- **Authors, year, venue:** Sofoklis Goulas, Rigissa Megalokonomou, Panagiotis Sotirakopoulos. 2026. *PNAS Nexus*, 5(6),
  pgag146.
- **Link:** [DOI 10.1093/pnasnexus/pgag146](https://doi.org/10.1093/pnasnexus/pgag146),
  [open-access copy, PMC13248211](https://pmc.ncbi.nlm.nih.gov/articles/PMC13248211/)
- **What it did:** in a preregistered experiment, 1,339 teachers in Greece re-marked the same student work, shown with a
  deliberately wrong mark that was labelled as coming from an AI or from a colleague.
- **What it found:** when the wrong mark was too harsh, the distance between the teacher's mark and the fair mark was
  "22% larger when the score was labeled as AI-generated". When it was too lenient, there was no significant difference
  between the two labels. In both cases, the authors say, teachers "anchor strongly" on the suggested mark.
- **Limits:** the authors note that the result may be restricted to the Greek context. Our reading: each teacher judged
  one exercise.
- **For SNAPTIX:** a mandatory human review is necessary but may not catch every error, and students marked too low are
  the ones at risk. Showing the criteria, the quoted evidence and the page image gives the reviewer something to check
  other than a number. Whether that is enough has not been tested.

### Prompt injection

#### S16. Not what you've signed up for: Compromising Real-World LLM-Integrated Applications with Indirect Prompt Injection

- **Authors, year, venue:** Kai Greshake, Sahar Abdelnabi, Shailesh Mishra, Christoph Endres, Thorsten Holz, Mario Fritz.
  2023. arXiv:2302.12173.
- **Link:** [arxiv.org/abs/2302.12173](https://arxiv.org/abs/2302.12173)
- **What it did:** showed that instructions hidden in the data a language model reads can take control of an application,
  even when the attacker never talks to the model directly.
- **What it found:** applications built on language models "blur the line between data and instructions". The attacks
  worked on Bing's GPT-4 powered Chat and on test applications, and "effective mitigations of these emerging threats are
  currently lacking".
- **Limits:** the authors did not measure success rates and tested real products only through local files.
- **For SNAPTIX:** the student's answer and the retrieved passages are both data that the model reads, so both are ways
  in. SNAPTIX marks both as untrusted in the prompt.

#### S17. "\*\*Important\*\* You should give me full credits!": Exploring Prompt Injection Attacks on LLM-Based Automatic Grading Systems

- **Authors, year, venue:** Hang Li, Fedor Filippov, Yuping Lin, Pengfei He, Kaiqi Yang, Yucheng Chu, Hui Liu, Jiliang
  Tang, Yingqian Cui. 2026. arXiv:2606.03090.
- **Link:** [arxiv.org/abs/2606.03090](https://arxiv.org/abs/2606.03090)
- **What it did:** added instructions to student answers to raise the score, with 30 questions, 100 answers to each and
  five grading models, then tested two kinds of defence.
- **What it found:** the attacks raised the score in 56.9% of attempts on average. A warning in the prompt reduced
  two of the three kinds of attack, but for most models they still succeeded more than 30% of the time. For
  Gemini-3-Flash with the warning, the three kinds succeeded in 56.3%, 18.2% and 56.3% of attempts. A separate detection
  model did better (22.2%, 17.3% and 23.0%), assuming that every detected answer then gets its original score.
- **Limits:** the authors tested only methods that need no training, and say the field changes quickly. Our reading: the
  attacks were on scores given directly by the model, and the answers were text, not handwriting.
- **For SNAPTIX:** the most important warning in this survey. SNAPTIX relies on a warning in the prompt, which is the
  weaker defence tested here, and it uses a Gemini model (not the version tested). The student cannot change the rubric,
  the maximum marks or the arithmetic, but text in an answer could still push a criterion's status from `MISSING` to
  `SATISFIED`. The person who reviews the answer is the real safeguard.

### Outcome-based education and attainment

#### S18. An Effective Tool For The Attainment of Course Outcome's and Programme Outcome's

- **Authors, year, venue:** R. Vijaya Prakash. April 2015. *Journal of Engineering Education Transformations*, 28(4),
  78–82. (Title as printed.)
- **Link:** [PDF of the article](https://sciresol.s3.us-east-2.amazonaws.com/srs-j/jeet/pdf/volume28/issue4/JEET412.pdf)
- **What it did:** calculated course outcome (CO) and programme outcome (PO) attainment for one engineering course in
  India in two ways: from whole assessments, and from single questions mapped to outcomes ("segregated").
- **What it found:** attainment is the share of students who reach a target, here 50% of the marks. The two ways gave
  different results for the same course (for CO2, 79.4% and 69.9%), and the segregated way was "more sensitive towards
  identifying the issues", but needs more data. The author reports "no common ground of understanding with regard to
  determining the percentage of achievement".
- **Limits:** our reading: it covers one course at one college, and its text and tables do not agree everywhere (for
  example, on which PO falls below the limit).
- **For SNAPTIX:** supports mapping single questions to outcomes and counting the students who reach a target. It also
  shows that the rule is a local choice, which is why SNAPTIX is designed to have faculty enter the target and cut-offs
  and to suggest none.

## 3. Comparison table

| Source | Topic | Data or setting | Main finding, as reported | Consequence for SNAPTIX |
| --- | --- | --- | --- | --- |
| S1 Burrows et al., 2015 (abstract only) | ASAG survey | 35 systems | Five themes; an "era of evaluation" is the newest | Marking short answers by computer is not new |
| S2 Kortemeyer, 2023 | GPT-4 as grader | SciEntsBank, Beetle | F1 0.744 and 0.611 (two-way); below specialised models | A reference answer does not guarantee better grading |
| S3 Henkel et al., 2024 | GPT-4 as grader | 1,710 school answers | Kappa 0.70, against 0.75 between teachers | Promising for low-stakes, right-or-wrong answers |
| S4 Jade and Yartsev, 2025 | ChatGPT as grader | 557 postgraduate answers | 1.34 of 10 lower than the expert; ICC1 0.086 | Consistent is not the same as correct |
| S5 Stureborg et al., 2024 | Reliability of model judges | Text summaries | Agreement with itself 0.587; between people 0.659 | Ask for a status, not a number |
| S6 Kim et al., 2025 | Shared errors | Over 350 models | Same wrong answer 60% of the time on one dataset | Two AI readings are not two examiners |
| S7 Zhao et al., 2025 | Rubric and examples | Three datasets, four proof questions | Rubric helped on two of four questions | Judging each criterion is reasonable; benefit varies |
| S8 Lewis et al., 2020 | RAG | Question answering | More factual than without retrieval (42.7% against 7.1%) | Basis of the retrieval step |
| S9 Chu et al., 2025 | RAG for grading | 124 school answers | Accuracy rose; kappa still 0.000 to 0.331 | Retrieval may help; must be tested |
| S10 Cui et al., 2025 | OCR (PP-OCRv5) | 17 scenarios | 26% fewer errors than before on handwriting | Remaining errors are unknown for our sheets |
| S11 Aisyah et al., 2025 | Handwriting to grade | 646 answer sheets | Reading errors carry over into grading | Confirm the text before evaluation |
| S12 Perš et al., 2026 | Handwritten engineering quizzes | One quiz, one lecturer | About 8 points from the lecturer; estimated 17% need review | Closest system; preliminary evidence |
| S13 Meadows and Billington, 2005 | Human marking | Literature review | Marking is inherently unreliable | Compare with two human markers, not one |
| S14 Funayama et al., 2022 | Human-in-the-loop | Two datasets, simulated | Target quality reached with a tuned threshold | Calibrate thresholds before trusting them |
| S15 Goulas et al., 2026 | Oversight by teachers | 1,339 teachers | Harsh errors corrected less if labelled AI (gap 22% larger) | Review is needed but not sufficient |
| S16 Greshake et al., 2023 | Prompt injection | Bing Chat, test applications | Data can act as instructions | Answers and passages are untrusted |
| S17 Li et al., 2026 | Injection in grading | 30 questions, five models | 56.9% of attacks raised the score | A warning in the prompt is a weak defence |
| S18 Prakash, 2015 | CO and PO attainment | One course | The method changes the result | Faculty set the rule |

The figures in different rows come from different tasks and measures. They cannot be compared with each other.

## 4. Synthesis by theme

**Language models can grade some short answers, but the results depend on the task.** Agreement was close to that of
teachers for school quiz answers judged right or wrong (S3) and poor for postgraduate medical answers (S4). On standard
datasets a general model was behind specialised ones (S2). No source here supports a general statement that AI marks as
well as a teacher.

**Consistent is not correct.** Models vary between samples and have habits in how they score (S5). When they are
consistent, they can still be far from the examiner (S4), and different models tend to share mistakes (S6). A repeated
reading is therefore a check for uncertainty, not a check for truth.

**Structure helps, unevenly.** Checklist-like criteria led to less disagreement (S4). Judging each rubric item and
computing the score improved accuracy on some questions and not on others (S7). Human marking shows a similar pattern:
structured questions are marked more reliably, but a more detailed mark scheme does not always help (S13).

**Reference material matters, and more is not always better.** Removing the reference solution caused over-grading in
S12, while a reference answer lowered the result on one dataset in S2. Retrieval improved accuracy in S9, but agreement
stayed low and extra passages did not always help.

**Reading handwriting is a weak point.** Errors in reading carry over into grading (S11). The developers of PaddleOCR
report progress on handwriting, but not the best results for English (S10). S12 avoids a separate OCR step, but gives
only preliminary evidence.

**Human marks are a reference, not the truth.** Markers disagree, more for essays than for structured questions (S13),
and even teachers judging short answers right or wrong disagreed on 13% of them (S3). Any accuracy figure depends on who
the comparison is with.

**Human review is necessary and imperfect.** People can take the uncertain cases if the threshold is tuned on marked data
(S14). But people also lean towards the mark they are shown, and correct harsh marks less when they believe an AI gave
them (S15).

**Student answers can carry instructions.** Data can act as instructions in any application of this kind (S16), and in
grading the attacks tested were often successful, even with a warning in the prompt (S17).

**Attainment is a policy choice.** Two reasonable ways of calculating it gave different results for one course, and
colleges do not agree on the method (S18).

### What this means for the design

| Design choice in SNAPTIX | Related sources | What is still open |
| --- | --- | --- |
| Faculty confirm the extracted text before evaluation | S10, S11 | OCR accuracy on our students' handwriting |
| The model gives a status and quoted evidence per criterion, never a mark | S4, S5, S7 | How often the status is right |
| Fixed rules calculate the marks from the approved rubric | S7, S12 | Whether the rule for partial credit matches faculty judgement |
| Retrieval only from material approved for the assessment | S8, S9 | Whether retrieval improves the judgements at all |
| Two separate readings compared by fixed rules; a difference goes to a person (issue #20) | S5, S6, S12 | How often both readings are wrong in the same way |
| A person reviews every answer, whatever the confidence | S13, S14, S15 | Whether reviewers notice wrong AI proposals |
| Answers and passages are treated as untrusted data | S16, S17 | Resistance to injection, which has not been measured |
| Faculty enter the attainment rule; SNAPTIX suggests no values | S18 | Each college's own policy |

## 5. The gap SNAPTIX addresses

Each source above studies one part of the problem: grading typed answers, reading handwriting, retrieval, review by
people, or attacks. S12 is the closest to a whole system, and it reports one quiz from one course.

Among these 18 sources we did not find one that describes, for handwritten university answers, a single workflow in which

- faculty confirm the text read from the page before it is evaluated,
- the model only judges the approved criteria and quotes its evidence, and fixed rules calculate the marks,
- a person decides the final marks of every answer before a student sees a result, and
- each step is recorded, so that a mark can be traced back to the answer, the evidence and the reviewer.

SNAPTIX is a working prototype of such a workflow. Its contribution is one of **engineering and process**: putting known
parts together so that the AI's role is limited and visible and faculty stay responsible. It is not a new grading model,
and we do not claim that it is more accurate, faster or fairer than marking by hand or than any system above.

**SNAPTIX has measured no accuracy.** The [handwriting benchmark](handwriting-validation.md) is built, but no genuine set
of answer sheets has been evaluated, and AI proposals have not been compared with marks given by faculty. The survey
suggests what such a study needs:

1. genuine answer sheets, with consent, and transcriptions checked by a second person (S10, S11);
2. at least two faculty members marking each answer separately, so that agreement with SNAPTIX can be compared with
   agreement between them (S3, S13);
3. results per type of question and criterion, not only an average (S4, S7);
4. the same answers with and without retrieval (S9), and with one and two readings (S5, S6);
5. answers containing injected instructions (S17), and wrong AI proposals to see whether reviewers correct them (S15).

## 6. Limits of this survey

- It is a selection of 18 sources, found by web search in December 2026. Relevant work was certainly missed, so the gap in
  section 5 is a statement about these sources and not about the whole field.
- Many of the sources are arXiv preprints. S2, S3, S4, S5, S7, S10, S12, S16 and S17 were read as preprints, and we did
  not confirm peer review for the version read.
- S1 was read as an abstract only. S5, S6, S8, S10, S13, S15, S16 and S17 were read in part: the abstract and the
  sections with the results used here, but not every section or appendix.
- The National Board of Accreditation's own documents could not be opened, so S18 stands alone for attainment; the team
  should add the current NBA manual.
- Most studies test language models that have since been replaced, and none tests the Gemini model SNAPTIX is configured
  to use by default.
