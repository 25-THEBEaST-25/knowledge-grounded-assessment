"""What identifies a student does not go to the AI provider. The provider here is a fake that keeps every request, at the lowest
point SNAPTIX has: the client's own methods. So these tests see what would leave the server, whatever way it took."""
import io
import json
import re
import time
from types import SimpleNamespace

import pytest
from PIL import Image

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.schemas.handwritten import QuestionSpec
from backend.app.services import evaluation_service, ocr_service, pipeline_service, rag_service, text_evaluator
from backend.app.services.personal_data import without_identifiers
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.assessment_helpers import FakeOCR
from backend.tests.test_ai_proposals import evaluate
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)
from backend.tests.test_model_answers import aid, answer, approve, sid
from backend.tests.test_visual_workflow import Provider, drawn, ocr_of  # noqa: F401 (fixture)

WHO = {"name": "Asha K. Raghavan", "roll_no": "23CS041"}
KEEP = "Explain the TCP handshake. SYN, SYN-ACK, ACK. Newton's law of cooling, port 8080"


@pytest.mark.parametrize("text, left", [
    ("Asha Raghavan 23CS041\nThe client sends SYN", "[name removed] [roll number removed]\nThe client sends SYN"),
    ("RAGHAVAN, ASHA K\nSYN", "[name removed] K\nSYN"),
    ("Asha K. Raghavan  Roll: 41", "[name removed]  Roll: 41"),
    ("AshaRaghavan sends SYN", "[name removed] sends SYN"),
    ("Asha Raghavam and SYN", "[name removed] and SYN"),  # one letter read wrongly
    ("My name is Asha and the client sends SYN to the server", "My name is [name removed] and the client sends SYN to the server"),
    ("then ACK.\nAsha", "then ACK.\n[name removed]"),
    ("roll 23 CS 041", "roll [roll number removed]"),
    ("23-cs-O4l wrote this", "[roll number removed] wrote this"),  # O for 0 and l for 1
    ("Roll No. 41\nSYN", "Roll No. [roll number removed]\nSYN"),
    ("Seat No: C024417", "Seat No: [roll number removed]"),
    ("PRN: 72100345K", "PRN: [roll number removed]"),
    ("Enrollment number 0801CS211", "Enrollment number [roll number removed]"),
    ("Student Name: Somebody Else\nSYN", "Student Name: [name removed]\nSYN"),
    ("Name: Unknown Person Roll No: 7", "Name: [name removed] Roll No: [roll number removed]"),
    ("Name: Ashaa R", "Name: [name removed]"),
    ("write to asha.r@college.edu", "write to [e-mail address removed]"),
    ("Mobile: 98765 43210", "Mobile: [phone number removed]"),
    ("call +91 98765 43210 please", "call [phone number removed] please"),
    ("SYN\n9876543210\nACK", "SYN\n[phone number removed]\nACK"),
    ("PRN 2021001234\nSYN", "PRN [roll number removed]\nSYN"),
    ("USN 1MS21CS001 SYN", "USN [roll number removed] SYN"),
    ("Student Name: \u0938\u0941\u0928\u0940\u0924\u093e \u091c\u094b\u0936\u0940\nSYN", "Student Name: [name removed]\nSYN"),
])
def test_what_identifies_the_student_is_taken_out(text, left):
    cleaned = without_identifiers(text, **WHO, keep=KEEP)
    assert cleaned.text == left and cleaned.removed


RAHUL, VERMA = "\u0930\u093e\u0939\u0941\u0932", "\u0935\u0930\u094d\u092e\u093e"  # Devanagari: the vowel signs are no letters to Python
LIGHT = "\u092a\u094d\u0930\u0915\u093e\u0936"  # "Prakash", a name and the word for light
IN_A_LINE = f"{LIGHT} \u0938\u0940\u0927\u0940 \u0930\u0947\u0916\u093e \u092e\u0947\u0902 \u091a\u0932\u0924\u093e \u0939\u0948"  # light travels in a straight line


@pytest.mark.parametrize("name, text, left", [
    (f"{RAHUL} {VERMA}", f"{RAHUL} {VERMA}\nSYN", "[name removed]\nSYN"),
    (f"{RAHUL} {VERMA}", f"\u0928\u093e\u092e: {VERMA} {RAHUL}, SYN", "\u0928\u093e\u092e: [name removed], SYN"),
    (f"{RAHUL} {VERMA}", f"ACK\n{RAHUL}", "ACK\n[name removed]"),
    ("Jose\u0301 Nun\u0303ez", "Jose\u0301 Nun\u0303ez: SYN", "[name removed]: SYN"),  # accents written as signs of their own
    (f"{LIGHT} {VERMA}", IN_A_LINE, IN_A_LINE),  # without capitals nothing tells a name in a sentence from the word
])
def test_a_name_in_another_script_is_taken_out_too(name, text, left):
    assert without_identifiers(text, name=name, keep=KEEP).text == left


