"""Handwriting benchmark: metrics, dataset validation, the runner and its reports.

Deterministic: OCR is a scripted fake (no PaddleOCR, no network, no Gemini). The images are tiny generated
PNG/PDF placeholders; the fake OCR ignores their pixels. Nothing here is handwriting or student data.
"""
import json
from pathlib import Path
from typing import List, Optional, Sequence, Union

import pytest
from PIL import Image

from backend.app.services import ocr_service
from backend.app.services.ocr_service import InvalidImageError, OCRLine, OCRResult, OCRUnavailableError, build_result
from backend.benchmarks.handwriting import metrics
from backend.benchmarks.handwriting.__main__ import main
from backend.benchmarks.handwriting.dataset import DatasetError, load_dataset
from backend.benchmarks.handwriting.report import write_reports
from backend.benchmarks.handwriting.runner import BenchmarkAborted, run_benchmark

Row = Union[str, Sequence[str]]  # one visual row: a single box, or several boxes side by side


def ocr_page(rows: Sequence[Row], conf: float = 0.9) -> OCRResult:
    """An OCR result laid out like PaddleOCR output: one row per entry, boxes left to right."""
    boxes = []
    for y, row in enumerate(rows):
        for x, text in enumerate([row] if isinstance(row, str) else row):
            boxes.append(OCRLine(text, conf, [x * 300, y * 40, x * 300 + 280, y * 40 + 30]))
    return build_result(boxes, "fake")


class ScriptedOCR:
    """Returns the scripted pages in call order; an Exception in the script is raised instead."""

    def __init__(self, pages: List[Union[OCRResult, Exception]]):
        self.pages = list(pages)

    def __call__(self, image: bytes) -> OCRResult:
        page = self.pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return page


def write_image(path: Path, shade: int = 255) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (shade, shade, shade)).save(path)


def write_manifest(root: Path, entries: list, **overrides) -> Path:
    """``overrides`` replace top-level manifest fields, including ``samples`` (to test an empty list)."""
    manifest = {"schema_version": 1, "dataset_id": "unit-fixture", "provenance": "test-fixture",
                "description": "Generated unit-test fixture.", "samples": entries, **overrides}
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def sample(sample_id: str, lines: List[str], file: Optional[str] = None, **extra) -> dict:
    return {"sample_id": sample_id, "file": file or f"sheets/{sample_id}.png", "pages": [{"lines": lines}], **extra}


def run_single(tmp_path: Path, lines: List[str], ocr_rows: Sequence[Row], **extra) -> dict:
    write_image(tmp_path / "sheets" / "S1.png")
    dataset = load_dataset(write_manifest(tmp_path, [sample("S1", lines, **extra)]))
    result = run_benchmark(dataset, ScriptedOCR([ocr_page(ocr_rows)]))
    return result["samples"][0]


# ---- normalization and metrics -------------------------------------------------------------------------

def test_normalization_rules():
    assert metrics.normalize("  Ans)  The  Cell,\n\tis  ALIVE. ") == "ans the cell is alive"
    assert metrics.normalize("  Ans)  The  Cell,\n\tis  ALIVE. ", "strict") == "Ans) The Cell, is ALIVE."
    assert metrics.normalize("ﬁne — “ok”") == "fine ok"  # NFKC folds the ligature; dashes and quotes are punctuation
    assert metrics.normalize("CO2 + H2O = C6H12O6") == "co2 + h2o = c6h12o6"  # math symbols are kept
    with pytest.raises(ValueError):
        metrics.normalize("x", "lenient")


def test_edit_distance():
    assert metrics.edit_distance("kitten", "sitting") == 3
    assert metrics.edit_distance("", "abc") == metrics.edit_distance("abc", "") == 3
    assert metrics.edit_distance(["a", "b", "c"], ["a", "c"]) == 1


def test_perfect_transcription(tmp_path):
    lines = ["Q1. Photosynthesis makes food.", "It needs sunlight."]
    s = run_single(tmp_path, lines, lines)
    assert s["status"] == "evaluated"
    assert s["metrics"]["cer"] == s["metrics"]["wer"] == 0.0
    assert s["metrics"]["cer_strict"] == s["metrics"]["wer_strict"] == 0.0
    assert s["metrics"]["line_accuracy"] == 1.0


