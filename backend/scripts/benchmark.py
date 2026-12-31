"""Measures how long the important pages take, and how many database queries each makes, with a made-up class.

Run from the repository root:
    python -m backend.scripts.benchmark                                  classes of 30 and 120 students
    python -m backend.scripts.benchmark --students 60 --questions 10 --json result.json
    python -m backend.scripts.benchmark --postgres-url postgresql+psycopg://...    an EMPTY database, emptied again at the end

What is real: the application behind a real web server on this computer, its database at the current schema, its files, every
step from the upload to the published result. What is faked: text recognition and Gemini (both answer at once, so reading
and evaluating are not measured), and there is no search index. There is no network and no browser either.

It never uses DATABASE_URL, STORAGE_DIR or any key of yours: the SQLite database and the files are in a temporary folder that
is deleted at the end, and a PostgreSQL database must be named here and hold nothing at all. The number of queries is the same
on every computer; the times are not. See docs/performance.md."""
import argparse
import io
import json
import logging
import os
import platform
import re
import statistics
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

FAKED = ("Faked: text recognition and Gemini (they answer at once), no search index. Not measured: reading handwriting, evaluating, "
         "a network, a browser.")
WARM_UP = 2  # requests before the measured ones
CROWD_REQUESTS = 40  # what each person of a crowd asks for


class Refused(Exception):
    """The database is not one this may write to."""


# ---------- stand-ins ----------
def _fake_llm(prompt) -> str:
    """Finds every criterion satisfied, and quotes the answer as the real prompt asks."""
    answer = re.search(r"<student_answer_data>\n(.*)\n</student_answer_data>", str(prompt), re.S)
    quote = " ".join((answer.group(1) if answer else "").split()[:4])
    return json.dumps({"criteria": [{"code": code, "status": "SATISFIED", "evidence": quote, "rationale": "Made up.", "confidence": 0.95,
                                     "source_refs": []} for code in re.findall(r'"code":\s*"(C\d+)"', str(prompt))]})


class _FakeOCR:
    def __init__(self, questions: int):
        self.lines = [f"Q{i} Protocol {i} sends a request and waits for the reply." for i in range(1, questions + 1)]

    def extract(self, _image: bytes):
        from backend.app.services.ocr_service import OCRLine, OCRResult
        return OCRResult(text="\n".join(self.lines), mean_confidence=0.97, engine="benchmark-fake",
                         lines=[OCRLine(text, 0.97, [40, 40 + 60 * i, 900, 80 + 60 * i]) for i, text in enumerate(self.lines)])


def _documents(questions: int) -> dict:
    numbers = range(1, questions + 1)
    return {"question_paper": "".join(f"Q{i} Explain protocol {i}. [4 marks]\n" for i in numbers),
            "model_answer": "".join(f"Q{i} The client of protocol {i} sends a request and waits for the reply.\n" for i in numbers),
            "rubric": "".join(f"Q{i}\n- Sends a request (2 marks)\n- Waits for the reply (2 marks)\n" for i in numbers)}


