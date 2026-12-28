"""Drawings in the evaluation workflow: when pictures of an answer are judged, what is stored and shown, and that nothing is
sent unless it is switched on. The evaluator itself is tested in test_visual_evaluator.

Runs on SQLite, and on PostgreSQL when SNAPTIX_TEST_POSTGRES_URL is set. The world is that of test_assessment_access; the AI
provider is a fake that is given the real request."""
import io
import json
import re
import uuid
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from backend.app.db import models as m
from backend.app.db.session import new_session
from backend.app.services import evaluation_service, storage, submission_service
from backend.app.services.ocr_service import OCRLine, OCRResult
from backend.tests.account_helpers import client, db_engine, fast_hashing  # noqa: F401 (fixtures)
from backend.tests.test_ai_proposals import evaluate, review
from backend.tests.test_assessment_access import world  # noqa: F401 (fixture)
from backend.tests.test_model_answers import answer, approve, edit, publish, sid

W, H = 600, 800
GREEN, RED, BLUE = (0, 160, 0), (200, 0, 0), (0, 0, 200)


def sheet() -> bytes:
    """The student's name block (red), a drawing for Q1(a) (green), and the answer to Q1(b) (blue)."""
    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([50, 20, 550, 80], fill=RED)
    draw.rectangle([100, 260, 500, 500], fill=GREEN)
    draw.rectangle([100, 650, 500, 700], fill=BLUE)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def ocr_of(*lines):
    found = [OCRLine(text, 0.97, [60, top, 540, bottom]) for text, top, bottom in lines]
    return lambda _img: OCRResult(text="\n".join(x.text for x in found), lines=found, mean_confidence=0.97, engine="fake")


WITH_TEXT = ocr_of(("Q1(a) SYN from client", 200, 240), ("Q1(b) It limits the data in flight", 600, 640))
ONLY_DRAWN = ocr_of(("Q1(a)", 200, 240), ("Q1(b) It limits the data in flight", 600, 640))


class Provider:
    """Stands in for evaluation_service._call_gemini and keeps every request."""

    def __init__(self, *statuses, error=None):
        self.statuses, self.requests, self.error = statuses or ({},), [], error

    @property
    def with_pictures(self):
        return [c for c in self.requests if not isinstance(c, str)]

    def __call__(self, _model, contents):
        self.requests.append(contents)
        prompt = contents if isinstance(contents, str) else contents[0].text
        seen = not isinstance(contents, str)
        if seen and self.error:
            raise self.error
        given = self.statuses[(len(self.with_pictures) - 1) % len(self.statuses)] if seen else {}
        codes = re.findall(r'"code":\s*"(C\d+)"', prompt)
        words = "" if seen else re.search(r"<student_answer_data>\n(.*)\n</student_answer_data>", prompt, re.S).group(1)[:10]
        return SimpleNamespace(text=json.dumps({"criteria": [
            {"code": c, "status": given.get(c, "SATISFIED"), "evidence": "page 1: an arrow labelled SYN" if seen else words,
             "ocr_quote": "SYN" if seen and c == "C1" else "", "rationale": "r", "confidence": 0.95, "source_refs": []}
            for c in codes]}))


@pytest.fixture()
def drawn(world, monkeypatch):
    """Q1a asks for a drawing and Sam's sheet has one. Returns run(provider, ocr) -> the answer afterwards."""
    from backend.app.services import text_evaluator, visual_evaluator
    monkeypatch.setenv("VISUAL_EVALUATION_ENABLED", "true")
    monkeypatch.setattr(text_evaluator, "_default_llm",  # the world's fake: put the real way to the provider back
                        lambda prompt: evaluation_service._call_gemini("m", prompt).text)
    assert visual_evaluator._default_llm  # untouched: it asks policy, then _call_gemini
    assert edit(world, text="Draw a diagram of the three-way handshake.").status_code == 200
    assert approve(world).status_code == 200

    def run(provider, ocr=WITH_TEXT, status=202):
        monkeypatch.setattr(evaluation_service, "_call_gemini", provider)
        with new_session() as db:
            sub = db.get(m.Submission, uuid.UUID(sid(world)))
            sub.filename, sub.storage_path = "sheet.png", storage.save("submissions/drawn", "d" * 64, "sheet.png", sheet())
            submission_service.process_submission(db, sub.id, ocr_fn=ocr, force=True)
            submission_service.confirm_ocr_review(db, sub.id, "Alice")
            db.commit()
        assert evaluate(world).status_code == status
        return answer(world)
    return run


