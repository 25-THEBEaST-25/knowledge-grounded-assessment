"""The attainment figures against a second calculation, written from the formulas in docs/obe-attainment.md with exact fractions
and nothing from the application. Random classes, with a fixed seed."""
import random
from fractions import Fraction
from types import SimpleNamespace as Row

from backend.app.services import attainment, programme_attainment


def test_co_levels_of_random_classes():
    rng = random.Random(21)
    seen = set()
    for _ in range(3000):
        asked = {n: Fraction(rng.randint(0, 40), 4) for n in range(rng.randint(1, 5))}  # question: its maximum
        of_co = {n for n in asked if rng.random() < 0.6}
        target, *cuts = [Fraction(rng.randint(1, 200), 2)] + sorted(rng.sample([Fraction(n, 2) for n in range(1, 201)], 3))
        rule = {"target_percent": float(target), **{f"level{i}_percent": float(c) for i, c in enumerate(cuts, 1)}}
        results, students = [], {}
        for sheet in range(rng.randint(0, 12)):
            student, answers = rng.randint(0, 9), []  # some students have a sheet in more than one assessment
            for n in asked:
                if rng.random() < 0.8:
                    marks = None if rng.random() < 0.03 else Fraction(rng.randint(0, int(asked[n] * 4)), 4)
                    answers.append(Row(question=Row(id=n), final_marks=None if marks is None else float(marks), max_marks=float(asked[n])))
                    if n in of_co:
                        students.setdefault(student, []).append((marks, asked[n]))
            results.append(Row(submission=Row(student_id=student), answers=answers))
        got = attainment._figures(rule, of_co, results)

        counted = [sum(m for m, _ in a) / sum(x for _, x in a) for a in students.values()
                   if all(m is not None for m, _ in a) and sum(x for _, x in a) > 0]
        if not of_co or not counted:
            assert got["level"] is None and got["share_percent"] is None
            seen.add(None)
            continue
        reached = sum(100 * p >= target for p in counted)
        share = Fraction(100 * reached, len(counted))
        level = 3 if share >= cuts[2] else 2 if share >= cuts[1] else 1 if share >= cuts[0] else 0
        assert (got["students"], got["reached"], got["level"]) == (len(counted), reached, level)
        assert abs(got["share_percent"] - float(share)) < 0.0001
        seen.add(level)
    assert seen == {None, 0, 1, 2, 3}  # every outcome was really met


def test_po_figures_of_random_matrices():
    rng = random.Random(22)
    rule = {"target_percent": 50.0}
    for _ in range(3000):
        cos = [(rng.choice([None, 0, 1, 2, 3]), rng.randint(1, 3)) for _ in range(rng.randint(0, 6))]  # level, strength
        mapped = [({"id": str(i), "code": f"CO{i + 1}", "level": level, "status": ""}, strength) for i, (level, strength) in enumerate(cos)]
        used = [(level, strength) for level, strength in cos if level is not None]
        total = sum(level * strength for level, strength in used)
        for method, divisor in (("weighted_mean", sum(s for _, s in used)), ("scaled_strength", 3 * len(used))):
            shown, exact = programme_attainment._of_outcome(method, rule, mapped)
            assert exact == (Fraction(total, divisor) if used else None)
            assert shown["left_out"] == [f"CO{i + 1}" for i, (level, _) in enumerate(cos) if level is None]
            assert exact is None or 0 <= exact <= 3
        assert programme_attainment._of_outcome(None, rule, mapped)[1] is None
        assert programme_attainment._of_outcome("weighted_mean", None, [(dict(co, level=None), s) for co, s in mapped])[1] is None
