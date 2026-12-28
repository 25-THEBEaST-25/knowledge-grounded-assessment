"""Regression tests for the security review: authentication edge cases, upload limits and hostile files."""
import asyncio
import io
import subprocess
import sys
import threading
import time
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import docx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.app.http_limits import AUTH_PREFIX, STUDENT_PREFIX
from backend.app.main import app
from backend.app.services import document_sandbox, ocr_service, pdf_utils, storage
from backend.app.services.ingestion_service import UnsupportedDocumentError, extract_text_from_document
from backend.tests.assessment_helpers import png
from backend.tests.test_assessment_workflow import F, S, env, setup_assessment  # noqa: F401 (env is a fixture)


# ---------------------------------------------------------------- credentials
@pytest.mark.parametrize("path", ["/assessments", "/students/me/results"])
def test_a_non_ascii_authorization_header_is_refused_not_a_server_error(env, path):
    headers = {"Authorization": "Bearer caf\u00e9".encode("latin-1"), "X-Student-Roll": "R1"}
    assert TestClient(app, raise_server_exceptions=False).get(path, headers=headers).status_code == 401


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
    r = env.post("/assessments", content=body(), headers={**F, "Content-Type": "application/json"})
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


def test_the_part_of_pillow_with_an_unfixed_advisory_is_not_used():
    """GHSA-rr9w-vmjp-9cg9: ImageMath can crash the process on a crafted TIFF. Remove this when Pillow has a fix."""
    sources = {p: p.read_text(encoding="utf-8") for p in (Path(__file__).parents[1] / "app").rglob("*.py")}
    assert len(sources) > 30
    assert [str(p) for p, code in sources.items() if "ImageMath" in code] == []
    opens = [line for code in sources.values() for line in code.splitlines() if "Image.open(" in line]
    assert opens and all("formats=" in line for line in opens)  # never the format the file claims, such as TIFF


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
    aid = setup_assessment(env, approve=False)
    r = env.post("/materials/ingest", data={"kind": "question_paper", "assessment_id": aid},
                 files={"file": ("q.png", png())}, headers=F)
    assert r.status_code == 400 and "secret" not in r.text


def test_a_rejected_image_still_says_why(monkeypatch):
    monkeypatch.setattr(ocr_service, "get_ocr_backend", ocr_service.PaddleOCRBackend)  # decodes before loading any model
    with pytest.raises(UnsupportedDocumentError, match="not a valid image"):
        extract_text_from_document("q.png", b"not an image")


# ---------------------------------------------------------------- isolation of document parsing
def content_pdf(content: bytes) -> bytes:
    packed = zlib.compress(content, 9)
    return (b"%%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 2400 2400]/Contents 4 0 R>>endobj\n"
            b"4 0 obj<</Length %d/Filter/FlateDecode>>stream\n" % len(packed) + packed
            + b"\nendstream endobj\ntrailer<</Root 1 0 R>>")


def docx_of(paragraphs: int) -> bytes:
    buf, out = io.BytesIO(), io.BytesIO()
    docx.Document().save(buf)
    body = (b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            + b"<w:p/>" * paragraphs + b"</w:body></w:document>")
    with zipfile.ZipFile(buf) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in src.namelist():
            z.writestr(name, body if name == "word/document.xml" else src.read(name))
    return out.getvalue()


def test_a_pdf_that_takes_forever_to_render_is_stopped(monkeypatch):
    monkeypatch.setattr(document_sandbox, "RENDER_TIMEOUT_SECONDS", 2)
    started = time.monotonic()
    with pytest.raises(ValueError, match="too complex"):
        pdf_utils.render_pdf_pages(content_pdf(b"0 0 m 2400 2400 l 9 9 m S\n" * 3_000_000))
    assert time.monotonic() - started < 15


