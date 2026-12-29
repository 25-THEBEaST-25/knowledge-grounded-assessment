"""Reports of a course plan as CSV: CO attainment, PO and PSO attainment, and the performance of its students.

A report leaves SNAPTIX, so it says by itself what it is: the rule, the method, how many results it is from, when it was
made and what is missing. Assessment weights and target levels have tables of their own below, only when faculty entered
some: without them a file is as it always was. A figure that does not exist is an empty cell beside a status, never 0.

Texts in it were typed by people, students included, and are opened in a spreadsheet program: one that would be run as a
formula gets an apostrophe in front (_text). A program set to another separator splits a text in the middle, for it starts
with a comma there: so does the part after every ";", tab and line break."""
import csv
import io
import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from urllib.parse import quote

from sqlalchemy.orm import Session

from backend.app.db import models as m
from backend.app.services import attainment, audit, class_results, course_plans, programme_attainment
from backend.app.services.programme_attainment import Calculated

REPORTS = {"co-attainment": "CO attainment", "po-attainment": "PO and PSO attainment", "student-performance": "Student performance"}
METHODS = {
    "weighted_mean": "Weighted mean: sum of (CO level x strength) / sum of strengths",
    "scaled_strength": "Scaled strength: sum of (CO level x strength) / (3 x number of COs used)"}
STATUS = {
    "calculated": "Calculated", "rule_not_set": "Attainment rule not set", "no_questions": "No question is mapped to it", "no_data": "No data",
    "method_not_chosen": "Method not chosen", "not_mapped": "No CO is mapped to it", "weights_incomplete": "Assessment weights incomplete"}
_FORMULA = "=+-@\t\r＝＋－＠"
BOM = "\ufeff"  # Excel reads the file as UTF-8 only with it


_LATER_CELL = re.compile(rf"([;\t\r\n]\s*)(?=[{re.escape(_FORMULA)}])")


def _text(value: str) -> str:
    start = len(value) - len(value.lstrip())
    guarded = value[:start] + _LATER_CELL.sub(r"\1'", value[start:])
    return f"'{guarded}" if value[:1] in ("\t", "\r", "\n") or value[start:start + 1] in tuple(_FORMULA) else guarded


def _number(value: float) -> str:
    """As it was entered: ":g" would show 66.66667 as 66.6667."""
    return f"{value:.10f}".rstrip("0").rstrip(".")


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return value if isinstance(value, (int, float)) else _text(str(value))


def _write(rows: List[list]) -> bytes:
    out = io.StringIO()
    csv.writer(out, quoting=csv.QUOTE_NONNUMERIC, lineterminator="\r\n").writerows([_cell(v) for v in row] for row in rows)
    return (BOM + out.getvalue()).encode("utf-8")


def filename(report: str, plan: m.CoursePlan, subject: m.Subject) -> str:
    return "-".join([report, subject.code, *(part for part in (plan.academic_year, plan.semester) if part)]) + ".csv"


def content_disposition(name: str) -> str:
    """Plain ASCII for old programs, and the name itself (RFC 6266). Neither can end the header or name a folder."""
    plain = re.sub(r"[^A-Za-z0-9._-]+", "-", name)
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name.replace('/', '-'), safe='')}"


def export(db: Session, plan: m.CoursePlan, report: str, actor: audit.Actor, now: datetime) -> Tuple[str, bytes]:
    """The file, recorded in the audit log: that it was made and how large it is, not who is in it. The caller commits."""
    subject = db.get(m.Subject, plan.subject_id)
    calculated = attainment.calculate(db, plan)
    of_cos = calculated[0]
    body, size = {"co-attainment": _co, "po-attainment": _po, "student-performance": _students}[report](db, plan, calculated)
    rows = [*_head(db, plan, subject, report, of_cos, now), [], *body]
    audit.log(db, actor, "course_plan.exported", "course_plan", plan.id, {"report": report, "results": of_cos["results"], **size})
    return filename(report, plan, subject), _write(rows)


def _head(db: Session, plan: m.CoursePlan, subject: m.Subject, report: str, of_cos: Dict, now: datetime) -> List[list]:
    programme = plan.programme_id and db.get(m.Programme, plan.programme_id)
    rule = of_cos["rule"]
    return [
        ["Report", REPORTS[report]],
        ["Course", f"{subject.code} {subject.name}"],
        ["Academic year", plan.academic_year or "Not entered"], ["Semester", plan.semester or "Not entered"],
        ["Programme", ", ".join((programme.name, programme.department, programme.institution)) if programme else "Not entered"],
        ["Attainment rule", "Not set" if rule is None else (
            f"Target {_number(rule['target_percent'])}% of a CO's marks; level 1 from {_number(rule['level1_percent'])}%, level 2 from "
            f"{_number(rule['level2_percent'])}%, level 3 from {_number(rule['level3_percent'])}% of the students")],
        ["Assessment weights", _weights(of_cos)],
        ["PO/PSO method", METHODS.get(plan.po_method, "Not chosen")],
        ["Target level of COs", _target(plan.co_target_level)], ["Target level of POs and PSOs", _target(plan.po_target_level)],
        ["Covers", "Direct attainment from published results of assessments. No surveys or other indirect measures."],
        ["Published results", of_cos["results"]],
        ["Made at", now.strftime("%Y-%m-%d %H:%M UTC")],
        *(["Missing", line] for line in missing(db, plan, of_cos) or ["Nothing"]),
    ]


