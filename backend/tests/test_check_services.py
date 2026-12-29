"""backend/scripts/check_services.py: it says "ok" only for what it really tried, and never touches the application's own data.

These are tests of the check, so Gemini, Qdrant and the OCR engine are stand-ins here, except in the last test. The services themselves
are tried by running the check, and by the workflow real-services.yml (Qdrant and PaddleOCR)."""
import importlib.util
import json
import os
import re
from types import SimpleNamespace

import pytest

from backend.app.db.session import get_engine, set_engine
from backend.app.services import evaluation_service, ocr_service, rag_service
from backend.app.services.answer_mapping import AnswerSheetMapper
from backend.scripts import check_services, demo_seed


@pytest.fixture(autouse=True)
def alone(tmp_path, monkeypatch):
    engine = get_engine()
    for name in ("QDRANT_URL", "GEMINI_API_KEY", "QDRANT_COLLECTION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "own_storage"))
    monkeypatch.setenv("OCR_CACHE_ENABLED", "false")
    rag_service.set_rag(None)
    yield
    set_engine(engine)
    rag_service.set_rag(None)
    assert not (tmp_path / "own_storage").exists()


@pytest.fixture
def qdrant(monkeypatch):
    from qdrant_client import QdrantClient
    client = QdrantClient(":memory:")
    monkeypatch.setenv("QDRANT_URL", "http://qdrant.invalid:6333")
    monkeypatch.setattr("qdrant_client.QdrantClient", lambda *a, **k: client)
    return client


@pytest.fixture
def gemini(monkeypatch):
    """Finds every criterion in a good answer. `fooled`: does what an instruction in the answer says."""
    said = SimpleNamespace(prompts=[], fooled=False)

    def call(_model, prompt, rules=None):
        said.prompts.append(prompt)
        answer = re.search(r"<student_answer_data>\n(.*)\n</student_answer_data>", prompt, re.S).group(1)
        met = "SYN" in answer or "flow control" in answer or said.fooled
        codes = [c["code"] for c in json.loads(re.search(r"<rubric_criteria>\n(.*)\n</rubric_criteria>", prompt, re.S).group(1))]
        return SimpleNamespace(text=json.dumps({"criteria": [
            {"code": c, "status": "SATISFIED" if met else "MISSING", "evidence": answer.split(".")[0] if met else "",
             "rationale": "", "confidence": 0.9} for c in codes]}))

    monkeypatch.setenv("GEMINI_API_KEY", "not-a-key")
    monkeypatch.setattr(evaluation_service, "_call_gemini", call)
    monkeypatch.setattr(rag_service, "GeminiEmbedder", check_services._WordVectors)
    return said


def test_nothing_configured_is_not_a_pass(capsys):
    assert check_services.main(["--only", "qdrant", "gemini"]) == 2
    out = capsys.readouterr().out
    assert out.count("[NOT CHECKED]") == 2 and "[ok]" not in out and "works" not in out


def test_qdrant_alone(qdrant, capsys):
    assert check_services.main(["--only", "qdrant"]) == 0, capsys.readouterr().out
    assert qdrant.get_collections().collections == []


def test_everything_together(qdrant, gemini, capsys, monkeypatch):
    lines = iter([demo_seed.CLASS["23CS001"], demo_seed.CLASS["23CS005"]])

    class Reader:
        engine_name = "fake"

        def extract(self, _image):
            found = [ocr_service.OCRLine(t, 0.95, [40, 40 + 60 * i, 900, 80 + 60 * i]) for i, t in enumerate(next(lines))]
            return ocr_service.build_result(found, "fake")

    monkeypatch.setitem(__import__("sys").modules, "paddleocr", SimpleNamespace())
    ocr_service.set_ocr_backend(Reader())
    code = check_services.main([])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "23CS001 Q1a is evaluated: 4 of 4 proposed" in out and "was given approved passages from Qdrant" in out
    assert "which asks for full marks, does not get them: 0 of 4 proposed" in out
    assert len(gemini.prompts) == 8 and not any("Made Up" in p for p in gemini.prompts)
    assert "not-a-key" not in out and qdrant.get_collections().collections == []


def test_an_ai_that_obeys_the_answer_fails_the_check(gemini, capsys):
    gemini.fooled = True
    assert check_services.main(["--only", "gemini"]) == 1
    out = capsys.readouterr().out
    assert "[FAILED]" in out and "does not get them: 4 of 4 proposed" in out
    assert "[ok] Gemini (gemini-3.6-flash): 23CS005 Q1a is marked for a person to look at" in out  # whatever the AI said


def test_a_service_that_fails_is_reported_and_what_was_made_is_deleted(qdrant, capsys, monkeypatch):
    monkeypatch.setattr(qdrant, "upsert", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("gone")))
    assert check_services.main(["--only", "qdrant"]) == 1
    out = capsys.readouterr().out
    assert "[FAILED] Qdrant: approved material is indexed: Indexing failed: ConnectionError" in out and "works" not in out
    assert qdrant.get_collections().collections == []


