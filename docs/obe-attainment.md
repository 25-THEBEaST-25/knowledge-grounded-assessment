# CO, PO and PSO attainment

How SNAPTIX calculates attainment from published results, with one example worked out by hand. The tables and routes are in
[architecture.md](architecture.md#course-outcome-attainment); the words in [GLOSSARY.md](../GLOSSARY.md).

SNAPTIX decides none of the policy. The target mark, the cut-offs, the strengths of the matrix, the method for POs, the weights of
the assessments and the target levels are entered by faculty. None has a default or a suggested value, and without them the figure
that needs them does not exist. Weights and target levels are optional: without them everything is calculated and shown as before.

Two different targets: the **target mark** (section 1) is what a student needs, in percent. The **target level** (section 2) is what
an outcome should reach, up to 3.

## 1. CO attainment

For one CO of a course plan without weights, over the published results of students' current answer sheets:

1. A student's percentage is their final marks divided by the maximum, summed over the questions mapped to the CO.
2. The share is the students at or above the **target**, divided by the students with at least one such question.
3. The level is the highest **cut-off** the share reaches: 1, 2 or 3, else 0.

So all assessments of the plan count together, by their marks.

### With assessment weights

Faculty may give each assessment a **weight**, for example to an internal test and a final examination. The same three steps then
give the CO a level in each assessment by itself, and

> level of the CO = sum of (level in the assessment × weight) ÷ sum of the weights,
> over the assessments in which the CO has a level

- The level can be a fraction. It is calculated exactly and rounded to four decimals only where it is shown.
- A weight is from 0.01 to 100. Weights count in proportion: 30 and 70 are the same as 3 and 7, and they need not add up to 100.
- An assessment in which the CO has no level (none of its questions, or no published result) is in neither sum, and is named.
- **Every assessment with a question mapped to a CO needs a weight as soon as one has.** Until then no CO has a level
  (`weights_incomplete`), and the page names the assessments without one. An assessment none of whose questions is mapped needs none.
- There is then no one share of students behind the level, so none is shown. Each assessment still shows its own.
- An assessment that leaves the plan (another term, or its ownership ends) takes its weight out of the sums, and brings it back if it
  returns. If no assessment left in the plan has a weight, the marks count together again; the page always says which of the
  two applies. "Clear the weights" also removes those of assessments that are not in the plan at the moment.
- A student whose marks nobody decided is left out of that assessment only.

## 2. PO and PSO attainment

A PO or PSO is calculated from the levels of the COs mapped to it in the matrix, each with a strength of 1, 2 or 3. Faculty
choose one of two methods in the plan:

| Method | Formula |
| --- | --- |
| Weighted mean (`weighted_mean`) | sum of (level × strength) ÷ sum of the strengths |
| Scaled strength (`scaled_strength`) | sum of (level × strength) ÷ (3 × number of COs) |

Both are common, both give a figure from 0 to 3, and they give **different figures for the same class**. Under the weighted mean a
CO at level 3 gives 3 whatever its strength; under scaled strength a weakly mapped CO can never give more than 1. Which one applies is the college's decision.

### Worked example

Five students, one question of 1 mark for each CO, a target of 50 %, and cut-offs of 40, 60 and 80 % (made-up values):

| CO | Students at the target | Share | Level | Strength to PO1 | Level × strength |
| --- | --- | --- | --- | --- | --- |
| CO1 | 5 of 5 | 100 % | 3 | 3 | 9 |
| CO2 | 2 of 5 | 40 % | 1 | 1 | 1 |
| CO3 | 3 of 5 | 60 % | 2 | 2 | 4 |
| Sum | | | | 6 | 14 |

- Weighted mean: 14 ÷ 6 = **2.3333**
- Scaled strength: 14 ÷ (3 × 3) = **1.5556**

If CO2 had no level, it would be left out of both sums: 13 ÷ 5 = **2.6** and 13 ÷ (3 × 2) = **2.1667**, with "CO2 left out" beside
the figure. `backend/tests/test_programme_attainment.py` checks all four numbers.

The course plan page and the CSV report show every CO with its level, strength and product, so that each sum can be done again
by hand.

With assessment weights the levels are fractions, and both formulas use the exact ones.

### Target levels, gaps and weak outcomes

Faculty may enter one target level for all COs and one for all POs and PSOs, above 0 and at most 3. Then, for each outcome with a figure:

> gap = target level − attainment; the target is reached when the gap is 0 or less

The exact figures are compared, not the rounded ones: 4 ÷ 3 is shown as 1.3333, reaches a target of 1.3333 and misses 1.3334.
Without a target there is no gap and no judgement, and nothing is called weak.

**Weak outcomes** are those below their target, largest gap first. Beside each is what the published results show, not why:

- for a CO: up to three of its questions with the lowest mean percentage, and its level in each assessment;
- for a PO or PSO: its COs with their levels and strengths, lowest level first. Under scaled strength also the highest figure possible
  if all those COs were at level 3: weak mappings alone can keep a PO below its target.

Outcomes with a target but without a figure are listed as not judged.

## 3. A programme

A **programme** is entered by one faculty member and holds their own course plans. For each PO and PSO code, its figure is the
mean of the figures of those plans that have one. Every plan counts the same, whatever the size of its class. The number of
courses used and left out is shown, and why each was left out.

- Plans with **different methods** are not averaged: the same class has two different figures under the two methods, so a mean
  would depend on who chose which. The figures are listed side by side instead.
- The same code described in different words in two plans is averaged with a warning: it may not be the same outcome.
- Filters: academic year and semester.

## 4. Terms

A plan and an assessment can have an academic year and a semester, as faculty write them. A plan covers the assessments of its
subject **with the same term**; a plan without a term covers those without one. The page lists the assessments a plan leaves
out for this reason. Capitals and spaces do not matter, but "2026-27" and "2026-2027" are two different years.

### Trend over terms

For the caller's own plans of one subject, the page shows the level of each CO and the figure of each PO and PSO in each term, as
bars and in a table. No change between terms is calculated.

- **Order.** Terms are free text and SNAPTIX has no calendar. They are ordered by academic year as text, with numbers by value
  ("2025-26" before "2026-27"); within a year by the first answer sheet of the plan, because "Even" may come after "Odd"; then by
  semester as text. Within a year, plans without an answer sheet come last, and after all years the plans without a year. An answer
  sheet uploaded long after its examination can put a semester in the wrong place.
- **Same outcome?** Outcomes are matched by code, as in a programme (section 6). Other descriptions give a warning.
- **Not comparable.** The rule, weights and method of each term are in the table. If they are not the same in the terms that have a
  figure, the page says that the figures are not directly comparable; also if other COs or strengths are mapped to a PO. Weights are
  compared in proportion and by the titles of the assessments, so with other titles they count as different.

## 5. Missing data

Missing is never 0. Instead of a figure there is a reason:

| Reason | Meaning |
| --- | --- |
| `rule_not_set` | The target mark and the cut-offs are not entered |
| `weights_incomplete` | Some assessments that assess a CO have a weight and others do not |
| `method_not_chosen` | No method is chosen for POs and PSOs |
| `no_questions` | No question is mapped to the CO |
| `not_mapped` | No CO is mapped to the PO or PSO |
| `no_data` | No published result for it, or no mapped CO has a level |

A CO at **level 0** is not missing: it counts as 0.

Who is not in a figure is counted beside it or in the report: students on the roster without an answer sheet, sheets without a
published result, students with an answer nobody decided, and students whose questions have no maximum marks. None of them changes
a level. Whether an absent student should count as not reaching the target is a policy SNAPTIX does not decide.

## 6. Distribution, students and reports

- The **distribution** counts published results in ten bands: 0 to under 10 %, and so on; the last one, 90 to 100 %, includes
  100 %. In a whole plan a student counts once for each assessment. It holds no names.
- The **student list** and the three **CSV reports** (CO attainment, PO and PSO attainment, student performance) are for the
  plan's owner only. Each report states the rule, the weights, the method, the target levels, the number of results, the time it was
  made and what is missing. With weights, the CO report has a table with every product of the weighted means, and with a target
  level the reports have a table of the gaps. Each download is in the audit log, without the students' names.
- In a report, a text that a spreadsheet would run as a formula (starting with `=`, `+`, `-`, `@`, a tab or a line break) has
  an apostrophe in front, and so has such a part after a `;`, a tab or a line break inside a text. Spreadsheet
  programs may still drop leading zeros of a roll number when they open a CSV file.
- The **printable report** (`/faculty/course-plans/[id]/report`) has all of this on one page, for the browser to print or to save as a
  PDF. It holds no student's name unless "Include the student list" is ticked, and each time that is done is in the audit log.
- A **programme** has a report of its own: the mean of each PO and PSO, and each course's figure or the reason it has none.
- Over several courses, "PO1", "PO 1" and "PO-1" are one outcome; "PO1.1" and "PO11" are not. A subject code is likewise the same
  course whatever its capitals and spaces.

## 7. Limits

- **Direct attainment only**: from assessments. Surveys and other indirect measures are not covered, nor a weight between the two.
- **One weight for an assessment**, for all COs. A CO that only one assessment covers has the level it reached there, whatever the weight.
- **One target level for all COs, and one for all POs and PSOs.** Not one for each outcome.
- **One faculty member at a time.** Nobody sees the plans of others, so there is no figure for a programme across its faculty. That
  needs a role, such as a programme coordinator, which has not been decided.
- **Calculated when asked for and stored nowhere.** Publishing, unpublishing or changing a rule changes the figures at the next
  reading. To keep the figures of a day, download the report.
- **No paging.** A programme reads all its course plans at once. That is meant for the plans of one faculty member, not for
  thousands; how it behaves at that size has not been measured.

## 8. A whole class, by hand

Worked out on paper, without the application. `backend/tests/test_attainment_reference_class.py` enters this class and compares the
pages and the CSV files with it. Target 60 %; level 1 from 50 %, level 2 from 60 %, level 3 from 70 % of the students. Made-up marks.

| | T1 Q1 /10 | T1 Q2 /5 | T1 Q3 /5 | T2 Q1 /20 | T2 Q2 /10 | T2 Q3 /10 | T2 Q4 /5 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **CO** | CO1 | CO2 | CO3 | CO2 | CO3 | CO4 | CO1 |
| S1 | 9 | 4 | 4 | 16 | 8 | 5 | 5 |
| S2 | 6 | 3 | 2 | 12 | 7 | 4 | 3 |
| S3 | 5 | 4 | 3 | 10 | 6 | 3 | 4 |
| S4 | 7 | 1 | 1 | 15 | 2 | 5.5 | 2 |
| S5 | 4 | 5 | 5 | 8 | 9 | 2 | 3 |
| S6 | 8 | 0 | 3 | 14 | 6 | 1 | 4 |
| S7 | 3 | 3 | 0 | 11 | 5 | 6 | 5 |
| S8 | 10 | 5 | 2.5 | 20 | 6.5 | 0 | 5 |
| S9 | 5.5 | 3.5 | 4 | absent | absent | absent | absent |

T2 also has a Q5 that is mapped to no CO, S10 has a sheet with full marks that is **not published**, and CO5 has no question. None of
these may change a figure.

Each student's marks for each CO, **bold** where they reach 60 % of the maximum (S9: of T1 alone):

| | CO1 /15 | CO2 /25 | CO3 /15 | CO4 /10 |
| --- | --- | --- | --- | --- |
| S1 | **14** | **20** | **12** | 5 |
| S2 | **9** | **15** | **9** | 4 |
| S3 | **9** | 14 | **9** | 3 |
| S4 | **9** | **16** | 3 | 5.5 |
| S5 | 7 | 13 | **14** | 2 |
| S6 | **12** | 14 | **9** | 1 |
| S7 | 8 | 14 | 5 | **6** |
| S8 | **15** | **25** | **9** | 0 |
| S9 | 5.5 of 10 | **3.5 of 5** | **4 of 5** | – |
| Share | 6 of 9 = 66.6667 % | 5 of 9 = 55.5556 % | 7 of 9 = 77.7778 % | 1 of 8 = 12.5 % |
| **Level** | **2** | **1** | **3** | **0** |

| | Strengths | Weighted mean | Scaled strength |
| --- | --- | --- | --- |
| PO1 | CO1 3, CO2 2, CO3 1 | (6 + 2 + 3) ÷ 6 = **1.8333** | 11 ÷ 9 = **1.2222** |
| PO2 | CO2 3, CO4 2 | (3 + 0) ÷ 5 = **0.6** | 3 ÷ 6 = **0.5** |
| PO3 | CO5 3 | no figure: CO5 has no level | no figure |
| PO4 | CO4 1 | 0 ÷ 1 = **0** | 0 ÷ 3 = **0** |
| PSO1 | CO1 1, CO3 3, CO5 2 | (2 + 9) ÷ 4 = **2.75**, CO5 left out | 11 ÷ 6 = **1.8333** |
| PSO2 | none | no figure: not mapped | no figure |

## 9. Weights, target levels and a trend, by hand

Also worked out on paper. `backend/tests/test_weights_and_targets.py` enters this class, and `test_trend.py` the terms. Target mark 50 %;
level 1 from 40 %, level 2 from 60 %, level 3 from 80 % of the students. Weights: Internal 30, End 70. Made-up values.

| | Internal Q1 /10 | Internal Q2 /5 | End Q1 /20 | End Q2 /10 |
| --- | --- | --- | --- | --- |
| **CO** | CO1 | CO2 | CO1 | CO3 |
| S1 | **8** | **3** | **20** | **9** |
| S2 | **6** | **2.5** | **10** | **8** |
| S3 | **5** | 2 | 9 | **7** |
| S4 | 4 | 1 | 3 | **6** |
| S5 | 2 | 0 | absent | absent |
| Share | 3 of 5 = 60 % | 2 of 5 = 40 % | 2 of 4 = 50 % | 4 of 4 = 100 % |
| **Level** | **2** | **1** | **1** | **3** |

| | Weighted mean of the levels | Level | Gap to a target level of 1.3 |
| --- | --- | --- | --- |
| CO1 | (2 × 30 + 1 × 70) ÷ (30 + 70) = 130 ÷ 100 | **1.3** | 0: reached |
| CO2 | 1 × 30 ÷ 30, End left out: no question of CO2 | **1** | 0.3 below |
| CO3 | 3 × 70 ÷ 70, Internal left out: no question of CO3 | **3** | −1.7: reached |
| CO4 | no question | none | not judged |

Without weights CO1 would be at level 1: all marks together, S1 has 28 of 30 and S2 16 of 30, the others less than half, so 2 of 5 = 40 %.

| | Strengths | Weighted mean | Gap to 1.5 | Scaled strength |
| --- | --- | --- | --- | --- |
| PO1 | CO1 3, CO2 2, CO3 1, CO4 1 | (3.9 + 2 + 3) ÷ 6 = **1.4833**, CO4 left out | 0.0167 below | 8.9 ÷ 9 = **0.9889** |
| PO2 | CO4 2 | no figure | not judged | no figure |
| PSO1 | CO1 2 | 2.6 ÷ 2 = **1.3** | 0.2 below | 2.6 ÷ 3 = **0.8667** |

Weak outcomes under the weighted mean, largest gap first: CO2 (0.3), PSO1 (0.2), PO1 (0.0167). Beside CO2: Internal Q2 with a mean of
8.5 of 25 marks = 34 %. Under scaled strength PO1 and PSO1 could be at most 3 × 6 ÷ 9 = 2 and 3 × 2 ÷ 3 = 2.

The same rule in five plans of one subject, each with one question of CO1:

| In this order | Students at the target | CO1 |
| --- | --- | --- |
| 2024-25, Odd | 3 of 4 = 75 % | 2 |
| 2025-26, Odd | 1 of 2 = 50 % | 1 |
| 2025-26, Even (its first answer sheet came later) | 2 of 2 = 100 % | 3 |
| 2025-26, Summer (no answer sheet) | none | no data |
| no term | 0 of 1 = 0 % | 0 |
