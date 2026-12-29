# CO, PO and PSO attainment

How SNAPTIX calculates attainment from published results, with one example worked out by hand. The tables and routes are in
[architecture.md](architecture.md#course-outcome-attainment); the words in [GLOSSARY.md](../GLOSSARY.md).

SNAPTIX decides none of the policy. The target, the cut-offs, the strengths of the matrix and the method for POs are entered by
faculty. None has a default or a suggested value, and without them the figure that needs them does not exist.

## 1. CO attainment

For one CO of a course plan, over the published results of students' current answer sheets:

1. A student's percentage is their final marks divided by the maximum, summed over the questions mapped to the CO.
2. The share is the students at or above the **target**, divided by the students with at least one such question.
3. The level is the highest **cut-off** the share reaches: 1, 2 or 3, else 0.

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

## 5. Missing data

Missing is never 0. Instead of a figure there is a reason:

| Reason | Meaning |
| --- | --- |
| `rule_not_set` | The target and the cut-offs are not entered |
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
  plan's owner only. Each report states the rule, the method, the number of results, the time it was made and what is missing.
  Each download is in the audit log, without the students' names.
- In a report, a text that a spreadsheet would run as a formula (starting with `=`, `+`, `-`, `@`, a tab or a line break) has
  an apostrophe in front, and so has such a part after a `;`, a tab or a line break inside a text. Spreadsheet
  programs may still drop leading zeros of a roll number when they open a CSV file.
- A **programme** has a report of its own: the mean of each PO and PSO, and each course's figure or the reason it has none.
- Over several courses, "PO1", "PO 1" and "PO-1" are one outcome; "PO1.1" and "PO11" are not. A subject code is likewise the same
  course whatever its capitals and spaces.

## 7. Limits

- **Direct attainment only**: from assessments. Surveys and other indirect measures are not covered, nor a weight between the two.
- **All assessments count together** by their marks. There is no separate weight for internal and final examinations.
- **One faculty member at a time.** Nobody sees the plans of others, so there is no figure for a programme across its faculty. That
  needs a role, such as a programme coordinator, which has not been decided.
- **Calculated when asked for and stored nowhere.** Publishing, unpublishing or changing a rule changes the figures at the next
  reading. To keep the figures of a day, download the report.
- **No paging.** A programme reads all its course plans at once. That is meant for the plans of one faculty member, not for
  thousands; how it behaves at that size has not been measured.
