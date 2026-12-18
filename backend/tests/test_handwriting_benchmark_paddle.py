"""Opt-in integration test: the benchmark driving the real PaddleOCR engine end to end.

Skipped unless SNAPTIX_RUN_PADDLE_TESTS=1 and paddleocr is installed (CI installs neither). The first run
downloads the PP-OCR models. Run it with:

    SNAPTIX_RUN_PADDLE_TESTS=1 python -m pytest -q backend/tests/test_handwriting_benchmark_paddle.py

It checks the plumbing only: the photo (backend/handwriting_test.JPG, already in the repository, no
student identity) is OCR'd by PaddleOCR and a full report comes out. The transcription below was typed
while building the benchmark and has NOT been verified by faculty, so no accuracy is asserted or claimed.
"""
import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

from backend.app.services import ocr_service
from backend.benchmarks.handwriting.dataset import load_dataset
from backend.benchmarks.handwriting.report import write_reports
from backend.benchmarks.handwriting.runner import run_benchmark

pytestmark = pytest.mark.skipif(
    os.getenv("SNAPTIX_RUN_PADDLE_TESTS") != "1" or importlib.util.find_spec("paddleocr") is None,
    reason="real PaddleOCR run: set SNAPTIX_RUN_PADDLE_TESTS=1 with paddleocr installed",
)

PHOTO = Path(__file__).resolve().parents[1] / "handwriting_test.JPG"
UNVERIFIED_LINES = ["What is photosynthesis?", "Ans) Photosynthesis is the process by",
                    "which the plants get their food,", "mainly by converting the sunlight,",
                    "Carbon dioxide & water into ATP", "which is a form of energy."]
UNVERIFIED_ANSWER = "\n".join(["Photosynthesis is the process by"] + UNVERIFIED_LINES[2:])


def test_real_paddleocr_run_produces_a_complete_report(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr_service, "_default_backend", ocr_service.PaddleOCRBackend())
    ocr_service.clear_ocr_cache()
    shutil.copy(PHOTO, tmp_path / "sheet.jpg")
    (tmp_path / "manifest.json").write_text(json.dumps({
        "schema_version": 1, "dataset_id": "paddle-smoke", "provenance": "test-fixture",
        "description": "Plumbing check with an unverified transcription; not a validation result.",
        "samples": [{"sample_id": "SMOKE-1", "file": "sheet.jpg", "pages": [{"lines": UNVERIFIED_LINES}],
                     "answers": {"Q1": UNVERIFIED_ANSWER}}],
    }), encoding="utf-8")

    result = run_benchmark(load_dataset(tmp_path / "manifest.json"))
    paths = write_reports(result, tmp_path / "out")

    sample = result["samples"][0]
    assert sample["status"] == "evaluated", sample["reasons"]
    assert sample["ocr_engine"].startswith("paddleocr") and sample["ocr_text"].strip()
    assert 0.0 < sample["ocr_confidence"] <= 1.0
    assert isinstance(sample["metrics"]["cer"], float) and isinstance(sample["metrics"]["wer"], float)
    assert sample["mapping"]["questions"] == 1
    assert result["ocr"]["packages"]["paddleocr"]
    assert all(p.stat().st_size > 0 for p in paths.values())
    print("\n" + paths["summary.md"].read_text(encoding="utf-8"))  # visible with -s; a plumbing check, not a result