def _target(level: Optional[float]) -> str:
    return "Not entered" if level is None else f"{_number(level)} of {course_plans.MAX_LEVEL}"


def _weights(of_cos: Dict) -> str:
    if of_cos["weighting"]["status"] == "none":
        return "None entered: the marks of all assessments count together"
    entered = "; ".join(f"{a['title']}: {_number(a['weight'])}" for a in of_cos["assessments"] if a["weight"] is not None)
    return entered + ("" if of_cos["weighting"]["status"] == "complete" else " (incomplete)")


def missing(db: Session, plan: m.CoursePlan, of_cos: Dict) -> List[str]:
    """What is not in the figures, a line for each."""
    lines = []
    waiting = class_results.unpublished_sheets(db, course_plans.covered(plan))
    if waiting:
        lines.append(f"Answer sheets without a published result, not counted: {waiting}")
    absent = class_results.without_sheet(db, course_plans.covered(plan))
    if absent:
        lines.append(f"Students on the roster of an assessment without an answer sheet in it, not counted: {absent}")
    if of_cos["weighting"]["without"]:
        lines.append(f"No CO has a level until these assessments have a weight too: {', '.join(a['title'] for a in of_cos['weighting']['without'])}")
    lines += [f"{o['code']}: {STATUS[o['status']]}" for o in of_cos["outcomes"] if o["status"] != "calculated"]
    lines += [f"{o['code']}: assessments left out of the weighted mean, without a level: {', '.join(o['weighted']['left_out'])}"
              for o in of_cos["outcomes"] if o["status"] == "calculated" and o["weighted"] and o["weighted"]["left_out"]]
    # With weights, students are left out of an assessment and not of the plan.
    counted = ([(f"{a['title']}, {o['code']}", o) for a in of_cos["assessments"] for o in a["outcomes"]] if of_cos["weighting"]["status"] != "none"
               else [(o["code"], o) for o in of_cos["outcomes"]])
    lines += [f"{where}: students left out because nobody decided one of their marks: {o['undecided']}" for where, o in counted if o["undecided"]]
    lines += [f"{where}: students left out because their questions have no maximum marks: {o['no_maximum']}" for where, o in counted if o["no_maximum"]]
    lines += [f"{a['title']}: questions mapped to no CO: {', '.join(q['question'] for q in a['unmapped_questions'])}"
              for a in of_cos["assessments"] if a["unmapped_questions"]]
    lines += [f"Assessment of another term, not counted: {a['title']} ({', '.join(p for p in (a['academic_year'], a['semester']) if p) or 'no term'})"
              for a in course_plans.left_out(db, plan)]
    return lines


def _against_target(outcomes: List[Dict], figure: str, target: Optional[float]) -> List[list]:
    """Nothing without a target: no gap, no judgement."""
    if target is None:
        return []
    return [[], ["Outcome", "Attainment (0-3)", "Target level", "Gap (target - attainment)", "Target level reached"],
            *([o["code"], o[figure], target, o["gap"], "No figure" if o["met"] is None else o["met"]] for o in outcomes)]


def _weighted_means(outcomes: List[Dict]) -> List[list]:
    weighted = [o for o in outcomes if o["weighted"]]
    if not weighted:
        return []
    return [[], ["CO", "Assessment", "CO status in it", "CO level in it", "Weight", "Level x weight"],
            *([o["code"], a["title"], STATUS[a["status"]], a["level"], a["weight"], a["product"]] for o in weighted for a in o["weighted"]["assessments"]),
            [], ["CO", "Sum of level x weight", "Divided by (sum of weights used)", "Level (0-3)", "Assessments left out (no level)"],
            *([o["code"], o["weighted"]["total"], o["weighted"]["divisor"], o["level"], ", ".join(o["weighted"]["left_out"])] for o in weighted)]


