"""Runs the existing OCR pipeline over a benchmark dataset and scores it against the ground truth.

Each answer sheet goes through the same steps as ``submission_service.run_claimed_processing``:
PDF pages are rendered with ``pdf_utils.render_pdf_pages``, every page goes through
``ocr_service.extract_text`` (PaddleOCR, with the production preprocessing and settings), and
answers are mapped to questions with ``answer_mapping.AnswerSheetMapper``. Nothing is written to a
database and no LLM is called.

Every manifest entry ends in exactly one status:
- ``evaluated``: OCR ran (an empty OCR result is still evaluated, and scores as 100% deletions);
- ``failed``: the sheet could not be rendered or OCR raised; counted, never scored as a success;
- ``invalid``: the ground-truth entry is unusable (reasons listed); counted as skipped.
"""
import hashlib
import os
from importlib import metadata
from typing import Callable, Dict, List, Optional

from backend.app.services.answer_mapping import AnswerSheetMapper
from backend.app.services.ocr_service import OCRResult, OCRUnavailableError, extract_text, group_rows
from backend.app.services.pdf_utils import render_pdf_pages
from backend.benchmarks.handwriting import metrics
from backend.benchmarks.handwriting.dataset import Dataset, Sample

BENCHMARK_VERSION = "1"
# Environment settings that change what the OCR step produces (ocr_service reads these).
OCR_SETTINGS = ("OCR_LANG", "OCR_DEVICE", "OCR_VERSION", "OCR_ENABLE_MKLDNN", "OCR_USE_TEXTLINE_ORIENTATION",
                "OCR_AUTOCONTRAST", "OCR_DENOISE", "OCR_UPSCALE", "OCR_TARGET_LONG_SIDE")

OcrFn = Callable[[bytes], OCRResult]


class BenchmarkAborted(RuntimeError):
    """The environment cannot run the benchmark at all (e.g. PaddleOCR is not installed)."""


def _rate(counts: metrics.ErrorCounts) -> Optional[float]:
    return None if counts.rate is None else round(counts.rate, 4)


def _ratio(numerator: int, denominator: int) -> Optional[float]:
    return round(numerator / denominator, 4) if denominator else None


def _package_version(name: str) -> Optional[str]:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _base(sample: Sample) -> Dict:
    return {"sample_id": sample.sample_id, "status": None, "reasons": [], "file": sample.file_label,
            "file_sha256": None, "transcribed_by": sample.transcribed_by, "verified_by": sample.verified_by,
            "expected_text": "\n".join("\n".join(lines) for lines in sample.pages), "ocr_text": None,
            "ocr_engine": None, "ocr_confidence": None, "metrics": None, "pages": [], "mapping": None}


def _page_counts(expected_lines: List[str], ocr: OCRResult) -> Dict:
    expected = "\n".join(expected_lines)
    rows = [" ".join(box.text for box in row) for row in group_rows(ocr.lines)]
    return {
        "chars": metrics.char_errors(expected, ocr.text), "words": metrics.word_errors(expected, ocr.text),
        "chars_strict": metrics.char_errors(expected, ocr.text, "strict"),
        "words_strict": metrics.word_errors(expected, ocr.text, "strict"),
        "lines": metrics.match_lines(expected_lines, rows), "rows": rows,
    }


def _sum(pages: List[Dict], key: str) -> metrics.ErrorCounts:
    return metrics.ErrorCounts(sum(p[key].edits for p in pages), sum(p[key].ref_len for p in pages))