@pytest.mark.parametrize("text, who", [
    ("The client sends SYN to port 8080, then waits 41 ms.", WHO),
    ("23 packets, CS bit set, 041 octal", WHO),
    ("By Newton's law the rate falls.", {"name": "Isaac Newton", "roll_no": "1"}),  # a word of the question
    ("Will the packet arrive? Mark the first ACK as lost.", {"name": "Will Mark", "roll_no": "2"}),
    ("a ray of light", {"name": "Ray Light", "roll_no": "3"}),
    ("The value 42 is odd.", {"name": "P", "roll_no": "42"}),
    ("matrix 1 2 3 4 5 6", {"name": "P", "roll_no": "123456"}),
    ("Name: Host A\nPurpose: sends SYN", WHO),
    ("SELECT name, roll_no FROM student WHERE roll_no = 5;", WHO),
    ("a record has roll_no: 12 and seat_no: 3", WHO),
    ("PRN code 12 of the GPS satellite", WHO),
    ("pH 7.4, 9876543210 molecules", WHO),
    ("", WHO), ("\u0938\u094d\u092f\u0928 SYN", WHO),
])
def test_the_subject_matter_stays(text, who):
    assert without_identifiers(text, **who, keep=KEEP) == without_identifiers(text) and without_identifiers(text).text == text


@pytest.mark.parametrize("line", ["Name: x1", "Student name: Asha Rao", "Name: Asha Rao Roll No: 23CS041"])
def test_a_whole_document_of_labels_takes_no_longer_than_its_length(line):
    """Reference documents go through here too, and can have megabytes."""
    text = f"{line}\n" * (1_000_000 // len(line))
    start = time.perf_counter()
    without_identifiers(text)
    assert time.perf_counter() - start < 5  # it takes well under a second; with a count from the top for each line, over 10


def test_in_an_answer_about_e_mail_only_the_students_own_address_goes():
    text = "MAIL FROM: <bob@mail.test> RCPT TO: <asha@mail.test>"
    assert without_identifiers(text, **WHO, keep="A mail from alice@example.com").text == "MAIL FROM: <bob@mail.test> RCPT TO: <[e-mail address removed]>"


@pytest.mark.parametrize("text", ["roll no" + " " * 100_000 + "x", "a" * 100_000, "a@" * 50_000, "Asha " * 20_000, "Name: " * 20_000,
                                  "Name:" + " a" * 50_000, "2 3 C S " * 15_000, "A. K. " * 20_000, "phone" + "-1 " * 33_000, "roll no 1\n" * 10_000])
def test_a_text_made_to_be_slow_is_not(text):
    started = time.monotonic()
    without_identifiers(text, **WHO, keep=KEEP)
    assert time.monotonic() - started < 5


# ---------- what leaves the server ----------
class Client:
    """The provider's client. Every text it is given is in `sent`."""

    def __init__(self):
        self.sent, self.pictures = [], 0
        self.models = SimpleNamespace(generate_content=self.generate, embed_content=self.embed)

    def generate(self, model, contents, config=None):
        parts = [contents] if isinstance(contents, str) else [p.text or "" for p in contents]
        self.pictures += 0 if isinstance(contents, str) else sum(p.inline_data is not None for p in contents)
        self.sent += [*parts, str(config.system_instruction)]
        if "<faculty_rubric>" in parts[0]:
            return SimpleNamespace(text='{"score": 2, "confidence": 0.9, "feedback": "ok"}')
        said = re.search(r"<student_answer_data>\n(.*)\n</student_answer_data>", parts[0], re.S)[1]
        return SimpleNamespace(text=json.dumps({"criteria": [
            {"code": c, "status": "SATISFIED", "evidence": said, "rationale": "r", "confidence": 0.99, "source_refs": []}
            for c in re.findall(r'"code":\s*"(C\d+)"', parts[0])]}))

    def embed(self, model, contents):
        self.sent += contents
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0, float(len(t) % 7)]) for t in contents])