def test_minor_character_errors(tmp_path):
    s = run_single(tmp_path, ["photosynthesis needs light"], ["photosynthesls needs light"])
    ref_chars = len("photosynthesis needs light")
    assert s["metrics"]["char_edits"] == 1 and s["metrics"]["ref_chars"] == ref_chars
    assert s["metrics"]["cer"] == round(1 / ref_chars, 4)
    assert s["metrics"]["wer"] == round(1 / 3, 4)  # one misspelt word out of three
    assert s["metrics"]["line_accuracy"] == 0.0  # an exact line match is all or nothing


def test_case_and_punctuation_only_affect_the_strict_figures(tmp_path):
    s = run_single(tmp_path, ["Ans) The cell is alive."], ["ans the Cell is alive"])
    assert s["metrics"]["cer"] == 0.0 and s["metrics"]["wer"] == 0.0 and s["metrics"]["line_accuracy"] == 1.0
    assert s["metrics"]["cer_strict"] > 0 and s["metrics"]["wer_strict"] > 0


def test_missing_words(tmp_path):
    s = run_single(tmp_path, ["water and carbon dioxide make glucose"], ["water and dioxide glucose"])
    assert s["metrics"]["word_edits"] == 2 and s["metrics"]["ref_words"] == 6
    assert s["metrics"]["wer"] == round(2 / 6, 4)
    assert s["metrics"]["cer"] > 0


def test_extra_words_are_insertions_and_can_push_rates_past_one(tmp_path):
    s = run_single(tmp_path, ["light"], ["the light is bright today"])
    assert s["metrics"]["word_edits"] == 4 and s["metrics"]["wer"] == 4.0
    assert s["metrics"]["cer"] > 1.0


def test_empty_ocr_output_is_scored_as_total_loss_not_skipped(tmp_path):
    s = run_single(tmp_path, ["Q1. Osmosis moves water.", "Across a membrane."], [])
    assert s["status"] == "evaluated" and s["ocr_text"] == ""
    assert s["metrics"]["cer"] == 1.0 and s["metrics"]["wer"] == 1.0
    assert s["metrics"]["line_accuracy"] == 0.0 and s["metrics"]["ocr_rows"] == 0


def test_empty_reference_rates_are_undefined_not_zero():
    assert metrics.cer("", "") is None and metrics.wer("  ", "noise") is None
    assert metrics.match_lines([], ["noise"]).accuracy is None


def test_multiple_lines_split_boxes_and_reading_order(tmp_path):
    expected = ["Q1. Mitochondria make energy", "as ATP for the cell", "by respiration"]
    # PaddleOCR split the first line into two boxes on one row; the second row has one wrong word;
    # rows 2 and 3 come back swapped.
    rows = [["Q1. Mitochondria", "make energy"], "by respiration", "as ATP for the ce11"]
    s = run_single(tmp_path, expected, rows)
    page = s["pages"][0]
    assert page["ocr_rows"] == ["Q1. Mitochondria make energy", "by respiration", "as ATP for the ce11"]
    assert s["metrics"]["lines_matched"] == 2 and s["metrics"]["lines_expected"] == 3
    assert s["metrics"]["line_accuracy"] == round(2 / 3, 4)
    assert s["ocr_text"] == "Q1. Mitochondria\nmake energy\nby respiration\nas ATP for the ce11"
    assert s["metrics"]["wer"] > round(1 / 9, 4)  # the swap costs more than the one wrong word


def test_line_matching_uses_each_ocr_row_once():
    match = metrics.match_lines(["yes", "yes", "no"], ["Yes.", "no"])
    assert (match.matched, match.expected, match.ocr_rows) == (2, 3, 2)


# ---- answer mapping ------------------------------------------------------------------------------------

def test_mapping_judgements():
    expected = {"Q1": "Plants make food from sunlight", "Q2": "Animals eat plants for energy", "Q3": ""}
    judged = {j.question_id: j for j in metrics.judge_mapping(
        expected, {"Q1": "Animals eat plants for energy", "Q2": None, "Q3": "stray scribble"})}
    assert (judged["Q1"].correct, judged["Q1"].reason) == (False, "closer_to_Q2")
    assert (judged["Q2"].correct, judged["Q2"].reason) == (False, "missed_answer")
    assert (judged["Q3"].correct, judged["Q3"].reason) == (False, "spurious_answer")

    judged = {j.question_id: j for j in metrics.judge_mapping(
        expected, {"Q1": "Plants make fod from sunlight", "Q2": "Animals eat plants", "Q3": None})}
    assert all(j.correct for j in judged.values())
    assert judged["Q3"].reason == "correctly_absent" and judged["Q1"].reason == "nearest_reference"

    tie = metrics.judge_mapping({"Q1": "same words", "Q2": "same words"}, {"Q1": "same words", "Q2": "same words"})
    assert [j.reason for j in tie] == ["ambiguous_tie", "ambiguous_tie"]


