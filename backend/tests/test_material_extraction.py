"""Reference material of mixed kinds: what is read, and that nothing which could not be read is dropped silently."""
import pytest

from backend.app.services import ingestion_service, ocr_service, pdf_utils
from backend.app.services.ingestion_service import UnsupportedDocumentError, extract_text_from_document
from backend.app.services.materials_service import extract_material_text
from backend.app.services.ocr_service import OCRLine, OCRResult
from backend.tests.sheet_files import encoded, joined_pdf, pdf_of, picture, typed_pdf, word
from backend.tests.test_assessment_workflow import F, env, setup_assessment  # noqa: F401 (env is a fixture)

SCAN = picture("scanned words")


class CountingOCR:
    """Answers with the next of `replies` for each picture; an exception is raised."""

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), 0

    def extract(self, _image):
        self.asked += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return OCRResult(text=reply, lines=[OCRLine(reply, 0.9, [0, 0, 9, 9])] if reply else [], mean_confidence=0.9)


@pytest.fixture()
def ocr():
    before = ocr_service.get_ocr_backend()

    def use(*replies):
        fake = CountingOCR(*replies)
        ocr_service.set_ocr_backend(fake)
        ocr_service.clear_ocr_cache()
        return fake
    yield use
    ocr_service.set_ocr_backend(before)
    ocr_service.clear_ocr_cache()


def mixed_pdf():
    return joined_pdf(typed_pdf("typed one"), pdf_of(SCAN), typed_pdf("typed three"), pdf_of(SCAN.rotate(180)))


def test_only_the_pages_without_text_are_read_by_ocr_and_the_order_is_kept(ocr):
    fake = ocr("scanned two", "scanned four")
    text = extract_text_from_document("m.pdf", mixed_pdf())
    assert text.split("\n") == ["typed one", "scanned two", "typed three", "scanned four"]
    assert fake.asked == 2 and text.problems == ()


@pytest.mark.parametrize("second, problem", [(RuntimeError("engine at /secret"), "Page 2 could not be read."),
                                             ("", "Page 2 has no readable text.")])
def test_a_page_without_text_is_named(ocr, second, problem):
    ocr(second, "scanned four")
    text = extract_text_from_document("m.pdf", mixed_pdf())
    assert "typed one" in text and "scanned four" in text and text.problems == (problem,)


def test_without_an_ocr_engine_the_typed_pages_are_kept_and_the_others_named(ocr):
    ocr(ocr_service.OCRUnavailableError("PaddleOCR is not installed."))
    text = extract_text_from_document("m.pdf", mixed_pdf())
    assert "typed three" in text
    assert text.problems == ("Not read, because they have no text layer: page 2, 4. PaddleOCR is not installed.",)


def test_a_long_typed_pdf_with_a_few_scanned_pages_is_read(ocr, monkeypatch):
    """The limit counts the pages that must be drawn, not the typed ones."""
    monkeypatch.setattr(pdf_utils, "MAX_PAGES", 1)
    ocr("scanned two")
    text = extract_text_from_document("m.pdf", mixed_pdf())
    assert "scanned two" in text and text.problems == ("Only the first 1 of 2 pages without a text layer were read.",)


def test_a_scanned_pdf_names_the_page_that_failed(ocr):
    ocr("one", RuntimeError("x"))
    text = extract_material_text("s.pdf", pdf_of(SCAN, SCAN.rotate(180)))
    assert text.strip() == "one" and text.problems == ("Page 2 could not be read.",)


def test_a_word_document_gives_its_tables_and_pictures(ocr):
    ocr("from the picture")
    text = extract_text_from_document("m.docx", word("intro", [["Term", "Meaning"]], encoded(SCAN), "end"))
    assert text == "intro\nTerm\tMeaning\nfrom the picture\nend" and text.problems == ()


def test_a_word_document_names_what_was_left_out(ocr):
    ocr(RuntimeError("x"))

    def edit(document):
        document.add_paragraph().add_run("secret").font.hidden = True
    text = extract_text_from_document("m.docx", word("intro", encoded(SCAN), edit=edit))
    assert "secret" not in text
    assert text.problems == ("Picture 1 could not be read.", "Hidden or invisible text was left out.")


def test_a_word_document_of_pictures_needs_the_ocr_engine(ocr):
    ocr(ocr_service.OCRUnavailableError("PaddleOCR is not installed."))
    with pytest.raises(UnsupportedDocumentError, match="PaddleOCR is not installed"):
        extract_text_from_document("m.docx", word(encoded(SCAN)))


def test_every_note_of_the_parser_has_words_for_faculty():
    from backend.app.services import document_worker
    documented = document_worker._Docx.__doc__.split("Notes:")[1]
    assert all(note in documented for note in ingestion_service._DOCX_NOTES) and len(ingestion_service._DOCX_NOTES) == 8


def test_faculty_are_told_at_the_upload_and_again_at_the_approval(env, ocr):  # noqa: F811
    aid = setup_assessment(env, approve=False)
    ocr("scanned two", RuntimeError("x"), "scanned two", RuntimeError("x"))
    r = env.post(f"/assessments/{aid}/documents", data={"kind": "notes"}, files={"file": ("m.pdf", mixed_pdf())}, headers=F)
    assert r.status_code == 201 and r.json()["problems"] == ["Page 4 could not be read."]
    assert env.get(f"/assessments/{aid}", headers=F).json()["status"] == "DRAFT"  # a person still approves it
    ocr_service.clear_ocr_cache()
    approved = env.post(f"/assessments/{aid}/approve", headers=F)
    assert approved.json()["not_read"] == [{"filename": "m.pdf", "problems": ["Page 4 could not be read."]}]
    audit = env.get(f"/assessments/{aid}/audit", headers=F).json()
    assert any(row["action"] == "document.uploaded" and row["payload"].get("problems") for row in audit)