def evaluate_sample(sample: Sample, ocr_fn: OcrFn = extract_text) -> Dict:
    result = _base(sample)
    if not sample.valid:
        result.update(status="invalid", reasons=list(sample.problems))
        return result

    content = sample.file.read_bytes()
    result["file_sha256"] = hashlib.sha256(content).hexdigest()
    try:
        images = render_pdf_pages(content) if sample.file.suffix.lower() == ".pdf" else [content]
    except Exception as exc:  # an unreadable PDF is a pipeline failure on this sheet, not a skip
        result.update(status="failed", reasons=[f"could not render the PDF: {type(exc).__name__}: {exc}"])
        return result
    if len(images) != len(sample.pages):
        result.update(status="invalid", reasons=[
            f"the answer sheet has {len(images)} page(s) but the ground truth has {len(sample.pages)}"])
        return result

    mapper = AnswerSheetMapper(list(sample.answers) if sample.answers else None)
    ocr_pages: List[OCRResult] = []
    try:
        for page_no, image in enumerate(images, start=1):
            ocr = ocr_fn(image)
            ocr_pages.append(ocr)
            mapper.add_page(page_no, ocr)
    except OCRUnavailableError as exc:
        raise BenchmarkAborted(f"OCR engine unavailable: {exc}") from exc
    except Exception as exc:  # e.g. InvalidImageError; recorded per sheet, never scored as a success
        result.update(status="failed", reasons=[f"OCR failed on page {len(ocr_pages) + 1}: {type(exc).__name__}: {exc}"])
        return result

    pages = [_page_counts(lines, ocr) for lines, ocr in zip(sample.pages, ocr_pages)]
    chars, words = _sum(pages, "chars"), _sum(pages, "words")
    chars_strict, words_strict = _sum(pages, "chars_strict"), _sum(pages, "words_strict")
    matched = sum(p["lines"].matched for p in pages)
    expected_lines = sum(p["lines"].expected for p in pages)
    result.update(
        status="evaluated",
        ocr_text="\n".join(ocr.text for ocr in ocr_pages),
        ocr_engine=ocr_pages[0].engine,
        # same aggregate production stores as Submission.ocr_confidence: the mean of the page means
        ocr_confidence=round(sum(o.mean_confidence for o in ocr_pages) / len(ocr_pages), 4),
        metrics={
            "cer": _rate(chars), "wer": _rate(words), "cer_strict": _rate(chars_strict), "wer_strict": _rate(words_strict),
            "char_edits": chars.edits, "ref_chars": chars.ref_len, "word_edits": words.edits, "ref_words": words.ref_len,
            "char_edits_strict": chars_strict.edits, "ref_chars_strict": chars_strict.ref_len,
            "word_edits_strict": words_strict.edits, "ref_words_strict": words_strict.ref_len,
            "lines_expected": expected_lines, "lines_matched": matched, "ocr_rows": sum(p["lines"].ocr_rows for p in pages),
            "line_accuracy": _ratio(matched, expected_lines),
        },
        pages=[{"page": n, "expected_lines": lines, "ocr_text": ocr.text, "ocr_rows": p["rows"],
                "ocr_confidence": ocr.mean_confidence, "cer": _rate(p["chars"]), "wer": _rate(p["words"]),
                "line_accuracy": p["lines"].accuracy if p["lines"].accuracy is None else round(p["lines"].accuracy, 4)}
               for n, (lines, ocr, p) in enumerate(zip(sample.pages, ocr_pages, pages), start=1)],
    )
    if sample.answers:
        result["mapping"] = _mapping(sample.answers, mapper)
    return result


def _mapping(expected: Dict[str, str], mapper: AnswerSheetMapper) -> Dict:
    found = mapper.answers()
    judgements = metrics.judge_mapping(expected, {qid: found[qid].text if qid in found else None for qid in expected})
    answers = []
    for j in judgements:
        a = found.get(j.question_id)
        answers.append({
            "question_id": j.question_id, "expected_text": expected[j.question_id],
            "mapped_text": a.text if a else None, "detected": a is not None, "correct": j.correct, "reason": j.reason,
            "answer_cer": None if a is None else (_rate(metrics.char_errors(expected[j.question_id], a.text))),
            "ocr_confidence": a.ocr_confidence if a else None, "mapping_confidence": a.mapping_confidence if a else None,
        })
    correct = sum(j.correct for j in judgements)
    return {"questions": len(judgements), "correct": correct, "accuracy": _ratio(correct, len(judgements)),
            "answers": answers}