def _page(seed: int, size=(800, 600), noise: bool = False) -> bytes:
    """A picture no other sheet has. With noise: about as large as the photo of a page."""
    from PIL import Image
    img = Image.effect_noise(size, 60).convert("RGB") if noise else Image.new("RGB", size, "white")
    img.putpixel((seed % size[0], seed // size[0] % size[1]), (0, 0, 0))
    out = io.BytesIO()
    img.save(out, **({"format": "JPEG", "quality": 80} if noise else {"format": "PNG"}))
    return out.getvalue()


# ---------- a database and a server of its own ----------
_POSTGRES_OBJECTS = """select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname not in ('pg_catalog', 'information_schema') and n.nspname not like 'pg_toast%' and n.nspname not like 'pg_temp%'"""


def refuse_unless_empty(url: str) -> None:
    from sqlalchemy import create_engine, make_url, text
    if make_url(url).get_backend_name() != "postgresql":
        raise Refused("--postgres-url takes a PostgreSQL database. For SQLite leave it out: a temporary one is made.")
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.connect() as c:
            found = c.execute(text(_POSTGRES_OBJECTS)).scalar()
    finally:
        engine.dispose()
    if found:
        raise Refused(f"This database is not empty ({found} tables or other objects). Nothing was changed. Create one for the benchmark.")


@contextmanager
def _database(postgres_url: str | None, folder: Path):
    """The application's own engine on an empty database at the current schema revision."""
    from alembic import command
    from alembic.config import Config

    from backend.app.db import models as m
    from backend.app.db import session as db_session
    from backend.app.project_env import PROJECT_ROOT

    if postgres_url:
        refuse_unless_empty(postgres_url)
    os.environ["DATABASE_URL"] = postgres_url or f"sqlite:///{folder / 'benchmark.db'}"
    os.environ["STORAGE_DIR"] = str(folder / "storage")
    db_session._engine = None  # made anew from DATABASE_URL, exactly as in a running installation
    engine = db_session.get_engine()
    try:
        cfg = Config(str(PROJECT_ROOT / "backend" / "alembic.ini"))
        cfg.set_main_option("script_location", str(PROJECT_ROOT / "backend" / "alembic"))
        cfg.set_main_option("path_separator", "os")
        command.upgrade(cfg, "head")
        yield engine
    finally:
        if postgres_url:  # it was empty before: leave it empty
            from sqlalchemy import text
            ours = ", ".join(f'"{name}"' for name in [*m.Base.metadata.tables, "alembic_version"])
            with engine.begin() as c:
                c.execute(text(f"drop table if exists {ours} cascade"))
        engine.dispose()
        db_session._engine = None


@contextmanager
def _server():
    import uvicorn

    from backend.app.main import app
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="critical"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise RuntimeError("the web server did not start")
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(15)


class _Queries:
    """Counts what the application sends to the database."""

    def __init__(self, engine):
        from sqlalchemy import event
        self.n, self._lock = 0, threading.Lock()
        event.listen(engine, "before_cursor_execute", self._seen)

    def _seen(self, *_):
        with self._lock:
            self.n += 1


class _User:
    """A signed-in account. The session is made directly: signing in is not measured."""

    def __init__(self, base: str, role: str, roll_no: str | None = None):
        import httpx

        from backend.app.api import accounts
        from backend.app.db import models as m
        from backend.app.db.session import new_session
        from backend.app.services import sessions
        with new_session() as db:
            user = m.User(email=f"{uuid.uuid4().hex[:12]}@example.test", name=f"Made-up {role}", role=role, is_active=True)
            db.add(user)
            db.flush()
            if roll_no:
                db.query(m.Student).filter_by(roll_key=m.roll_key(roll_no)).one().user_id = user.id
            token = sessions.create(db, user)
            db.commit()
        self.base = base
        self.headers = {"Cookie": f"{accounts.cookie_name()}={token}", "X-CSRF-Token": sessions.csrf_token(token)}
        self.http = httpx.Client(base_url=base, headers=self.headers, timeout=120, trust_env=False)

    def send(self, method: str, url: str, **kw):
        r = self.http.request(method, url, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {url}: {r.status_code} {r.text[:300]}")
        return r


# ---------- the class ----------
def _roll(i: int) -> str:
    return f"BENCH{i:04}"


def _fill(who: _User, students: int, questions: int, assessments: int) -> dict:
    """The class through the application's own routes, as faculty would: nothing is written past its rules."""
    made = []
    for number in range(assessments):
        a = who.send("POST", "/assessments", json={"subject_code": "BENCH", "subject_name": "Made-up course", "title": f"Test {number + 1}"}).json()["id"]
        for kind, text in _documents(questions).items():
            who.send("POST", f"/assessments/{a}/documents", data={"kind": kind}, files={"file": (f"{kind}.txt", text.encode())})
        who.send("POST", f"/assessments/{a}/approve")
        for start in range(0, students, 500):
            who.send("POST", f"/assessments/{a}/students", json={"students": [
                {"roll_no": _roll(i), "name": f"Student {i}"} for i in range(start, min(students, start + 500))]})
        who.send("PATCH", f"/assessments/{a}/student-access", json={"questions_visible": True, "instructions": "Answer all questions."})
        sheets = []
        for i in range(students):
            sheet = who.send("POST", f"/assessments/{a}/submissions", data={"roll_no": _roll(i)},
                             files={"file": ("sheet.png", _page(number * students + i))}).json()["submission_id"]
            who.send("POST", f"/submissions/{sheet}/process", params={"sync": True})
            who.send("POST", f"/submissions/{sheet}/confirm-ocr")
            who.send("POST", f"/submissions/{sheet}/evaluate", params={"sync": True})
            for q, answer in enumerate(who.send("GET", f"/submissions/{sheet}").json()["responses"]):
                if answer["ai_marks"] is None:
                    raise RuntimeError(f"the stand-in for Gemini was refused: {answer['review_reasons']}")
                marks = (i + q + number) % 5
                who.send("POST", f"/responses/{answer['id']}/review", json={"action": "ACCEPT"} if marks == answer["ai_marks"] else
                         {"action": "MODIFY", "final_marks": marks, "comment": "Made up."})
            who.send("POST", f"/submissions/{sheet}/publish")
            sheets.append(sheet)
        made.append({"id": a, "sheets": sheets})
    subject = who.send("GET", "/course-plans").json()["subjects_without_plan"][0]["id"]
    plan = who.send("POST", "/course-plans", json={"subject_id": subject}).json()["id"]
    programme = who.send("POST", "/programmes", json={"institution": "Made-up college", "department": "CS", "name": "B.E."}).json()["id"]
    who.send("PATCH", f"/course-plans/{plan}/programme", json={"programme_id": programme})
    who.send("PATCH", f"/course-plans/{plan}/method", json={"method": "weighted_mean"})
    who.send("PATCH", f"/course-plans/{plan}/rule", json={"target_percent": 50, "level1_percent": 40, "level2_percent": 60, "level3_percent": 80})
    for i in (1, 2):
        who.send("POST", f"/course-plans/{plan}/outcomes", json={"code": f"CO{i}", "description": "Made up"})
        view = who.send("POST", f"/course-plans/{plan}/programme-outcomes", json={"kind": "PO", "code": f"PO{i}", "description": "Made up"}).json()
    outcomes = [o["id"] for o in view["outcomes"]]
    for co in outcomes:
        for po in view["programme_outcomes"]:
            who.send("PATCH", f"/course-plans/{plan}/mappings", json={"course_outcome_id": co, "programme_outcome_id": po["id"], "strength": 2})
    for a in who.send("GET", f"/course-plans/{plan}/questions").json()["assessments"]:
        for i, q in enumerate(a["questions"]):
            who.send("PATCH", f"/course-plans/{plan}/questions/{q['id']}", json={"course_outcome_id": outcomes[i % 2]})
    return {"assessments": made, "plan": plan, "programme": programme}


def _reads(world: dict) -> list:
    """(name, who asks, address)"""
    a, plan = world["assessments"][0], f"/course-plans/{world['plan']}"
    return [
        ("Assessments of a teacher", "faculty", "/assessments"),
        ("Assessment page", "faculty", f"/assessments/{a['id']}"),
        ("Submission list and queue", "faculty", f"/assessments/{a['id']}/dashboard"),
        ("Review page of one sheet", "faculty", f"/submissions/{a['sheets'][0]}"),
        ("Roster", "faculty", f"/assessments/{a['id']}/students"),
        ("Audit log (200 rows)", "faculty", f"/assessments/{a['id']}/audit"),
        ("Distribution, one assessment", "faculty", f"/assessments/{a['id']}/distribution"),
        ("Faculty overview", "faculty", "/faculty/overview"),
        ("Course comparison", "faculty", "/faculty/course-comparison"),
        ("Course plan", "faculty", plan),
        ("Course plan: questions", "faculty", f"{plan}/questions"),
        ("Course plan: attainment", "faculty", f"{plan}/attainment"),
        ("Course plan: PO attainment", "faculty", f"{plan}/programme-attainment"),
        ("Course plan: distribution", "faculty", f"{plan}/distribution"),
        ("Course plan: students (50)", "faculty", f"{plan}/students"),
        ("Programme attainment", "faculty", f"/programmes/{world['programme']}/attainment"),
        ("CSV: CO attainment", "faculty", f"{plan}/export/co-attainment"),
        ("CSV: PO attainment", "faculty", f"{plan}/export/po-attainment"),
        ("CSV: students", "faculty", f"{plan}/export/student-performance"),
        ("Student: assessments", "student", "/students/me/assessments"),
        ("Student: one assessment", "student", f"/students/me/assessments/{a['id']}"),
        ("Student: results", "student", "/students/me/results"),
        ("Student: progress", "student", "/students/me/progress"),
        ("Student: notices", "student", "/students/me/notices"),
    ]


def _figures(seconds: list) -> dict:
    ordered = sorted(seconds)
    return {"requests": len(ordered), "median_ms": round(statistics.median(ordered) * 1000, 1),
            "p95_ms": round(ordered[max(0, -(-95 * len(ordered) // 100) - 1)] * 1000, 1)}  # nearest rank


def _measure_read(user: _User, url: str, queries: _Queries, repeat: int) -> dict:
    for _ in range(WARM_UP):
        user.send("GET", url)
    seconds, counts = [], set()
    for _ in range(repeat):
        before, started = queries.n, time.perf_counter()
        r = user.send("GET", url)
        seconds.append(time.perf_counter() - started)
        counts.add(queries.n - before)
    return {"queries": max(counts), "kilobytes": round(len(r.content) / 1024, 1), **_figures(seconds)}


def _measure_uploads(who: _User, assessment: str, uploads: int, at_once: int) -> dict:
    """New students' sheets into one assessment, one after the other and then several at once."""
    files = [_page(i, (1600, 2200), noise=True) for i in range(2 * uploads)]

    def send(i: int) -> float:
        started = time.perf_counter()
        who.send("POST", f"/assessments/{assessment}/submissions", data={"roll_no": f"UPLOAD{i:04}"}, files={"file": ("page.jpg", files[i])})
        return time.perf_counter() - started
    out = {"file_kilobytes": round(statistics.mean(map(len, files)) / 1024)}
    for name, workers, numbers in (("one_at_a_time", 1, range(uploads)), ("at_once", at_once, range(uploads, 2 * uploads))):
        started = time.perf_counter()
        with ThreadPoolExecutor(workers) as pool:
            seconds = list(pool.map(send, numbers))
        out[name] = {"workers": workers, "per_second": round(uploads / (time.perf_counter() - started), 1), **_figures(seconds)}
    return out


def _measure_crowd(base: str, world: dict, people: int, each: int) -> dict:
    """Many signed-in people at the same moment, without a pause between their requests: students read their own pages, one in ten
    is a teacher's window. Real people wait and read, so `people` here load the server like many more of them."""
    reads = _reads(world)
    pages = {role: [url for _, who, url in reads if who == role] for role in ("student", "faculty")}
    students = len(world["assessments"][0]["sheets"])
    # A student has one account, so a class smaller than the crowd is in it more than once, as with a second window.
    accounts = [_User(base, "student", _roll(i)) for i in range(1, min(people, students))] or [world["student"]]
    crowd = [("faculty", world["faculty"]) if i % 10 == 9 else ("student", accounts[i % len(accounts)]) for i in range(people)]

    def visit(person) -> list:
        (role, user), seconds = person, []
        for n in range(each):
            started = time.perf_counter()
            user.send("GET", pages[role][n % len(pages[role])])  # raises for every answer that is not a success
            seconds.append(time.perf_counter() - started)
        return seconds
    started = time.perf_counter()
    with ThreadPoolExecutor(people) as pool:
        seconds = [s for one in pool.map(visit, crowd) for s in one]
    took = time.perf_counter() - started
    for user in accounts:
        if user is not world["student"]:
            user.http.close()
    return {"people": people, "per_second": round(len(seconds) / took, 1), **_figures(seconds)}


def measure(students: int, questions: int, assessments: int, *, repeat: int, uploads: int, at_once: int, people: list | None = None,
            postgres_url: str | None = None) -> dict:
    from backend.app.services import ocr_service, rag_service, text_evaluator
    with tempfile.TemporaryDirectory(prefix="snaptix-benchmark-") as folder, _database(postgres_url, Path(folder)) as engine:
        kept = text_evaluator._default_llm, ocr_service.get_ocr_backend()
        text_evaluator._default_llm = _fake_llm
        ocr_service.set_ocr_backend(_FakeOCR(questions))
        rag_service.set_rag(None)
        try:
            with _server() as base:
                faculty = _User(base, "faculty")
                started = time.perf_counter()
                world = _fill(faculty, students, questions, assessments)
                filled = time.perf_counter() - started
                users = {"faculty": faculty, "student": _User(base, "student", _roll(0))}
                queries = _Queries(engine)
                reads = {name: _measure_read(users[who], url, queries, repeat) for name, who, url in _reads(world)}
                out = {"students": students, "questions": questions, "assessments": assessments, "database": engine.dialect.name,
                       "fill_seconds": round(filled, 1), "reads": reads}
                if uploads:
                    out["uploads"] = _measure_uploads(faculty, world["assessments"][0]["id"], uploads, at_once)
                if people:
                    out["crowds"] = [_measure_crowd(base, {**world, **users}, n, CROWD_REQUESTS) for n in people]
                for user in users.values():
                    user.http.close()
                return out
        finally:
            text_evaluator._default_llm = kept[0]
            ocr_service.set_ocr_backend(kept[1])


def show(runs: list) -> None:
    head = "".join(f" | {r['students']:>5} students: queries  median     p95" for r in runs)
    print(f"\n{'':30}{head}")
    for name in runs[0]["reads"]:
        row = "".join(f" | {x['queries']:>23} {x['median_ms']:>7.1f} {x['p95_ms']:>7.1f}" for x in (r["reads"][name] for r in runs))
        grows = runs[-1]["reads"][name]["queries"] > runs[0]["reads"][name]["queries"]
        print(f"{name:30}{row}{'   <- queries grow' if grows else ''}")
    print("Times in milliseconds.")
    for r in runs:
        if "uploads" in r:
            one, many = r["uploads"]["one_at_a_time"], r["uploads"]["at_once"]
            print(f"Uploads of {r['uploads']['file_kilobytes']} KB into one assessment ({r['students']} students): one at a time median {one['median_ms']} ms, "
                  f"p95 {one['p95_ms']} ms; {many['workers']} at once median {many['median_ms']} ms, p95 {many['p95_ms']} ms, "
                  f"{many['per_second']} a second")
        for crowd in r.get("crowds", []):
            print(f"{crowd['people']:>3} people reading at once ({r['students']} students): median {crowd['median_ms']} ms, p95 {crowd['p95_ms']} ms, "
                  f"{crowd['per_second']} requests a second, none refused")


def _own_environment() -> None:
    """Before the application is imported: nothing of this installation's settings, database, files or keys is used."""
    for name in ("DATABASE_URL", "STORAGE_DIR", "GEMINI_API_KEY", "QDRANT_URL", "QDRANT_API_KEY", "CLAMAV_ADDRESS", "SMTP_HOST"):
        os.environ.pop(name, None)
    os.environ.update(SNAPTIX_SKIP_DOTENV="1", HEAVY_REQUESTS_PER_HOUR="1000000", VISUAL_EVALUATION_ENABLED="false")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Measures the important pages with a made-up class, on a database of its own.")
    parser.add_argument("--students", type=int, nargs="+", default=[30, 120], help="one or more class sizes (default 30 120)")
    parser.add_argument("--questions", type=int, default=5)
    parser.add_argument("--assessments", type=int, default=3)
    parser.add_argument("--repeat", type=int, default=30, help="measured requests for each page (default 30)")
    parser.add_argument("--uploads", type=int, default=20, help="uploads measured one at a time, and again at once; 0: none")
    parser.add_argument("--at-once", type=int, default=5)
    parser.add_argument("--people", type=int, nargs="*", default=[], help="also: so many people reading at the same moment, for example 10 50")
    parser.add_argument("--postgres-url", help="an EMPTY PostgreSQL database; without it a temporary SQLite one")
    parser.add_argument("--json", type=Path, help="also write the figures to this file")
    args = parser.parse_args(argv)
    if min(*args.students, *args.people, args.questions, args.assessments, args.repeat, args.at_once) < 1 or args.uploads < 0:
        parser.error("sizes must be at least 1")
    _own_environment()
    logging.basicConfig(level=logging.ERROR)
    print(FAKED, flush=True)
    runs = []
    try:
        for students in args.students:
            print(f"Making {args.assessments} assessments of {args.questions} questions with {students} students...", flush=True)
            runs.append(measure(students, args.questions, args.assessments, repeat=args.repeat, uploads=args.uploads, at_once=args.at_once, people=args.people,
                                postgres_url=args.postgres_url))
            print(f"  filled in {runs[-1]['fill_seconds']} s", flush=True)
    except Refused as exc:
        print(f"error: {exc}")
        return 2
    show(runs)
    if args.json:
        args.json.write_text(json.dumps({"faked": FAKED, "python": sys.version.split()[0], "system": platform.platform(),
                                         "processor": platform.processor(), "load_average": list(os.getloadavg()) if hasattr(os, "getloadavg") else None,
                                         "runs": runs}, indent=2) + "\n")
        print(f"Written to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