ANSWERS = {"Q1": "Plants make food using sunlight", "Q2": "Animals breathe out carbon dioxide"}
LINES = ["Q1. Plants make food using sunlight", "Q2. Animals breathe out carbon dioxide"]


def test_correct_mapping_through_the_real_segmenter(tmp_path):
    s = run_single(tmp_path, LINES, LINES, answers=ANSWERS)
    assert s["mapping"]["accuracy"] == 1.0
    assert [a["mapped_text"] for a in s["mapping"]["answers"]] == list(ANSWERS.values())
    assert all(a["answer_cer"] == 0.0 and a["mapping_confidence"] == 1.0 for a in s["mapping"]["answers"])


def test_incorrect_mapping_when_markers_point_at_the_wrong_answers(tmp_path):
    swapped = ["Q1. Animals breathe out carbon dioxide", "Q2. Plants make food using sunlight"]
    s = run_single(tmp_path, LINES, swapped, answers=ANSWERS)
    assert s["mapping"]["correct"] == 0 and s["mapping"]["accuracy"] == 0.0
    assert [a["reason"] for a in s["mapping"]["answers"]] == ["closer_to_Q2", "closer_to_Q1"]


def test_lost_marker_is_scored_as_a_wrong_mapping_and_flagged(tmp_path):
    lost = ["Q1. Plants make food using sunlight", "Animals breathe out carbon dioxide"]  # "Q2." not read
    s = run_single(tmp_path, LINES, lost, answers=ANSWERS)
    by_q = {a["question_id"]: a for a in s["mapping"]["answers"]}
    # Q1 holds both answers: never counted as a correct mapping, however close its own text is
    assert by_q["Q1"]["mapped_text"] == "Plants make food using sunlight\nAnimals breathe out carbon dioxide"
    assert (by_q["Q1"]["correct"], by_q["Q1"]["reason"]) == (False, "absorbed_Q2")
    assert (by_q["Q2"]["detected"], by_q["Q2"]["reason"]) == (False, "missed_answer")
    assert s["mapping"]["accuracy"] == 0.0
    # and the pipeline itself no longer presents Q1 as a confident match
    assert by_q["Q1"]["mapping_confidence"] == 0.5


def test_absorption_judgement_needs_most_of_the_other_answer():
    expected = {"Q1": "Plants make food using sunlight", "Q2": "Animals breathe out carbon dioxide"}
    absorbed_tail = metrics.judge_mapping(expected, {"Q1": "Plants make food using sunlight Animals breathe out carbn dioxde",
                                                     "Q2": None})
    absorbed_head = metrics.judge_mapping(expected, {"Q1": "Animals breathe out carbon dioxide Plants make food using sunlight",
                                                     "Q2": None})
    a_word_or_two = metrics.judge_mapping(expected, {"Q1": "Plants make food using sunlight Animals", "Q2": None})
    noisy_own = metrics.judge_mapping(expected, {"Q1": "Plamts nake fod usin sunlite", "Q2": "Animals breathe out CO2"})
    assert absorbed_tail[0].reason == absorbed_head[0].reason == "absorbed_Q2"
    assert (a_word_or_two[0].correct, a_word_or_two[0].reason) == (True, "nearest_reference")
    assert [j.reason for j in noisy_own] == ["nearest_reference", "nearest_reference"]


def test_similar_answers_with_shared_words_are_not_mistaken_for_absorption():
    expected = {"Q1a": "Photosynthesis needs sunlight water and carbon dioxide",
                "Q1b": "Respiration needs glucose and oxygen and releases carbon dioxide"}
    judged = metrics.judge_mapping(expected, {"Q1a": "Photosynthesis needs sunlight water and carbon dioxide",
                                              "Q1b": "Respiration needs glucose and oxygen and releases carbon dioxid"})
    assert all(j.correct for j in judged)