def _summary(dataset: Dataset, samples: List[Dict]) -> Dict:
    by_status = {status: [s for s in samples if s["status"] == status] for status in ("evaluated", "failed", "invalid")}
    evaluated, failed = by_status["evaluated"], by_status["failed"]
    ref_by_id = {s.sample_id: s for s in dataset.samples}

    def total(key: str, rows=evaluated) -> int:
        return sum(r["metrics"][key] for r in rows)

    def macro(key: str) -> Optional[float]:
        values = [r["metrics"][key] for r in evaluated if r["metrics"][key] is not None]
        return round(sum(values) / len(values), 4) if values else None

    mapped = [r["mapping"] for r in evaluated if r["mapping"]]
    map_q, map_ok = sum(m["questions"] for m in mapped), sum(m["correct"] for m in mapped)
    # A failed sheet is scored as if OCR had returned nothing: every reference character, word, line and
    # expected answer counts as an error. Failure is never a success.
    fail_chars = fail_words = fail_lines = fail_q = 0
    for r in failed:
        sample = ref_by_id[r["sample_id"]]
        for lines in sample.pages:
            text = "\n".join(lines)
            fail_chars += metrics.char_errors(text, "").ref_len
            fail_words += metrics.word_errors(text, "").ref_len
            fail_lines += metrics.match_lines(lines, []).expected
        fail_q += len(sample.answers or {})

    return {
        "counts": {"entries": len(samples), **{status: len(rows) for status, rows in by_status.items()},
                   "with_mapping_ground_truth": len(mapped),
                   "verified_transcriptions": sum(1 for r in evaluated if r["verified_by"])},
        "evaluated": {
            "cer": _ratio(total("char_edits"), total("ref_chars")), "cer_macro": macro("cer"),
            "wer": _ratio(total("word_edits"), total("ref_words")), "wer_macro": macro("wer"),
            "cer_strict": _ratio(total("char_edits_strict"), total("ref_chars_strict")),
            "wer_strict": _ratio(total("word_edits_strict"), total("ref_words_strict")),
            "line_accuracy": _ratio(total("lines_matched"), total("lines_expected")),
            "lines_expected": total("lines_expected"),
            "mapping_accuracy": _ratio(map_ok, map_q), "mapping_questions": map_q,
            "mean_ocr_confidence": (round(sum(r["ocr_confidence"] for r in evaluated) / len(evaluated), 4)
                                    if evaluated else None),
        },
        "including_failures": {
            "cer": _ratio(total("char_edits") + fail_chars, total("ref_chars") + fail_chars),
            "wer": _ratio(total("word_edits") + fail_words, total("ref_words") + fail_words),
            "line_accuracy": _ratio(total("lines_matched"), total("lines_expected") + fail_lines),
            "mapping_accuracy": _ratio(map_ok, map_q + fail_q),
        },
        "skipped": [{"sample_id": r["sample_id"], "status": r["status"], "reasons": r["reasons"]}
                    for r in samples if r["status"] != "evaluated"],
    }


def run_benchmark(dataset: Dataset, ocr_fn: OcrFn = extract_text) -> Dict:
    """Evaluate every sample and return the full, JSON-serialisable result. Deterministic for a given
    dataset, OCR engine and settings: no timestamps, sample order follows the manifest."""
    samples = [evaluate_sample(sample, ocr_fn) for sample in dataset.samples]
    return {
        "benchmark": {"name": "snaptix-handwriting-validation", "version": BENCHMARK_VERSION,
                      "normalizations": list(metrics.NORMALIZATIONS), "headline_normalization": "normalized"},
        "dataset": {"dataset_id": dataset.dataset_id, "provenance": dataset.provenance,
                    "description": dataset.description, "manifest_sha256": dataset.manifest_sha256},
        "ocr": {"entry_point": f"{ocr_fn.__module__}.{getattr(ocr_fn, '__qualname__', type(ocr_fn).__name__)}",
                "engines": sorted({s["ocr_engine"] for s in samples if s["ocr_engine"]}),
                "packages": {name: _package_version(name) for name in ("paddleocr", "paddlepaddle")},
                "settings": {name: os.getenv(name) for name in OCR_SETTINGS}},
        "summary": _summary(dataset, samples),
        "samples": samples,
    }