def _co(_db: Session, plan: m.CoursePlan, calculated: Calculated) -> Tuple[List[list], Dict]:
    of_cos = calculated[0]

    def lines(scope: str, outcomes: List[Dict]) -> List[list]:
        return [[scope, o["code"], descriptions[o["id"]], STATUS[o["status"]], o["level"], o["reached"], o["students"], o["share_percent"],
                 o["questions"], o["undecided"]] for o in outcomes]
    descriptions = {o["id"]: o["description"] for o in of_cos["outcomes"]}
    rows = lines("Whole plan", of_cos["outcomes"])
    for a in of_cos["assessments"]:
        rows += lines(a["title"], a["outcomes"])
    return [["Scope", "CO", "Description", "Status", "Level (0-3)", "Students at the target", "Students counted", "Share %", "Questions",
             "Students left out"], *rows, *_weighted_means(of_cos["outcomes"]), *_against_target(of_cos["outcomes"], "level", plan.co_target_level)], {}


def _po(db: Session, plan: m.CoursePlan, calculated: Calculated) -> Tuple[List[list], Dict]:
    outcomes = programme_attainment.of_plan(db, plan, calculated)["outcomes"]
    return [
        ["Kind", "Code", "Description", "Status", "Attainment (0-3)", "Sum of level x strength", "Divided by", "COs used", "COs left out (no level)"],
        *([o["kind"], o["code"], o["description"], STATUS[o["status"]], o["value"], o["total"], o["divisor"], o["used"], ", ".join(o["left_out"])]
          for o in outcomes),
        [], ["PO/PSO", "CO", "CO status", "CO level", "Strength", "Level x strength"],
        *([o["code"], c["code"], STATUS[c["status"]], c["level"], c["strength"], c["contribution"]] for o in outcomes for c in o["contributions"]),
        *_against_target(outcomes, "value", plan.po_target_level),
    ], {}


def _students(db: Session, plan: m.CoursePlan, _calculated: Calculated) -> Tuple[List[list], Dict]:
    of_class = class_results.students(db, plan)
    says = {True: "Reached", False: "Not reached", None: "No data" if of_class["rule_set"] else "Rule not set"}
    return [
        ["Roll number", "Name", "Published results", "Marks", "Maximum", "Percent",
         *(f"{o['code']} {what}" for o in of_class["outcomes"] for what in ("%", "target"))],
        *([s["roll_no"], s["name"], s["results"], s["marks"], s["max_marks"], s["percent"],
           *(v for o in s["outcomes"] for v in (o["percent"], "Marks not decided" if o["undecided"] else says[o["reached"]] if o["percent"] is not None else "No data"))]
          for s in of_class["students"]),
    ], {"students": len(of_class["students"])}


def export_programme(db: Session, programme: m.Programme, academic_year: Optional[str], semester: Optional[str], actor: audit.Actor,
                     now: datetime) -> Tuple[str, bytes]:
    """PO and PSO attainment over the caller's own plans of a programme, with every course that went in or was left out."""
    of = programme_attainment.of_programme(db, programme, academic_year, semester)

    def term(course: Dict) -> str:
        return ", ".join(p for p in (course["academic_year"], course["semester"]) if p) or "No term"
    status = {**STATUS, "mixed_methods": "Not averaged: the courses use different methods"}
    rows = [
        ["Report", "PO and PSO attainment of a programme"],
        ["Programme", ", ".join((programme.name, programme.department, programme.institution))],
        ["Academic year", (academic_year or "").strip() or "All"], ["Semester", (semester or "").strip() or "All"],
        ["PO/PSO method", "; ".join(METHODS[x] for x in of["methods"]) or "No figure yet"],
        ["Covers", "The course plans of the faculty member who made this file. Direct attainment from published results. No surveys or other "
                   "indirect measures. Every course with a figure counts the same."],
        ["Made at", now.strftime("%Y-%m-%d %H:%M UTC")], [],
        ["Course", "Term", "Published results", "Method", "Attainment rule"],
        *([f"{c['subject']['code']} {c['subject']['name']}", term(c), c["results"], METHODS.get(c["method"], "Not chosen"),
           ("Set" if c["rule_set"] else "Not set") + ("" if c["weighting"] == "none" else ", with assessment weights")] for c in of["courses"]), [],
        ["Kind", "Code", "Status", "Mean attainment (0-3)", "Courses used", "Courses left out", "Descriptions differ between courses"],
        *([o["kind"], o["code"], status[o["status"]], o["mean"], o["used"], o["left_out"], o["descriptions_differ"]] for o in of["outcomes"]), [],
        ["Code", "Course", "Term", "Description in the course", "Status", "Attainment (0-3)", "COs left out (no level)"],
        *([o["code"], c["subject"]["code"], term(c), c["description"], STATUS[c["status"]], c["value"], ", ".join(c["left_out"])]
          for o in of["outcomes"] for c in o["courses"])]
    audit.log(db, actor, "programme.exported", "programme", programme.id, {"courses": len(of["courses"]), "outcomes": len(of["outcomes"])})
    return "-".join(["programme-attainment", programme.name, *(p.strip() for p in (academic_year, semester) if p and p.strip())]) + ".csv", _write(rows)