def test_answers_spread_over_pdf_pages_are_merged_like_production(tmp_path):
    pdf = tmp_path / "sheets" / "P1.pdf"
    pdf.parent.mkdir(parents=True)
    Image.new("RGB", (60, 80), "white").save(pdf, save_all=True, append_images=[Image.new("RGB", (60, 80), "white")])
    entry = {"sample_id": "P1", "file": "sheets/P1.pdf", "answers": {"Q1": "first part\nsecond part"},
             "pages": [{"lines": ["Q1. first part"]}, {"lines": ["second part"]}]}
    dataset = load_dataset(write_manifest(tmp_path, [entry]))
    ocr = ScriptedOCR([ocr_page(["Q1. first part"]), ocr_page(["second part"])])
    s = run_benchmark(dataset, ocr)["samples"][0]
    assert s["status"] == "evaluated" and len(s["pages"]) == 2 and s["metrics"]["cer"] == 0.0
    answer = s["mapping"]["answers"][0]
    assert answer["mapped_text"] == "first part\nsecond part" and answer["correct"]


# ---- dataset validation ----------------------------------------------------------------------------------

@pytest.mark.parametrize("entry, problem", [
    ({"file": "sheets/S1.png", "pages": [{"lines": ["x"]}]}, "'sample_id'"),
    ({"sample_id": "Rahul Sharma", "file": "sheets/S1.png", "pages": [{"lines": ["x"]}]}, "'sample_id'"),
    ({"sample_id": "S1", "pages": [{"lines": ["x"]}]}, "'file'"),
    ({"sample_id": "S1", "file": "sheets/absent.png", "pages": [{"lines": ["x"]}]}, "not found"),
    ({"sample_id": "S1", "file": "../outside.png", "pages": [{"lines": ["x"]}]}, "inside the dataset folder"),
    ({"sample_id": "S1", "file": "sheets/S1.gif", "pages": [{"lines": ["x"]}]}, "must be one of"),
    ({"sample_id": "S1", "file": "sheets/S1.png"}, "'pages'"),
    ({"sample_id": "S1", "file": "sheets/S1.png", "pages": [{"lines": ["", "  "]}]}, "transcription is empty"),
    ({"sample_id": "S1", "file": "sheets/S1.png", "pages": [{"text": "x"}]}, "'lines' must be a list"),
    ({"sample_id": "S1", "file": "sheets/S1.png", "pages": [{"lines": ["x"]}], "answers": ["x"]}, "'answers'"),
    ({"sample_id": "S1", "file": "sheets/S1.png", "pages": [{"lines": ["x"]}], "answers": {"Q1": 5}}, "answer Q1"),
    ({"sample_id": "S1", "file": "sheets/S1.png", "pages": [{"lines": ["x"]}], "answers": {"Q1": "a", "1": "b"}},
     "repeats question Q1"),
    ({"sample_id": "S1", "file": "sheets/S1.png", "pages": [{"lines": ["x"]}], "answers": {"Q1": ""}}, "every expected answer is empty"),
    ({"sample_id": "S1", "file": "sheets/S1.png", "pages": [{"lines": ["x"]}], "verified_by": 3}, "'verified_by'"),
    ("not an object", "JSON object"),
])
def test_invalid_entries_are_reported_and_skipped_not_dropped(tmp_path, entry, problem):
    write_image(tmp_path / "sheets" / "S1.png")
    write_image(tmp_path / "sheets" / "S1.gif")
    write_image(tmp_path / "outside.png")
    write_image(tmp_path / "sheets" / "ok.png")
    dataset_dir = tmp_path
    manifest = write_manifest(dataset_dir, [entry, sample("ok", ["fine"], "sheets/ok.png")])
    if entry is not None and isinstance(entry, dict) and entry.get("file") == "../outside.png":
        dataset_dir = tmp_path / "ds"  # put the manifest one level down so ../outside.png escapes it
        dataset_dir.mkdir()
        write_image(dataset_dir / "sheets" / "ok.png")
        manifest = write_manifest(dataset_dir, [entry, sample("ok", ["fine"], "sheets/ok.png")])

    ocr = ScriptedOCR([ocr_page(["fine"])])  # only the valid entry may reach OCR
    result = run_benchmark(load_dataset(manifest), ocr)
    bad, good = result["samples"]
    assert bad["status"] == "invalid" and any(problem in reason for reason in bad["reasons"]), bad["reasons"]
    assert bad["metrics"] is None and good["status"] == "evaluated" and ocr.pages == []
    assert result["summary"]["counts"] == {"entries": 2, "evaluated": 1, "failed": 0, "invalid": 1,
                                           "with_mapping_ground_truth": 0, "verified_transcriptions": 0}
    assert result["summary"]["skipped"] == [{"sample_id": bad["sample_id"], "status": "invalid", "reasons": bad["reasons"]}]