def test_a_document_that_takes_forever_to_read_is_stopped(monkeypatch):
    monkeypatch.setattr(document_sandbox, "TEXT_TIMEOUT_SECONDS", 2)
    with pytest.raises(UnsupportedDocumentError, match="too complex"):
        extract_text_from_document("a.docx", docx_of(3_200_000))


def test_a_document_that_needs_too_much_memory_is_stopped(monkeypatch):
    monkeypatch.setattr(document_sandbox, "MAX_MEMORY_MB", 400)
    # On Linux lxml reports the failed allocation as a syntax error. Without a limit: "No extractable text".
    with pytest.raises(UnsupportedDocumentError, match="too complex|may be corrupt"):
        extract_text_from_document("a.docx", docx_of(3_200_000))


def test_the_parser_process_does_not_receive_the_server_secrets(monkeypatch):
    seen = {}
    real = document_sandbox.subprocess.run
    monkeypatch.setattr(document_sandbox.subprocess, "run", lambda *a, **kw: seen.update(kw["env"]) or real(*a, **kw))
    monkeypatch.setenv("GEMINI_API_KEY", "secret")
    pdf_utils.render_pdf_pages(pdf_page(100, 100))
    assert not [name for name in seen if "KEY" in name or "DATABASE" in name]


@pytest.mark.parametrize("path", ["/materials/ingest", "/assessments/{aid}/documents"])
def test_a_slow_document_does_not_block_other_requests(env, monkeypatch, path):
    aid = setup_assessment(env, approve=False)
    reading, release = threading.Event(), threading.Event()

    def slow(_filename, _content):
        reading.set()
        release.wait(10)
        return "Q1 What is TCP? [4 marks]"
    monkeypatch.setattr("backend.app.services.ingestion_service.extract_text_from_document", slow)
    monkeypatch.setattr("backend.app.services.materials_service.extract_text_from_document", slow)
    with TestClient(app) as client, ThreadPoolExecutor(2) as pool:  # one shared event loop, as under uvicorn
        upload = pool.submit(client.post, path.format(aid=aid), data={"kind": "question_paper", "assessment_id": aid},
                             files={"file": ("slow.txt", b"slow")}, headers=F)
        assert reading.wait(5)
        health = pool.submit(client.get, "/health")
        try:
            assert health.result(timeout=3).status_code == 200
        finally:
            release.set()
        assert upload.result(timeout=10).status_code < 300


# ---------------------------------------------------------------- no work before authentication
@pytest.mark.parametrize("who,status", [("none", 401), ("student", 403), ("old-key", 401), ("no-csrf", 403),
                                        ("wrong-csrf", 403)])
def test_no_write_route_reads_the_body_without_a_staff_session(env, who, status):
    headers = {"none": {}, "student": S, "old-key": {"Authorization": "Bearer wrong"},
               "no-csrf": {"Cookie": F["Cookie"]}, "wrong-csrf": {"Cookie": F["Cookie"], "X-CSRF-Token": "nope"}}[who]
    routes = [(m.upper(), p) for p, ops in app.openapi()["paths"].items() for m in ops if m != "get"]
    # Account routes run without a session by design; they have an 8 KiB body limit instead
    # (test_accounts.test_login_bodies_are_limited_before_they_are_read). Only these may be exempt.
    exempt = {r for r in routes if r[1].startswith(AUTH_PREFIX)}
    assert exempt == {("POST", "/auth/login"), ("POST", "/auth/logout"), ("POST", "/auth/password"),
                      ("POST", "/auth/register"), ("POST", "/auth/reset-password"), ("POST", "/auth/invites"),
                      ("POST", "/auth/invites/{invite_id}/revoke"), ("POST", "/auth/admin/users/{user_id}/deactivate"),
                      ("POST", "/auth/admin/users/{user_id}/activate"), ("POST", "/auth/admin/users/{user_id}/reset-code")}
    routes = [r for r in routes if r not in exempt]
    if who == "student":  # a student's own upload is the one write a student session may make
        routes = [r for r in routes if not r[1].startswith(STUDENT_PREFIX)]
    assert len(routes) > 10
    _refused_before_body(routes, headers, status)