@pytest.fixture()
def provider(monkeypatch):
    fake = Client()
    monkeypatch.setattr(evaluation_service, "_client", fake)
    monkeypatch.setattr(text_evaluator, "_default_llm", lambda p: evaluation_service._call_gemini("m", str(p), rules=p.rules).text)
    return fake


def write(w, text, name="Asha K. Raghavan", roll_no="23CS041"):
    """Puts this text, by this student, in the place of Sam's answer to Q1a."""
    with new_session() as db:
        r = db.get(m.StudentResponse, m.uuid.UUID(answer(w)["id"]))
        r.text = text
        student = db.get(m.Student, db.get(m.Submission, r.submission_id).student_id)
        student.name, student.roll_no = name, roll_no
        db.commit()


HEADED = "The client sends SYN, the server SYN-ACK\nAsha Raghavan 23CS041 asha@college.edu\nand the client ACK."


def test_neither_the_evaluation_nor_the_search_sends_the_name_or_the_number(world, provider):
    from qdrant_client import QdrantClient
    rag_service.set_rag(rag_service.RAG(QdrantClient(":memory:"), rag_service.GeminiEmbedder(), "c"))
    try:
        assert approve(world).status_code == 200
        write(world, HEADED)
        assert evaluate(world, force="true").status_code == 202
    finally:
        rag_service.set_rag(None)
    everything = "\n".join(provider.sent)
    assert everything.count("[name removed]") >= 3  # the search, and two readings
    assert not re.search(r"asha|raghavan|23cs041|college\.edu", everything, re.I)
    r = answer(world)
    assert r["student_text"] == HEADED  # what is stored and shown is what the student wrote
    assert r["ai_marks"] == 4 and r["needs_review"] and "IDENTIFIER_REMOVED" in r["review_reasons"]
    assert "QUOTE_NOT_IN_ANSWER" not in r["review_reasons"]
    assert all(c["evidence"]["quote_in_answer"] for c in r["criteria"])  # also where the quote has the placeholder
    with new_session() as db:
        kinds = [t.input_ref["identifiers_removed"] for t in db.query(m.EvaluationTask) if (t.input_ref or {}).get("identifiers_removed")]
    assert kinds == [["e-mail address", "name", "roll number"]]


def test_nothing_around_the_answer_that_names_a_person_is_sent(world, provider):
    """File names, titles, accounts, and the contacts in the notes: none of it is needed to judge an answer."""
    from qdrant_client import QdrantClient
    notes = "Student name: Zoya Quill\nzoya.q@college.edu, Mobile: 98765 43210\nThe client sends SYN and the server SYN-ACK."
    rag_service.set_rag(rag_service.RAG(QdrantClient(":memory:"), rag_service.GeminiEmbedder(), "c"))
    try:
        up = world["alice"].post(f"/assessments/{aid(world)}/documents", data={"kind": "notes"},
                                 files={"file": ("Zoya_Quill_23CS077.txt", notes.encode())})
        assert up.status_code == 201, up.text
        write(world, "The client sends SYN, says Ziggy Stardust, ziggy@home.test")
        with new_session() as db:
            sub = db.get(m.Submission, m.uuid.UUID(sid(world)))
            sub.filename = "Raghavan_answer_sheet.png"
            db.get(m.User, world["ids"]["sam"]).name = "Ziggy Stardust"  # the account's name is not the one on the roster
            db.get(m.User, world["ids"]["alice"]).name = "Prof. Hathaway"
            db.get(m.Assessment, sub.assessment_id).title = "Hathaway's quiz"
            db.commit()
        assert approve(world).status_code == 200
        assert evaluate(world, force="true").status_code == 202
    finally:
        rag_service.set_rag(None)
    everything = "\n".join(provider.sent)
    assert "[S1] (" in everything and "(notes) " in everything  # the notes were found and given, by their kind
    assert "the server SYN-ACK" in everything
    assert not re.search(r"zoya|quill|23cs077|43210|college\.edu|ziggy|stardust|home\.test|raghavan|hathaway|alice", everything, re.I)


def test_notes_keep_an_address_that_the_question_is_about():
    text = "Mail goes from asha@a.test to ravi@b.test. Ask zoya@college.edu."
    assert without_identifiers(text, keep="What does ravi@b.test receive?").text == text
    assert "@" not in without_identifiers(text, keep="What does SMTP do?").text


def png_parts(data: bytes) -> set:
    kinds, at = set(), 8
    while at < len(data):
        size = int.from_bytes(data[at:at + 4], "big")
        kinds.add(data[at + 4:at + 8])
        at += size + 12
    return kinds