def test_page_count_mismatch_is_invalid(tmp_path):
    write_image(tmp_path / "sheets" / "S1.png")
    entry = {"sample_id": "S1", "file": "sheets/S1.png", "pages": [{"lines": ["a"]}, {"lines": ["b"]}]}
    ocr = ScriptedOCR([])
    s = run_benchmark(load_dataset(write_manifest(tmp_path, [entry])), ocr)["samples"][0]
    assert s["status"] == "invalid" and "1 page(s) but the ground truth has 2" in s["reasons"][0]


@pytest.mark.parametrize("change, message", [
    ({"schema_version": 2}, "schema_version"),
    ({"dataset_id": "my data/set"}, "dataset_id"),
    ({"provenance": "real"}, "provenance"),
    ({"samples": []}, "'samples'"),
    ({"description": 7}, "description"),
])
def test_unusable_manifests_are_refused(tmp_path, change, message):
    with pytest.raises(DatasetError, match=message):
        load_dataset(write_manifest(tmp_path, [sample("S1", ["x"])], **change))


def test_duplicate_ids_bad_json_and_missing_manifest_are_refused(tmp_path):
    with pytest.raises(DatasetError, match="unique"):
        load_dataset(write_manifest(tmp_path, [sample("S1", ["x"]), sample("S1", ["y"])]))
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(DatasetError, match="not valid UTF-8 JSON"):
        load_dataset(tmp_path / "broken.json")
    with pytest.raises(DatasetError, match="cannot read manifest"):
        load_dataset(tmp_path / "absent.json")


# ---- runner: failures, summary, reports ------------------------------------------------------------------

def _mixed_dataset(tmp_path: Path):
    for sid, shade in (("A", 250), ("B", 240), ("C", 230)):
        write_image(tmp_path / "sheets" / f"{sid}.png", shade)
    samples = [
        sample("A", LINES, answers=ANSWERS, verified_by="faculty-1"),
        sample("B", ["Q1. Gravity pulls objects down"], answers={"Q1": "Gravity pulls objects down"}),
        sample("C", ["Q1. Friction opposes motion"]),
        sample("D", ["never transcribed sheet"], file="sheets/missing.png"),
    ]
    return load_dataset(write_manifest(tmp_path, samples))


def _mixed_ocr() -> ScriptedOCR:
    return ScriptedOCR([ocr_page(LINES, conf=0.8), InvalidImageError("Uploaded file is not a valid image."),
                        ocr_page(["Q1. Friction opposes moton"], conf=0.6)])


def test_failures_are_counted_and_never_scored_as_success(tmp_path):
    result = run_benchmark(_mixed_dataset(tmp_path), _mixed_ocr())
    statuses = {s["sample_id"]: s["status"] for s in result["samples"]}
    assert statuses == {"A": "evaluated", "B": "failed", "C": "evaluated", "D": "invalid"}
    failed = result["samples"][1]
    assert failed["metrics"] is None and "InvalidImageError" in failed["reasons"][0]

    summary = result["summary"]
    assert summary["counts"] == {"entries": 4, "evaluated": 2, "failed": 1, "invalid": 1,
                                 "with_mapping_ground_truth": 1, "verified_transcriptions": 1}
    ev, inc = summary["evaluated"], summary["including_failures"]
    ref_a = len(metrics.normalize("\n".join(LINES)))
    ref_b = len(metrics.normalize("Q1. Gravity pulls objects down"))
    ref_c = len(metrics.normalize("Q1. Friction opposes motion"))
    assert ev["cer"] == round(1 / (ref_a + ref_c), 4)  # one dropped letter in C
    assert inc["cer"] == round((1 + ref_b) / (ref_a + ref_b + ref_c), 4)  # B's every character counts as an error
    assert ev["mapping_accuracy"] == 1.0 and ev["mapping_questions"] == 2
    assert inc["mapping_accuracy"] == round(2 / 3, 4)  # B's question counts as wrong
    assert ev["line_accuracy"] == round(2 / 3, 4) and inc["line_accuracy"] == round(2 / 4, 4)
    assert ev["mean_ocr_confidence"] == 0.7
    assert [s["sample_id"] for s in summary["skipped"]] == ["B", "D"]