@pytest.mark.parametrize("who,status", [("none", 401), ("faculty", 403), ("old-key", 401), ("no-csrf", 403)])
def test_student_write_routes_need_a_student_session_before_the_body_is_read(env, who, status):
    headers = {"none": {}, "faculty": F, "old-key": {"Authorization": "Bearer wrong"},
               "no-csrf": {"Cookie": S["Cookie"]}}[who]
    routes = [(m.upper(), p) for p, ops in app.openapi()["paths"].items() for m in ops
              if m != "get" and p.startswith(STUDENT_PREFIX)]
    assert routes == [("POST", "/students/me/assessments/{assessment_id}/submissions")]
    _refused_before_body(routes, headers, status)


def _refused_before_body(routes, headers, status):
    for method, path in routes:
        read = []

        received = []
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "path": path,
                 "raw_path": path.encode(), "query_string": b"", "scheme": "http", "server": ("t", 80), "client": (path, 1),
                 "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]
                 + [(b"content-type", b"application/json")]}

        async def receive():
            read.append(1)
            return {"type": "http.request", "body": b"{}", "more_body": False}

        async def send(message):
            received.append(message)
        asyncio.run(app(scope, receive, send))
        assert received[0]["status"] == status and not read, (method, path)


# ---------------------------------------------------------------- damaged files
def test_a_damaged_png_is_refused_cleanly():
    """Pillow reports some damage as SyntaxError, which is not an OSError or ValueError."""
    data = bytearray(encoded("PNG"))
    at = data.index(b"IDAT")
    data[at - 4:at] = b"\x00\x00\x00\x05"  # wrong chunk length: the next chunk name is garbage
    with pytest.raises(ocr_service.InvalidImageError):
        ocr_service.decode_image(bytes(data))


def test_null_characters_are_removed_from_document_text():
    """PostgreSQL text cannot contain them: the upload failed with HTTP 500."""
    assert extract_text_from_document("q.txt", b"Q1 What is\x00 TCP?") == "Q1 What is TCP?"


# ---------------------------------------------------------------- the parser process ends by itself
@pytest.mark.skipif(sys.platform == "win32", reason="SIGALRM is POSIX only")
def test_the_parser_stops_even_if_the_server_is_gone():
    command = [sys.executable, "-I", document_sandbox._WORKER, "2048", "1", "pdf-pages", "2.0", "30", "8000", "25000000"]
    done = subprocess.run(command, input=content_pdf(b"0 0 m 2400 2400 l 9 9 m S\n" * 3_000_000), capture_output=True, timeout=15)
    assert done.returncode != 0 and not done.stdout


def test_the_page_view_of_an_unrenderable_sheet_explains_itself(env, monkeypatch):
    aid = setup_assessment(env)
    sheet = content_pdf(b"0 0 m 2400 2400 l 9 9 m S\n" * 3_000_000)
    sid = env.post(f"/assessments/{aid}/submissions", data={"roll_no": "R1"}, files={"file": ("s.pdf", sheet)}, headers=F).json()["submission_id"]
    monkeypatch.setattr(document_sandbox, "PAGE_VIEW_TIMEOUT_SECONDS", 1)
    r = env.get(f"/submissions/{sid}/page/1", headers=F)
    assert r.status_code == 422 and "too complex" in r.json()["detail"]


# ---------------------------------------------------------------- the repository itself
def test_the_sample_photo_carries_no_private_metadata():
    """Sample files are published with the repository."""
    photo = Path(__file__).resolve().parents[1] / "handwriting_test.JPG"
    with Image.open(photo) as image:
        assert dict(image.getexif()) == {0x0112: 6}  # only the orientation, which the OCR tests need
    data = photo.read_bytes()
    assert b"ns.adobe.com" not in data and data.count(b"\xff\xd8\xff") == 1  # no XMP, no embedded second image
