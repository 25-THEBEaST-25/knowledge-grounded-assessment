"""Regression tests for the security review: authentication edge cases, upload limits and hostile files."""
import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app.main import app
from backend.app.services import ocr_service, pdf_utils, storage
from backend.app.services.ingestion_service import UnsupportedDocumentError, extract_text_from_document
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_workflow import F, S, env, setup_assessment  # noqa: F401 (env is a fixture)


# ---------------------------------------------------------------- role keys
@pytest.mark.parametrize("path", ["/assessments", "/students/me/results"])
def test_a_non_ascii_key_is_refused_not_a_server_error(env, path):
    headers = {"Authorization": "Bearer caf\u00e9".encode("latin-1"), "X-Student-Roll": "R1"}
    assert TestClient(app, raise_server_exceptions=False).get(path, headers=headers).status_code == 401


def test_identical_role_keys_fail_closed(env, monkeypatch):
    """Otherwise every student holds the faculty key."""
    monkeypatch.setenv("STUDENT_API_KEY", "fac-key")
    assert env.get("/assessments", headers=F).status_code == 503


@pytest.mark.parametrize("name", ["FACULTY_API_KEY", "STUDENT_API_KEY"])
def test_published_placeholder_keys_fail_closed(env, monkeypatch, name):
    monkeypatch.setenv(name, "change-me-faculty")
    assert env.get("/assessments", headers={"Authorization": "Bearer change-me-faculty"}).status_code == 503


# ---------------------------------------------------------------- request size
def test_an_oversized_body_is_refused_before_it_is_read(env):
    r = env.post("/assessments", content=b"{}", headers={"Content-Length": str(10**9), "Origin": "http://localhost:3000"})
    assert r.status_code == 413  # no key was sent: the limit comes before authentication
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"  # the UI can show the reason


def test_an_oversized_body_without_content_length_is_cut_off(env, monkeypatch):
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    sent = []

    def body():
        for _ in range(100):
            sent.append(1)
            yield b"x" * 1024 * 1024
    r = env.post("/assessments", content=body(), headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_a_file_just_over_the_upload_limit_still_gets_the_specific_message(env, monkeypatch):
    aid = setup_assessment(env, approve=False)
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    r = env.post(f"/assessments/{aid}/documents", data={"kind": "notes"}, files={"file": ("n.txt", b"x" * 1_200_000)}, headers=F)
    assert r.status_code == 422 and "exceeds the upload size limit" in r.json()["detail"]


# ---------------------------------------------------------------- hostile files
def pdf_page(width: int, height: int) -> bytes:
    return (f"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            f"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 {width} {height}]>>endobj\ntrailer<</Root 1 0 R>>").encode()


@pytest.mark.parametrize("size", [(9000, 9000), (14000, 10)])
def test_a_tiny_pdf_cannot_demand_a_huge_bitmap(size):
    page, = pdf_utils.render_pdf_pages(pdf_page(*size))
    pixels = ocr_service.decode_image(page)  # within the limits OCR enforces
    assert pixels.shape[0] * pixels.shape[1] <= ocr_service.MAX_IMAGE_PIXELS


def test_an_a4_page_is_rendered_at_full_scale():
    page, = pdf_utils.render_pdf_pages(pdf_page(595, 842))
    assert Image.open(io.BytesIO(page)).size == (1190, 1684)


def encoded(fmt: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 40)).save(buf, fmt)
    return buf.getvalue()


@pytest.mark.parametrize("fmt", ["BMP", "GIF", "TIFF", "PPM"])
def test_image_formats_the_app_does_not_need_are_never_parsed(fmt):
    with pytest.raises(ocr_service.InvalidImageError):
        ocr_service.decode_image(encoded(fmt))


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "MPO"])
def test_photo_and_scan_formats_are_still_read(fmt):
    assert ocr_service.decode_image(encoded(fmt)).shape == (40, 60, 3)


def test_a_docx_that_unpacks_to_a_huge_size_is_refused():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"0" * 120_000_000)
    assert len(buf.getvalue()) < 200_000
    with pytest.raises(UnsupportedDocumentError, match="too large when unpacked"):
        extract_text_from_document("a.docx", buf.getvalue())


# ---------------------------------------------------------------- input validation
@pytest.mark.parametrize("body", ['{"max_marks": Infinity}',
                                  '{"criteria": [{"description": "Defines TCP", "max_marks": Infinity}]}'])
def test_infinite_marks_are_refused(env, body):
    """JSON cannot represent them: once stored, every read of the assessment failed with HTTP 500."""
    aid = setup_assessment(env)
    sq = env.get(f"/assessments/{aid}", headers=F).json()["items"][0]["id"]
    r = env.patch(f"/assessments/{aid}/subquestions/{sq}", content=body, headers={**F, "Content-Type": "application/json"})
    assert r.status_code == 422
    assert env.get(f"/assessments/{aid}", headers=F).status_code == 200


@pytest.mark.parametrize("name", ["n" * 400 + ".png", "\u0909\u0924\u094d\u0924\u0930" * 40 + ".png"], ids=["long", "long-devanagari"])
def test_a_long_filename_is_stored_safely(env, name):
    aid = setup_assessment(env)
    r = env.post(f"/assessments/{aid}/submissions", data={"roll_no": "R1"}, files={"file": (name, png())}, headers=F)
    assert r.status_code == 201, r.text


@pytest.mark.parametrize("data,name", [({"roll_no": "R" * 51}, "a.png"), ({"roll_no": "R1", "student_name": "N" * 201}, "a.png"),
                                       ({"roll_no": "R1"}, "n" * 600 + ".png")], ids=["roll", "name", "filename"])
def test_values_longer_than_their_column_are_refused(env, data, name):
    """PostgreSQL refuses them with an error (HTTP 500); SQLite would store them."""
    aid = setup_assessment(env)
    r = env.post(f"/assessments/{aid}/submissions", data=data, files={"file": (name, png())}, headers=F)
    assert r.status_code == 422 and "too long" in r.json()["detail"]


@pytest.mark.parametrize("name", ["../../../etc/passwd", "..", "/etc/passwd", "a/../../b.png", "\x00.png"])
def test_uploaded_names_never_leave_the_storage_root(tmp_path, monkeypatch, name):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "store"))
    rel = storage.save("submissions/x", "a" * 64, name, b"data")
    assert (tmp_path / "store" / "submissions" / "x") in (storage.root() / rel).resolve().parents
    assert storage.read(rel) == b"data"


# ---------------------------------------------------------------- response headers
def test_responses_are_not_sniffed_or_cached(env):
    for r in (env.get("/students/me/results", headers=S), env.get("/assessments"), env.get("/health")):
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["cache-control"] == "no-store"


# ---------------------------------------------------------------- error messages
def test_internal_ocr_errors_are_not_shown_to_the_client(env, monkeypatch):
    def broken(_content):
        raise RuntimeError("/srv/secret/path/model.bin")
    monkeypatch.setattr("backend.app.services.ocr_service.extract_text", broken)
    r = env.post("/materials/ingest", data={"kind": "question_paper"}, files={"file": ("q.png", png())}, headers=F)
    assert r.status_code == 400 and "secret" not in r.text


def test_a_rejected_image_still_says_why(monkeypatch):
    monkeypatch.setattr(ocr_service, "get_ocr_backend", ocr_service.PaddleOCRBackend)  # decodes before loading any model
    with pytest.raises(UnsupportedDocumentError, match="not a valid image"):
        extract_text_from_document("q.png", b"not an image")
