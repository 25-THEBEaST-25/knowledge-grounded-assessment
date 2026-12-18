"""Writes a benchmark result as results.json, samples.csv, answers.csv and summary.md.

All four are byte-for-byte reproducible for the same result (no timestamps, fixed column order).
"""
import csv
import json
from pathlib import Path
from typing import Dict, List, Optional

SAMPLE_COLUMNS = ["sample_id", "status", "reasons", "file", "file_sha256", "verified_by", "ocr_engine",
                  "ocr_confidence", "cer", "wer", "cer_strict", "wer_strict", "char_edits", "ref_chars", "word_edits",
                  "ref_words", "lines_expected", "lines_matched", "ocr_rows", "line_accuracy", "mapping_questions",
                  "mapping_correct", "mapping_accuracy", "expected_text", "ocr_text"]
ANSWER_COLUMNS = ["sample_id", "question_id", "detected", "correct", "reason", "answer_cer", "ocr_confidence",
                  "mapping_confidence", "expected_text", "mapped_text"]
_METRIC_COLUMNS = ["cer", "wer", "cer_strict", "wer_strict", "char_edits", "ref_chars", "word_edits", "ref_words",
                   "lines_expected", "lines_matched", "ocr_rows", "line_accuracy"]


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def sample_rows(result: Dict) -> List[Dict[str, str]]:
    rows = []
    for s in result["samples"]:
        m, mapping = s["metrics"] or {}, s["mapping"] or {}
        row = {"sample_id": s["sample_id"], "status": s["status"], "reasons": "; ".join(s["reasons"]),
               "file": s["file"], "file_sha256": s["file_sha256"], "verified_by": s["verified_by"],
               "ocr_engine": s["ocr_engine"], "ocr_confidence": s["ocr_confidence"],
               **{key: m.get(key) for key in _METRIC_COLUMNS},
               "mapping_questions": mapping.get("questions"), "mapping_correct": mapping.get("correct"),
               "mapping_accuracy": mapping.get("accuracy"),
               "expected_text": s["expected_text"], "ocr_text": s["ocr_text"]}
        rows.append({key: _cell(row[key]) for key in SAMPLE_COLUMNS})
    return rows


def answer_rows(result: Dict) -> List[Dict[str, str]]:
    return [{key: _cell({"sample_id": s["sample_id"], **a}[key]) for key in ANSWER_COLUMNS}
            for s in result["samples"] if s["mapping"] for a in s["mapping"]["answers"]]


def _write_csv(path: Path, columns: List[str], rows: List[Dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def summary_markdown(result: Dict) -> str:
    ds, summary = result["dataset"], result["summary"]
    counts, ev, inc = summary["counts"], summary["evaluated"], summary["including_failures"]
    out = [f"# Handwriting benchmark: {ds['dataset_id']}", ""]
    if ds["provenance"] == "test-fixture":
        out += ["> **Test fixture, not a validation result.** This dataset is declared `test-fixture`: the figures",
                "> below check that the benchmark works. They say nothing about how accurately SNAPTIX reads",
                "> real handwriting.", ""]
    else:
        out += ["> Dataset declared `genuine-handwriting`. These figures describe this dataset only, with the OCR",
                "> engine and settings listed below; they are not a general accuracy claim.", ""]
        if counts["evaluated"] < 30:
            out += [f"> Only {counts['evaluated']} sheet(s) were evaluated. Treat every figure as indicative; the",
                    "> planned validation needs 30-50 faculty-verified sheets.", ""]
    if ds["description"]:
        out += [ds["description"], ""]
    out += [
        "## Samples", "",
        "| Manifest entries | Evaluated | Failed (OCR or rendering) | Invalid (skipped) | Verified transcriptions |",
        "|---|---|---|---|---|",
        f"| {counts['entries']} | {counts['evaluated']} | {counts['failed']} | {counts['invalid']} | "
        f"{counts['verified_transcriptions']} of {counts['evaluated']} evaluated |", "",
        "## Results", "",
        "Rates are corpus-level (total edits / total reference length) on normalized text, unless noted.", "",
        "| Metric | Evaluated sheets only | Failed sheets counted as empty output |", "|---|---|---|",
        f"| Character error rate (CER) | {_pct(ev['cer'])} | {_pct(inc['cer'])} |",
        f"| Word error rate (WER) | {_pct(ev['wer'])} | {_pct(inc['wer'])} |",
        f"| CER, case and punctuation kept | {_pct(ev['cer_strict'])} | |",
        f"| WER, case and punctuation kept | {_pct(ev['wer_strict'])} | |",
        f"| Mean per-sheet CER | {_pct(ev['cer_macro'])} | |",
        f"| Exact line match ({ev['lines_expected']} expected lines) | {_pct(ev['line_accuracy'])} | {_pct(inc['line_accuracy'])} |",
        f"| Answer-to-question mapping ({ev['mapping_questions']} questions, "
        f"{counts['with_mapping_ground_truth']} sheets) | {_pct(ev['mapping_accuracy'])} | {_pct(inc['mapping_accuracy'])} |",
        f"| Mean OCR confidence (engine's own estimate) | {_pct(ev['mean_ocr_confidence'])} | |", "",
        "Lower is better for CER and WER; higher is better for line match and mapping. Definitions and",
        "normalization rules: docs/handwriting-validation.md.", "",
    ]
    if summary["skipped"]:
        out += ["## Not evaluated", "", "| Sample | Status | Reason |", "|---|---|---|"]
        out += [f"| {s['sample_id']} | {s['status']} | {_md('; '.join(s['reasons']))} |" for s in summary["skipped"]]
        out.append("")
    out += ["## Per sheet", "", "| Sample | CER | WER | Line match | Mapping | OCR confidence | Verified |",
            "|---|---|---|---|---|---|---|"]
    for s in result["samples"]:
        if s["status"] != "evaluated":
            continue
        m, mapping = s["metrics"], s["mapping"]
        mapped = f"{mapping['correct']}/{mapping['questions']}" if mapping else "n/a"
        out.append(f"| {s['sample_id']} | {_pct(m['cer'])} | {_pct(m['wer'])} | {m['lines_matched']}/{m['lines_expected']} | "
                   f"{mapped} | {_pct(s['ocr_confidence'])} | {'yes' if s['verified_by'] else 'no'} |")
    ocr = result["ocr"]
    settings = ", ".join(f"{k}={v}" for k, v in ocr["settings"].items() if v is not None) or "all defaults"
    packages = ", ".join(f"{k} {v or 'not installed'}" for k, v in ocr["packages"].items())
    out += ["", "## Reproducibility", "",
            f"- Benchmark version {result['benchmark']['version']}; manifest SHA-256 `{ds['manifest_sha256']}`",
            f"- OCR entry point `{ocr['entry_point']}`; engine(s): {', '.join(ocr['engines']) or 'none ran'}",
            f"- Packages: {packages}", f"- OCR settings: {settings}",
            "- Per-sheet file hashes are in results.json and samples.csv.", ""]
    return "\n".join(out)


def write_reports(result: Dict, out_dir) -> Dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {name: out / name for name in ("results.json", "samples.csv", "answers.csv", "summary.md")}
    paths["results.json"].write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _write_csv(paths["samples.csv"], SAMPLE_COLUMNS, sample_rows(result))
    _write_csv(paths["answers.csv"], ANSWER_COLUMNS, answer_rows(result))
    paths["summary.md"].write_text(summary_markdown(result), encoding="utf-8")
    return paths