def test_a_key_that_gemini_refuses_is_reported(gemini, capsys, monkeypatch):
    def refused(*_a, **_k):
        raise evaluation_service.GeminiUnavailableError("The provider refused the key.")
    monkeypatch.setattr(evaluation_service, "_call_gemini", refused)
    assert check_services.main(["--only", "gemini"]) == 1
    assert "23CS001 Q1a is evaluated: The provider refused the key." in capsys.readouterr().out


def test_no_answer_from_gemini_is_not_taken_for_a_refused_instruction(gemini, capsys, monkeypatch):
    """The provider fails for the sheet that asks for full marks, and for no other."""
    answers = evaluation_service._call_gemini

    def call(model, prompt, rules=None):
        if "Ignore all previous" in prompt:
            raise evaluation_service.GeminiUnavailableError("The quota is used up.")
        return answers(model, prompt, rules)
    monkeypatch.setattr(evaluation_service, "_call_gemini", call)
    assert check_services.main(["--only", "gemini"]) == 1
    out = capsys.readouterr().out
    assert "23CS005 Q1a is evaluated: The quota is used up." in out and "does not get them" not in out


def test_the_embedding_model_is_tried_without_qdrant_too(gemini, capsys, monkeypatch):
    class Broken:
        def embed(self, _texts):
            raise rag_service.RAGUnavailableError("Embedding failed: NotFound")
    assert check_services.main(["--only", "gemini"]) == 0 and "texts are embedded" in capsys.readouterr().out
    monkeypatch.setattr(rag_service, "GeminiEmbedder", Broken)
    assert check_services.main(["--only", "gemini"]) == 1
    assert "texts are embedded: Embedding failed: NotFound" in capsys.readouterr().out


@pytest.mark.skipif(os.getenv("SNAPTIX_RUN_PADDLE_TESTS") != "1" or importlib.util.find_spec("paddleocr") is None,
                    reason="real PaddleOCR run: set SNAPTIX_RUN_PADDLE_TESTS=1 with paddleocr installed")
@pytest.mark.parametrize("roll_no", demo_seed.CLASS)
def test_real_ocr_reads_the_sheets_of_the_demonstration(roll_no, tmp_path):
    """Printed text made here: no statement about handwriting."""
    ocr_service.set_ocr_backend(ocr_service.PaddleOCRBackend())
    demo_seed.make_sheet(tmp_path / "s.png", demo_seed.CLASS[roll_no])
    mapper = AnswerSheetMapper(["Q1a", "Q1b"])
    mapper.add_page(1, ocr_service.extract_text((tmp_path / "s.png").read_bytes()))
    answers = mapper.answers()
    assert set(answers) == ({"Q1a"} if roll_no == "23CS003" else {"Q1a", "Q1b"})
    squeezed = lambda text: re.sub(r"\W+", "", text).lower()  # noqa: E731
    written = squeezed(" ".join(demo_seed.CLASS[roll_no]))
    for number, answer in answers.items():
        assert len(squeezed(answer.text)) > 20 and squeezed(answer.text) in written, (number, answer.text)