def photo() -> bytes:
    """A made-up picture with everything a phone writes into one."""
    exif = Image.Exif()
    exif[0x010F], exif[0x013B] = "PhoneMaker", "Asha Raghavan"  # maker, artist
    exif.get_ifd(0x8825).update({1: "N", 2: (1.0, 2.0, 3.0), 3: "E", 4: (4.0, 5.0, 6.0)})  # a place
    out = io.BytesIO()
    Image.new("RGB", (600, 800), "white").save(out, "JPEG", exif=exif, comment=b"Asha Raghavan")
    assert b"PhoneMaker" in out.getvalue() and b"Asha" in out.getvalue()
    return out.getvalue()


def test_a_picture_is_sent_without_what_the_phone_wrote_into_it(drawn, monkeypatch):
    monkeypatch.setattr("backend.tests.test_visual_workflow.sheet", photo)
    fake = Provider()
    drawn(fake, ocr_of(("Q1(a) SYN from client", 200, 240), ("Q1(b) It limits the data in flight", 600, 640)))
    sent = [p.inline_data.data for c in fake.with_pictures for p in c if p.inline_data]
    assert len(sent) == 2 and all(png_parts(data) == {b"IHDR", b"IDAT", b"IEND"} for data in sent)


def test_the_strip_the_older_route_sends_has_no_metadata_either():
    strip = ocr_service.crop_region(ocr_service.decode_image(photo()), [10, 10, 90, 60])
    assert png_parts(strip) == {b"IHDR", b"IDAT", b"IEND"}


def test_the_log_never_repeats_the_reply(provider, monkeypatch, caplog):
    provider.models.generate_content = lambda **_: SimpleNamespace(text='{"score": 1, "confidence": 0.5, "feedback": "Asha wrote SYN"}')
    with caplog.at_level("DEBUG"):
        evaluation_service.evaluate_answer("Q?", "SYN", "SYN", {"max_score": 4})
    assert "Asha wrote" not in caplog.text


def test_an_answer_without_them_is_sent_as_it_is_and_not_flagged(world, provider):
    write(world, "The client sends SYN.")
    evaluate(world, force="true")
    assert any("<student_answer_data>\nThe client sends SYN.\n<" in t for t in provider.sent)
    assert "IDENTIFIER_REMOVED" not in answer(world)["review_reasons"]


@pytest.mark.parametrize("line, pictures", [("Q1(a) SYN from client", 2), ("Q1(a) SYN from client Roll No: 23CS041", 0)])
def test_no_picture_is_sent_of_an_answer_with_a_number_in_it(drawn, line, pictures):
    fake = Provider()
    r = drawn(fake, ocr_of((line, 200, 240), ("Q1(b) It limits the data in flight", 600, 640)))
    assert len(fake.with_pictures) == pictures and "23CS041" not in str(fake.requests)
    assert ("IDENTIFIER_REMOVED" in r["review_reasons"]) == (pictures == 0)


# ---------- the older routes, which do not know who the student is ----------
def test_the_older_evaluation_takes_out_what_it_can_recognise(provider):
    evaluation_service.evaluate_answer("Q?", "Roll No: 23CS041\nSYN then ACK\n9876543210", "SYN", {"max_score": 4},
                                       ocr_confidence=0.4, image_bytes=b"a picture of all that")
    assert not re.search("23CS041|9876543210", "\n".join(provider.sent)) and "SYN then ACK" in provider.sent[0]
    assert provider.pictures == 0


def test_the_older_sheet_route_leaves_out_what_stands_above_the_first_number(provider, monkeypatch):
    ocr_service.set_ocr_backend(FakeOCR("Asha Raghavan, second year\nQ1. The client sends SYN\nQ2. It gives flow control"))
    png = io.BytesIO()
    Image.new("RGB", (4, 4), "white").save(png, "PNG")
    out = pipeline_service.evaluate_handwritten_image(png.getvalue(), [
        QuestionSpec(question_id=q, question="?", model_answer="SYN", rubric={"max_score": 4}) for q in ("Q1", "Q2")])
    assert provider.sent and "Raghavan" not in "\n".join(provider.sent) and "Raghavan" in out.extracted_text
    assert [r.student_answer for r in out.results] == ["The client sends SYN", "It gives flow control"]


def test_a_reply_that_is_no_json_is_not_repeated_in_the_error():
    with pytest.raises(RuntimeError, match="non-JSON output") as caught:
        evaluation_service._extract_json("Asha wrote that the client sends SYN")
    assert "Asha" not in str(caught.value)
