# Handwriting validation benchmark

> **Status (December 2026): the benchmark is built; no handwriting validation has been done yet.**
> SNAPTIX has no measured accuracy on real handwriting. Every figure produced so far comes from test
> fixtures or from a single photo with an unverified transcription, and none of it is an accuracy result.
> The validation on 30–50 faculty-verified answer sheets described under [Planned validation](#planned-validation)
> has not started.

## Why this benchmark exists

SNAPTIX marks handwritten answer sheets in three steps: OCR reads the page, segmentation splits the text
into answers by question markers (`Q1(a)`, `Ans 2`, ...), and only then are the answers evaluated against the
rubric. A wrong mark can come from any step. Evaluation is already tested deterministically; this benchmark
measures the first two steps against text a person has checked:

- **OCR accuracy**: how close the extracted text is to what is written on the page.
- **Answer mapping**: whether each answer ends up under the right question.

It runs the production code, not a copy. PDF pages are rendered by `pdf_utils.render_pdf_pages`, each page goes
through `ocr_service.extract_text` (PaddleOCR with the production preprocessing and settings), and answers are
mapped by `answer_mapping.AnswerSheetMapper`, which `submission_service.run_claimed_processing` also uses to
build `student_responses`. Nothing is written to a database and no LLM is called.

## Dataset structure

A dataset is a folder with a `manifest.json` and the answer-sheet files it lists:

```text
datasets/handwriting/pilot-2027/      # ignored by git: real sheets never enter the repository
├── manifest.json
└── sheets/
    ├── HW-0001.jpg
    └── HW-0002.pdf
```

```json
{
  "schema_version": 1,
  "dataset_id": "pilot-2027",
  "provenance": "genuine-handwriting",
  "description": "Biology internal test, consenting students, transcriptions checked by two faculty.",
  "samples": [
    {
      "sample_id": "HW-0001",
      "file": "sheets/HW-0001.jpg",
      "pages": [
        {"lines": ["Q1. Photosynthesis is the process by which", "plants make food.",
                   "Q2. Respiration releases energy."]}
      ],
      "answers": {
        "Q1": "Photosynthesis is the process by which\nplants make food.",
        "Q2": "Respiration releases energy.",
        "Q3": ""
      },
      "transcribed_by": "TA-2",
      "verified_by": "FAC-1",
      "notes": "Blue ink, phone photo"
    }
  ]
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| `schema_version` | yes | Always `1` |
| `dataset_id` | yes | 1–64 letters, digits, `.`, `_`, `-` |
| `provenance` | yes | `genuine-handwriting` or `test-fixture`. A `test-fixture` report is headed "not a validation result" |
| `description` | no | Free text shown at the top of the summary |
| `samples[].sample_id` | yes | Opaque code, 1–64 letters, digits, `.`, `_`, `-`. **Never** a name, roll number or exam seat number |
| `samples[].file` | yes | Path of the sheet relative to the manifest: `.pdf`, `.png`, `.jpg` or `.jpeg`. Must stay inside the folder |
| `samples[].pages` | yes | One `{"lines": [...]}` per page, in order: the expected transcription, line by line as written. The page count must equal the file's |
| `samples[].answers` | no | Question id → the expected answer text (a string, or a list of lines). `""` means the question was not answered. Enables the mapping metric |
| `samples[].transcribed_by`, `verified_by` | no | Role codes or initials of staff, never students. The summary counts how many transcriptions are verified |
| `samples[].notes` | no | Free text for whoever reads the manifest. Not in the reports |

Question ids are normalized the way the pipeline normalizes them (`Q1(a)`, `q1a` and `1a` all become `Q1a`).
List in `answers` exactly the subquestions the assessment expects: they play the role of the approved
subquestions, and the pipeline uses them to decide which markers count.

The format is versioned so that fields can be added later (for example, per-answer bounding boxes) without
breaking existing datasets.

## Adding manually transcribed samples

1. Collect the sheet only with consent and remove identity first: crop or mask names, roll and seat numbers,
   signatures and exam slips. Keep the key that links sample ids to students off the dataset folder, or
   destroy it.
2. Name the file with a new opaque id (`HW-0042.jpg`) and put it under `sheets/`.
3. Transcribe exactly what is written, not what was meant: keep spelling mistakes, crossed-out words that are
   still legible, and the student's own question markers. Write `[illegible]` for a word nobody can read, and
   decide once, for the whole dataset, how to record struck-out text.
4. Put one string per written line in `pages[].lines`, and each answer's text under its question in `answers`.
5. A second person checks the transcription against the sheet and adds their code as `verified_by`.
6. Run the benchmark with `--strict` to make sure no entry is rejected.

Real datasets live under `datasets/handwriting/`, which `.gitignore` keeps out of the repository. Share them
only through the department's approved storage, never by committing them.

## Running the benchmark

From the repository root, in an environment with PaddleOCR installed (`backend/requirements.txt`):

```bash
python -m backend.benchmarks.handwriting \
    --dataset datasets/handwriting/pilot-2027/manifest.json \
    --out benchmark-results/pilot-2027
```

- The OCR settings are the production environment variables (`OCR_LANG`, `OCR_VERSION`, `OCR_AUTOCONTRAST`,
  `OCR_UPSCALE`, `OCR_TARGET_LONG_SIDE`, `OCR_DENOISE`, ...). Their values are recorded in the report. The first
  run downloads the PP-OCR models.
- `--strict` exits with status 1 if any sheet failed or any entry was invalid. Status 2 means nothing was
  evaluated: the manifest was unusable or PaddleOCR is unavailable.
- `benchmark-results/` is ignored by git, because reports repeat the transcriptions.

The output folder gets four files:

| File | Contents |
| --- | --- |
| `results.json` | Everything: dataset and OCR configuration, summary, and per sheet the expected and OCR text, per-page rows, metrics, confidences and per-answer mapping |
| `samples.csv` | One row per manifest entry: status, reasons, file hash, CER, WER, strict variants, edit counts, line match, mapping, OCR confidence, expected and OCR text |
| `answers.csv` | One row per expected answer: detected, correct, reason, answer CER, OCR and mapping confidence, expected and mapped text |
| `summary.md` | A short human-readable report for the project report |

The reports contain no timestamps, so the same dataset, OCR engine and settings give byte-identical files.
That is tested with a scripted OCR engine. With the real engine, two separate runs on the same machine (CPU,
PaddleOCR 3.7.0, PaddlePaddle 3.3.1) also gave byte-identical reports. Identical output across machines has
not been checked, so the summary records the PaddleOCR and PaddlePaddle versions and the settings.

### Tests

```bash
python -m pytest -q backend/tests/test_handwriting_benchmark.py backend/tests/test_missing_question_marker.py
SNAPTIX_RUN_PADDLE_TESTS=1 python -m pytest -q -s backend/tests/test_handwriting_benchmark_paddle.py
```

The first command uses a scripted OCR engine and runs in CI. The second needs PaddleOCR. It runs the real
engine on `backend/handwriting_test.JPG` and checks only that a complete report comes out. Its transcription was
typed while building the benchmark and is unverified, so it asserts no accuracy.

## How the metrics are calculated

### Normalization

Text is compared after one of two normalizations:

| Step | `normalized` (headline figures) | `strict` |
| --- | --- | --- |
| Unicode | NFKC (folds ligatures and full-width forms) | NFC |
| Case | Case-folded | Kept |
| Punctuation | Every Unicode punctuation character (category P*) deleted: `. , ; : ! ? ' " ( ) - – —` and so on | Kept |
| Whitespace | Every run of spaces, tabs and line breaks becomes one space; ends trimmed | Same |

Symbols that carry meaning in answers (`+ = < > %`, digits, `CO2`) are kept by both. Deleting punctuation
joins hyphenated words (`carbon-dioxide` → `carbondioxide`) on both sides of the comparison alike.
Line breaks count as single spaces, so a line wrapped differently is not an error, but words in the wrong
order are.

### Metrics

| Metric | Definition |
| --- | --- |
| **CER** | Levenshtein distance between the expected and OCR text in characters (insertions, deletions and substitutions each cost 1), divided by the number of expected characters |
| **WER** | The same over words (whitespace-separated tokens) |
| **Exact line match** | Share of expected lines reproduced exactly (after normalization) by an OCR row. PaddleOCR often splits one handwritten line into several boxes, so boxes on the same visual row are joined first, using the row grouping the OCR service uses for reading order (`ocr_service.group_rows`). Each OCR row can match one expected line; order is ignored here because CER and WER already penalize it |
| **Answer mapping** | Per expected question, whether the pipeline put the right text under it (below). Accuracy = correct / questions |
| **OCR confidence** | PaddleOCR's own estimate: per sheet the mean of the page means, exactly as stored in `submissions.ocr_confidence`. Reported next to the errors, never used in place of them |

Corpus-level rates divide the total edits by the total reference length over all evaluated sheets, so long
sheets weigh more. The mean per-sheet CER weighs every sheet equally. CER and WER can exceed 100% when the OCR
output is longer than the reference (for example, background text read as handwriting). A rate over an empty
reference is undefined and shown as `n/a`, never as 0.

**Answer-mapping rule** (`metrics.judge_mapping`), per expected question:

| Expected | Pipeline | Verdict |
| --- | --- | --- |
| Not answered (`""`) | Nothing detected | correct (`correctly_absent`) |
| Not answered | Text detected | wrong (`spurious_answer`) |
| Answered | Nothing detected | wrong (`missed_answer`) |
| Answered | Text that also holds most of another answer | wrong (`absorbed_<id>`) |
| Answered | Text strictly closer (normalized CER) to this answer than to every other answer | correct (`nearest_reference`) |
| Answered | Text closer to, or tied with, another answer | wrong (`closer_to_<id>`, `ambiguous_tie`) |

"Holds most of another answer" means the mapped text is closer, in character edits, to this answer joined
with the other one (in either order) than to this answer alone. That happens when roughly more than half of
the other answer is present. It catches a lost question marker: the unmarked answer stays inside the answer
before it, which must never count as a correct mapping. A sheet with a single expected question can only be
judged on detection, since there is nothing to confuse it with.

### Failed, invalid and empty results

Every manifest entry ends with exactly one status, and all three are counted in the summary:

- `evaluated`: OCR ran. **Empty OCR output is still evaluated** and scores CER = WER = 100% and no lines matched.
- `failed`: the PDF could not be rendered or OCR raised an error on the sheet. The sheet gets no score of its
  own. The summary shows every rate twice: over evaluated sheets only, and with each failed sheet counted as if
  OCR had returned nothing (all its characters, words and lines wrong, and all its questions wrongly mapped).
  A failure is never counted as a success.
- `invalid`: the ground-truth entry is unusable (missing file, empty transcription, page count different from
  the file's, an id that is not opaque, ...). It is skipped, and listed with the reason in the summary and CSV.

If PaddleOCR cannot be loaded at all, the run stops with status 2 instead of failing every sheet.

## Interpreting the results

- **CER** is the main OCR figure. Lower is better. As a reading aid only (these bands are general OCR
  experience, not thresholds measured for SNAPTIX): below about 5% the text is close to clean; at 10–20% a
  reader can still follow it, but individual keywords may be wrong. How much CER marking can tolerate has not
  been measured.
- **WER** is higher than CER for the same output, because a single wrong letter makes the whole word wrong.
  It is the closer proxy for "did the key terms survive".
- **Strict and normalized** figures differ by case and punctuation errors only. A large gap means the
  punctuation and capitals are poor while the words are mostly right.
- **Exact line match** is harsh: one wrong letter fails the line. It shows how often a line can be trusted
  without reading it.
- **Mapping accuracy** matters more than CER for marking: a perfectly read answer under the wrong question
  scores zero.
- **OCR confidence vs. CER**: if sheets with high confidence still have high CER, the confidence thresholds
  (`CONF_OCR_FLAG`) are not catching bad OCR and should be revisited.
- Report the failure-inclusive figures alongside the evaluated-only ones, and state the number of sheets.
  With fewer than 30 sheets the summary says the figures are only indicative.

## Limitations and threats to validity

- **No validation has been done.** The repository contains no faculty-verified handwriting. Test fixtures check
  the benchmark's mechanics only.
- **Page orientation.** Phone cameras often store a photo's pixels sideways and record the rotation in the EXIF
  orientation tag. The first real benchmark run found that `ocr_service.decode_image` ignored that tag, so
  `backend/handwriting_test.JPG` (orientation 6) reached PaddleOCR sideways and was read as noise.
  `decode_image` now applies the tag before OCR (`backend/tests/test_exif_orientation.py`), and that photo
  is read upright. What remains:
  - a page with no orientation tag that is itself sideways or upside down (a scan or PDF page fed in the
    wrong way, or a photo whose tag was stripped) is still read as stored, because PaddleOCR's document
    orientation classifier is switched off in `ocr_service`;
  - benchmark reports produced before this fix are not comparable with later ones for tagged photos.
- **Sample size and selection.** 30–50 sheets from one course, one institution and one term give wide uncertainty
  and may not represent other handwriting styles, subjects (diagrams, equations, code) or paper and ink.
- **Ground-truth quality.** Transcription is itself error-prone, and illegible words force judgement calls.
  Unverified transcriptions are counted in the summary. Agreement between two transcribers should be measured
  on a subset.
- **Normalization choices change the numbers.** Removing punctuation and case lowers the error rates. Strict
  figures are reported too, and the rules are fixed in code (`metrics.normalize`).
- **Capture conditions.** Phone photos versus scans, lighting, skew and background objects affect OCR. Notes per
  sample should record them so results can be broken down later.
- **Mapping rule.** Nearest-reference judging can be fooled by two expected answers that are nearly identical
  (reported as `ambiguous_tie`, never as correct), and cannot tell a mapping error apart from OCR text so poor
  that it resembles neither answer. Mapping and CER should be read together.
- **Only text is measured.** Diagrams, tables, equations and struck-out work are out of scope.
- **Missing markers are flagged, not repaired.** When a subquestion is not found, production caps the mapping
  confidence of every detected answer on the sheet (see
  [assessment-workflow.md](assessment-workflow.md#ocr-extraction-and-confidence-handling)). This makes a merged answer visible to
  faculty but does not recover it, and it also flags sheets where a question was simply skipped.

## Printed text, measured

Not handwriting: made-up answers **printed** by a program (`printed.py`), so that the text is known exactly. Four sheets with 13 answers, clean and with ten defects. 31 December 2026,
PaddleOCR 3.7.0, PaddlePaddle 3.3.1, default settings.

| Condition | CER | WER | Answers under the right question | OCR's own confidence |
| --- | --- | --- | --- | --- |
| clean | 0.0% | 0.0% | 13 of 13 | 99.8% |
| blurred | 0.0% | 0.0% | 13 of 13 | 98.7% |
| noisy | 0.7% | 5.2% | 13 of 13 | 99.4% |
| faint | 0.0% | 0.0% | 13 of 13 | 99.8% |
| shadow | 0.0% | 0.0% | 13 of 13 | 99.3% |
| tilted by 3 degrees | 0.0% | 0.0% | 13 of 13 | 99.5% |
| tilted by 15 degrees | 0.0% | 0.0% | 13 of 13 | 98.9% |
| small (497 pixels wide) | 0.2% | 0.5% | 13 of 13 | 99.2% |
| very small (248 pixels wide) | 2.0% | 9.8% | 13 of 13 | 96.4% |
| **badly blurred** | **39.9%** | **68.6%** | **5 of 13** | 70.8% |
| **on its side** | **82.3%** | **91.8%** | **0 of 13** | 67.9% |

- Print is read almost without error, unless the page is badly blurred or lies on its side. On both, OCR's own confidence falls below the 80% at which SNAPTIX asks for a check.
- A page on its side was lost without a word about the reason. SNAPTIX now names it: every text box stood upright on turned printed pages, 12 of 13 on a turned page of real handwriting, and
  none on the same pages the right way up. An **upside-down** page is still not named.
- Four sheets in one clean typeface are few, and easier than any real sheet. **Do not quote these figures for handwriting.**

Repeat it (about 8 seconds a sheet; `--only` makes parts that can run side by side):

```bash
python -m backend.benchmarks.handwriting.printed --out datasets/handwriting/printed
python -m backend.benchmarks.handwriting --dataset datasets/handwriting/printed/manifest.json --out benchmark-results/printed
python -m backend.benchmarks.handwriting.printed --summary benchmark-results/printed
```

## Planned validation

The goal for the final-year report is a validation on **30–50 genuine answer sheets with faculty-verified
transcriptions**. None of the following has been done yet:

1. Make sure every sheet without an EXIF orientation tag (scans, PDFs, edited photos) is stored upright, and
   run the benchmark with a version that applies the EXIF tag (see Page orientation above).
2. Get approval for collecting answer sheets, and consent from the students. Plan anonymization (cropping
   identity areas) before any sheet leaves the department.
3. Collect sheets that cover the real variation: several writers, scans and phone photos, single and
   multi-page sheets, and answers with and without clear question markers.
4. Have one person transcribe each sheet and a faculty member verify it (`verified_by`). Have a subset
   transcribed twice to estimate transcription disagreement.
5. Freeze the dataset (record the manifest SHA-256 from the report) and the OCR settings, then run the
   benchmark once with `--strict`.
6. Report the corpus CER and WER (normalized and strict), line match, mapping accuracy and the
   failure-inclusive figures, with the sheet counts. Break the results down by capture type, and show the
   worst sheets with their OCR text.
7. Only after that baseline, try changes (preprocessing, OCR model, segmentation) and compare them on the same
   frozen dataset.

Data still to collect: the 30–50 consented, anonymized sheets; their line-by-line transcriptions; per-question
answer boundaries for each sheet; and a verifier for every transcription.