def colours(png: bytes) -> set:
    img = Image.open(io.BytesIO(png)).convert("RGB")
    return {c for _, c in img.getcolors(W * H)} & {GREEN, RED, BLUE}


def test_the_ai_sees_this_answer_and_no_other_part_of_the_sheet(drawn):
    provider = Provider()
    r = drawn(provider)
    assert len(provider.with_pictures) == 2  # two separate readings
    for contents in provider.with_pictures:
        sent = [p.inline_data.data for p in contents if p.inline_data]
        assert len(sent) == 1 and colours(sent[0]) == {GREEN}  # neither the name block nor Q1(b)
    assert r["ai_marks"] == 4 and [t["evaluator"] for t in r["plan"]["tasks"]] == ["VISUAL"]


@pytest.mark.parametrize("ocr", [WITH_TEXT, ONLY_DRAWN])
def test_a_judged_drawing_always_goes_to_a_person_who_is_told_why(drawn, world, ocr):
    r = drawn(Provider(), ocr)
    assert r["ai_marks"] == 4 and r["needs_review"] and "JUDGED_FROM_PICTURE" in r["review_reasons"]
    assert "EVALUATOR_NOT_IMPLEMENTED" not in r["review_reasons"] and not r["no_evaluator"]
    assert r["final_marks"] is None and not r["reviewed"] and publish(world).status_code == 422


def test_what_is_seen_is_never_shown_as_the_students_words(drawn):
    r = drawn(Provider())
    first = r["criteria"][0]["evidence"]
    assert first["seen"] and first["text"] == "page 1: an arrow labelled SYN" and first["quote_in_answer"] is None
    assert first["ocr_quote"] == "SYN" and "QUOTE_NOT_IN_ANSWER" not in r["review_reasons"]
    assert all(c["seen"] and c["quote_in_answer"] is None for x in r["readings"] for c in x["criteria"])
    pictures = r["provenance"]
    assert pictures["prompt_version"].startswith("visual-evidence")


def test_two_looks_that_differ_propose_no_marks(drawn, world):
    r = drawn(Provider({}, {"C2": "MISSING"}))
    assert r["readings_differ"] == ["C2"] and r["ai_marks"] is None
    assert review(world, action="ACCEPT").status_code == 422
    assert review(world, action="MODIFY", final_marks=3, comment="The ACK is missing").status_code == 200


@pytest.mark.parametrize("setting", ["", "false", "maybe"])
def test_switched_off_no_picture_is_sent_and_a_person_marks_the_drawing(drawn, monkeypatch, setting):
    monkeypatch.setenv("VISUAL_EVALUATION_ENABLED", setting)
    provider = Provider()
    r = drawn(provider)
    assert provider.with_pictures == [] and r["no_evaluator"] and r["ai_marks"] is None
    assert "EVALUATOR_NOT_IMPLEMENTED" in r["review_reasons"] and "JUDGED_FROM_PICTURE" not in r["review_reasons"]


def test_an_uncertain_boundary_sends_nothing_and_leaves_it_to_a_person(drawn):
    provider = Provider()
    r = drawn(provider, ocr_of(("Q1(a) SYN from client", 200, 240), ("Q1(b) It limits the data", 600, 640),
                               ("a line across the border", 560, 660)))
    assert provider.with_pictures == [] and r["ai_marks"] is None and r["no_evaluator"]


def test_a_question_that_asks_for_no_drawing_sends_no_picture(drawn, world):
    assert edit(world, text="Explain the three-way handshake.").status_code == 200 and approve(world).status_code == 200
    provider = Provider()
    r = drawn(provider)
    assert provider.requests and provider.with_pictures == [] and [t["evaluator"] for t in r["plan"]["tasks"]] == ["TEXT"]


def test_a_provider_that_fails_proposes_nothing_and_is_asked_once(drawn):
    provider = Provider(error=evaluation_service.GeminiUnavailableError("down"))
    r = drawn(provider)
    assert len(provider.with_pictures) == 1 and r["ai_marks"] is None and r["plan"]["status"] == "FAILED"
    assert r["plan"]["tasks"][0]["error"] == "down"
