"""Loads and validates a handwriting benchmark dataset (``manifest.json`` + answer-sheet files).

The format is documented in docs/handwriting-validation.md. Problems with the manifest as a whole
raise ``DatasetError``. Problems with one entry mark that sample invalid (``Sample.problems``) so the
run reports it as skipped, with the reason, instead of silently dropping it.
"""
import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from backend.app.services.segmentation_service import normalize_question_id

SCHEMA_VERSION = 1
PROVENANCES = ("test-fixture", "genuine-handwriting")
SUPPORTED_EXTENSIONS = (".pdf", ".png", ".jpg", ".jpeg")  # what the upload endpoint accepts
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


class DatasetError(ValueError):
    """The manifest cannot be used at all."""


@dataclass
class Sample:
    index: int  # position in the manifest, for messages about entries without a usable id
    sample_id: str
    file: Optional[Path] = None  # resolved path of the answer sheet
    file_label: str = ""  # the path as written in the manifest (reports never show local absolute paths)
    pages: List[List[str]] = field(default_factory=list)  # expected lines, per page
    answers: Optional[Dict[str, str]] = None  # normalized question id -> expected answer text ("" = unanswered)
    transcribed_by: str = ""
    verified_by: str = ""
    notes: str = ""
    problems: List[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not self.problems


@dataclass
class Dataset:
    dataset_id: str
    provenance: str
    description: str
    manifest_sha256: str
    samples: List[Sample]


def _text(value, what: str, problems: List[str]) -> Optional[str]:
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return "\n".join(value)
    problems.append(f"{what} must be a string or a list of strings")
    return None


def _optional_str(entry: dict, key: str, problems: List[str]) -> str:
    value = entry.get(key, "")
    if not isinstance(value, str):
        problems.append(f"'{key}' must be a string")
        return ""
    return value.strip()


def _parse_sample(index: int, entry, root: Path) -> Sample:
    if not isinstance(entry, dict):
        return Sample(index, f"#{index + 1}", problems=["entry must be a JSON object"])
    problems: List[str] = []
    raw_id = entry.get("sample_id")
    if isinstance(raw_id, str) and _ID_RE.match(raw_id):
        sample_id = raw_id
    else:
        sample_id = f"#{index + 1}"
        problems.append("'sample_id' must be 1-64 letters, digits, '.', '_' or '-' (an opaque code, never a name or roll number)")
    sample = Sample(index, sample_id)

    raw_file = entry.get("file")
    if not isinstance(raw_file, str) or not raw_file.strip():
        problems.append("'file' (path of the answer sheet, relative to the manifest) is required")
    else:
        sample.file_label = raw_file
        relative = Path(raw_file)
        resolved = (root / relative).resolve()
        if relative.is_absolute() or not resolved.is_relative_to(root):
            problems.append(f"'file' must be a path inside the dataset folder: {raw_file}")
        elif resolved.suffix.lower() not in SUPPORTED_EXTENSIONS:
            problems.append(f"'file' must be one of {', '.join(SUPPORTED_EXTENSIONS)}: {raw_file}")
        elif not resolved.is_file():
            problems.append(f"answer sheet not found: {raw_file}")
        else:
            sample.file = resolved

    pages = entry.get("pages")
    if not isinstance(pages, list) or not pages:
        problems.append("'pages' must be a non-empty list, one {\"lines\": [...]} object per page")
    else:
        for page_no, page in enumerate(pages, start=1):
            lines = page.get("lines") if isinstance(page, dict) else None
            if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
                problems.append(f"page {page_no}: 'lines' must be a list of strings")
            elif not any(line.strip() for line in lines):
                problems.append(f"page {page_no}: the expected transcription is empty")
            else:
                sample.pages.append(lines)

    if "answers" in entry:
        answers = entry["answers"]
        if not isinstance(answers, dict) or not answers:
            problems.append("'answers' must be a non-empty object of question id -> expected answer text")
        else:
            sample.answers = {}
            for raw_qid, value in answers.items():
                qid = normalize_question_id(raw_qid)
                text = _text(value, f"answer {raw_qid}", problems)
                if qid in sample.answers:
                    problems.append(f"answers: '{raw_qid}' repeats question {qid}")
                elif text is not None:
                    sample.answers[qid] = text
            if not any(text.strip() for text in sample.answers.values()):
                problems.append("answers: every expected answer is empty; nothing to map")

    sample.transcribed_by = _optional_str(entry, "transcribed_by", problems)
    sample.verified_by = _optional_str(entry, "verified_by", problems)
    sample.notes = _optional_str(entry, "notes", problems)
    sample.problems = problems
    return sample


def load_dataset(manifest_path) -> Dataset:
    path = Path(manifest_path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise DatasetError(f"cannot read manifest {path}: {exc.strerror or exc}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatasetError(f"manifest {path} is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise DatasetError("manifest must be a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise DatasetError(f"'schema_version' must be {SCHEMA_VERSION}")
    dataset_id = data.get("dataset_id")
    if not isinstance(dataset_id, str) or not _ID_RE.match(dataset_id):
        raise DatasetError("'dataset_id' must be 1-64 letters, digits, '.', '_' or '-'")
    provenance = data.get("provenance")
    if provenance not in PROVENANCES:
        raise DatasetError(f"'provenance' must be one of {', '.join(PROVENANCES)}")
    description = data.get("description", "")
    if not isinstance(description, str):
        raise DatasetError("'description' must be a string")
    entries = data.get("samples")
    if not isinstance(entries, list) or not entries:
        raise DatasetError("'samples' must be a non-empty list")

    root = path.parent.resolve()
    samples = [_parse_sample(i, entry, root) for i, entry in enumerate(entries)]
    seen: Dict[str, int] = {}
    for sample in samples:
        if sample.sample_id.startswith("#"):
            continue
        if sample.sample_id in seen:
            raise DatasetError(f"sample_id '{sample.sample_id}' is used by entries {seen[sample.sample_id] + 1} "
                               f"and {sample.index + 1}; ids must be unique")
        seen[sample.sample_id] = sample.index
    return Dataset(dataset_id=dataset_id, provenance=provenance, description=description.strip(),
                   manifest_sha256=hashlib.sha256(raw).hexdigest(), samples=samples)
