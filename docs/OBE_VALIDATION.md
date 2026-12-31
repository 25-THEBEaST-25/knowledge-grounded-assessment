# Validation of the CO, PO and PSO figures

Whether SNAPTIX calculates what [obe-attainment.md](obe-attainment.md) says. It does **not** say that the method is the one your college or an
accreditation body requires: nobody from an institution has compared it with their rules. SNAPTIX suggests no target, cut-off, strength, weight or method.

## Formulas

| Figure | Definition |
| --- | --- |
| A student's percentage for a CO | final marks ÷ maximum marks, both summed over the questions mapped to that CO |
| Share of a CO | students at or above the target ÷ students with at least one such question |
| Level of a CO | the highest of three cut-offs that the share reaches: 1, 2 or 3, else 0 |
| Level with assessment weights | sum of (level in the assessment × weight) ÷ sum of the weights, over the assessments that assess the CO |
| PO or PSO, weighted mean | sum of (CO level × strength) ÷ sum of the strengths |
| PO or PSO, scaled strength | sum of (CO level × strength) ÷ (3 × number of COs) |

Calculated in exact fractions and rounded only for display.

## Assumptions

- Only **published** results of a student's current sheet count.
- Missing is never 0. A CO without questions, results or rule has no level, and is left out of both sums of a PO. The page names it.
- Level 0 is a result and does count.
- A student without a sheet is in no share, and is counted beside the figure.
- No denominator can be 0: without students, maximum marks or strengths there is a reason instead of a figure.
- A share exactly on a cut-off, or a mark exactly on the target, reaches it.

## Worked example

Target 60 %, cut-offs 50, 60 and 70 % of the students. The class of nine is in [obe-attainment.md](obe-attainment.md#8-a-whole-class-by-hand).

| CO | At the target | Share | Level |
| --- | --- | --- | --- |
| CO1 | 6 of 9 | 66.6667 % | 2 |
| CO2 | 5 of 9 | 55.5556 % | 1 |
| CO3 | 7 of 9 | 77.7778 % | 3 |
| CO4 | 1 of 8 | 12.5 % | 0 |

PO1 with strengths CO1 3, CO2 2, CO3 1: weighted mean (2×3 + 1×2 + 3×1) ÷ 6 = 11 ÷ 6 = **1.8333**; scaled strength 11 ÷ (3 × 3) = **1.2222**.

The example with weights and target levels is in [section 9](obe-attainment.md#9-weights-target-levels-and-a-trend-by-hand).

## Evidence

| Check | Independent of the application? | Result |
| --- | --- | --- |
| The class above on paper, against the pages and CSV files (`test_attainment_reference_class`) | yes: worked out by hand | equal |
| The same class again on 31 December 2026 with a separate 20-line program that uses nothing of SNAPTIX | yes | all 4 COs, and PO1, PO2, PO4 and PSO1 under both methods (PSO1's empty CO left out): equal |
| Classes made at random, every page and CSV figure (`test_dashboard_against_database`) | yes: SQL and exact fractions, straight from the tables | equal |
| The formulas against a second version (`test_attainment_by_hand`) | second calculation in the tests | equal |
| Weights, targets, gaps, trend (`test_weights_and_targets`, `test_trend`) | yes: worked out by hand | equal |
| 11 rules changed on purpose, one at a time | – | a test noticed each |
| Boundaries, no students, no maximum, no strength (`test_attainment_audit`) | – | a reason, never 0 |

## What is not shown

- That the method is your institution's. Before real use, let the person responsible for OBE work out one past course with it and compare.
- Indirect attainment (surveys): not built. Figures across several faculty members: not built.