def test_ocr_engine_unavailable_aborts_the_run(tmp_path):
    write_image(tmp_path / "sheets" / "S1.png")
    dataset = load_dataset(write_manifest(tmp_path, [sample("S1", ["x"])]))
    with pytest.raises(BenchmarkAborted, match="unavailable"):
        run_benchmark(dataset, ScriptedOCR([OCRUnavailableError("PaddleOCR is not installed.")]))


def test_reports_are_written_and_reproducible(tmp_path):
    dataset = _mixed_dataset(tmp_path / "data")
    first = write_reports(run_benchmark(dataset, _mixed_ocr()), tmp_path / "run1")
    second = write_reports(run_benchmark(dataset, _mixed_ocr()), tmp_path / "run2")
    for name, path in first.items():
        assert path.read_bytes() == second[name].read_bytes(), name

    results = json.loads(first["results.json"].read_text(encoding="utf-8"))
    assert results["dataset"]["provenance"] == "test-fixture" and results["ocr"]["engines"] == ["fake"]
    assert len(results["samples"][0]["file_sha256"]) == 64

    import csv
    with first["samples.csv"].open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["sample_id"], r["status"]) for r in rows] == [("A", "evaluated"), ("B", "failed"), ("C", "evaluated"), ("D", "invalid")]
    assert rows[0]["expected_text"] == "\n".join(LINES) and rows[0]["cer"] == "0.0" and rows[0]["ocr_confidence"] == "0.8"
    assert rows[1]["cer"] == "" and rows[1]["ocr_text"] == ""  # a failure has no score, not a zero
    with first["answers.csv"].open(encoding="utf-8") as fh:
        answers = list(csv.DictReader(fh))
    assert [(a["sample_id"], a["question_id"], a["correct"]) for a in answers] == [("A", "Q1", "true"), ("A", "Q2", "true")]

    summary = first["summary.md"].read_text(encoding="utf-8")
    assert "Test fixture, not a validation result" in summary
    assert "| 4 | 2 | 1 | 1 | 1 of 2 evaluated |" in summary
    assert "| B | failed |" in summary and "| D | invalid |" in summary


def test_genuine_dataset_summary_warns_about_small_samples(tmp_path):
    write_image(tmp_path / "sheets" / "S1.png")
    dataset = load_dataset(write_manifest(tmp_path, [sample("S1", ["x"])], provenance="genuine-handwriting"))
    paths = write_reports(run_benchmark(dataset, ScriptedOCR([ocr_page(["x"])])), tmp_path / "out")
    summary = paths["summary.md"].read_text(encoding="utf-8")
    assert "Test fixture" not in summary and "Only 1 sheet(s) were evaluated" in summary


# ---- command line --------------------------------------------------------------------------------------

@pytest.fixture
def production_ocr_faked(monkeypatch):
    """The CLI uses the production entry point, ocr_service.extract_text; give it a fake backend."""
    class Backend:
        def extract(self, image_bytes: bytes) -> OCRResult:
            return ocr_page(["Q1. Friction opposes motion"])
    monkeypatch.setattr(ocr_service, "_default_backend", Backend())
    ocr_service.clear_ocr_cache()
    yield
    ocr_service.clear_ocr_cache()


def test_cli_runs_the_production_ocr_entry_point(tmp_path, production_ocr_faked, capsys):
    write_image(tmp_path / "sheets" / "S1.png")
    manifest = write_manifest(tmp_path, [sample("S1", ["Q1. Friction opposes motion"]),
                                         sample("S2", ["x"], file="sheets/missing.png")])
    assert main(["--dataset", str(manifest), "--out", str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert "2 entries: 1 evaluated, 0 failed, 1 invalid" in printed and "S2: invalid" in printed
    results = json.loads((tmp_path / "out" / "results.json").read_text(encoding="utf-8"))
    assert results["ocr"]["entry_point"] == "backend.app.services.ocr_service.extract_text"
    assert results["samples"][0]["metrics"]["cer"] == 0.0

    assert main(["--dataset", str(manifest), "--out", str(tmp_path / "out"), "--strict"]) == 1
    assert main(["--dataset", str(tmp_path / "absent.json"), "--out", str(tmp_path / "out")]) == 2
    assert "cannot read manifest" in capsys.readouterr().err
