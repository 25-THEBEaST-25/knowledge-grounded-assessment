# What SNAPTIX reads from uploaded files

> **No accuracy on real handwriting or real drawings has been measured.** The tests use pages made for the test and,
> except for one opt-in check, a fake OCR engine. They show that text ends up in the right place and that problems are
> reported, not how well handwriting is read. The way to measure it is the
> [handwriting benchmark](handwriting-validation.md), which has not been run on genuine sheets.

## Answer sheets

Faculty and students may upload PDF, Word (`.docx`), PNG and JPEG. The content must match the extension; a file that is
no Word document is refused at the upload, because a student may be able to upload only once.

| File | What is read | How |
|---|---|---|
| PNG, JPEG | One page | OCR, after the photo's EXIF orientation is applied |
| PDF | Every page, up to 30 | Each page is drawn and read by OCR. **The text layer is never used as an answer**: what a person sees is what is marked. It is only compared, and a page is flagged if the layer holds clearly more than OCR read |
| DOCX | Paragraphs, tables, text boxes and pictures, in the order a reader meets them | Typed text is taken from the document; pictures are read by OCR as they are shown, cropped and turned as in Word |

A Word document has no pages, so an answer goes on until the next question number, whether that is typed or in a
picture. Each table row becomes one line, its cells separated by tabs. The review page says whether an answer came from
typed text or from "picture 2", and the uploaded file can be downloaded beside it.

**Not read** from a Word document, and flagged: hidden, white or 2-point text; text deleted with tracked changes; comments;
equations; shapes, charts and symbols; footnotes; automatic list numbers (a question number made by Word's own
numbering is not part of the text); linked pictures; pictures that are not JPEG, PNG or WebP. Page headers and footers are not
read and **not** flagged, because they usually hold the student's name.

## Flags

Every flag marks each answer of the sheet for review, because writing that was not read may belong to any of them. The words
faculty see are in `frontend/app/lib/reviewReasons.ts`. An evaluation replaces an answer's review reasons, so the flags are also
kept in `region_ref.reading` and stay on the review page.

| Flag | Meaning |
|---|---|
| `PAGE_UNREADABLE:n` | The page could not be drawn or read. The other pages are kept |
| `PAGE_BLANK:n`, `PAGE_NO_TEXT:n` | Nothing is on it; or something is, but no text: perhaps a drawing |
| `PAGE_DARK:n`, `PAGE_FAINT:n`, `PAGE_BLURRED:n`, `PAGE_TOO_SMALL:n` | Hard to read |
| `PAGE_STARTS_UNMARKED:n` | Text above the first question number of a later page. It is kept with the answer below it, and that answer and the one before are flagged (only these two) |
| `PICTURE_...:n` | The same for a picture of a Word document; `PICTURE_UNPLACED:n` comes before any question number |
| `PDF_TEXT_DIFFERS:n` | The page's text layer holds words that OCR did not find on it |
| `DOCX_...` | Something listed above was not read |
| `NUMBER_WITHOUT_TEXT` | The question number was found but no text after it: perhaps a drawing |

A sheet of which nothing can be read becomes `FAILED` with the reason, and can be processed again. If the OCR engine itself is
missing, the whole sheet fails instead of flagging every page.

**Nothing is evaluated before a person has confirmed the extracted text**, typed text included: it is certain to be read, but not
certain to be complete or under the right question.

Page quality is judged by simple statistics (size, brightness, contrast, steepest edge) in `services/page_quality.py`. The
thresholds in `services/policy.py` are **provisional engineering defaults**, tried on generated pages only. They can be changed in
`.env`; see `backend/.env.example`. No page is refused because of them.

## Reference material

- **DOCX**: as above.
- **PDF**: the text layer is used, and OCR reads only the pages without one (at most 30). A scanned page whose app added a few
  words of text, such as a watermark, counts as a page with text.
- **Nothing is dropped silently**: each page, picture or passage that was not read is named in the reply to the upload, in the
  audit log, and again at the approval if it is reference material. A person still approves everything.

## Limits

| Limit | Value | Where |
|---|---|---|
| Upload | `MAX_UPLOAD_MB`, 15 MB by default | `materials_service.py` |
| DOCX unpacked | 100 MB | `docx_utils.py` |
| Pictures in a DOCX | 30; further ones are flagged | `docx_utils.py` |
| One picture or page | 8000 pixels a side, 25 megapixels; checked before decoding | `ocr_service.py` |
| Typed text of a sheet | 200,000 characters | `answer_sheet.py` |
| Time and memory of a parser | 30 s for text, 120 s to draw pages, 2 GB | `document_sandbox.py` |

PDF and DOCX files are parsed in a child process ([security](security.md)). A linked picture is never fetched.

## Pictures of answers for the AI (off by default)

`services/visual_evaluator.py` can look at the picture of an answer, such as a drawing, and return evidence for each criterion:
what is **seen**, apart from what OCR read. Like the text evaluator it never gives marks.

It sends pictures of students' answers to the AI provider. That is a decision for the college, so it happens only when
`VISUAL_EVALUATION_ENABLED=true`. Any other value, or none, means off.

Only the strip of a page that belongs to the answer is sent: from its question number down to the next one, or to the end of
the page. If that is uncertain, **no picture of the answer is sent**. This is the case when a page has no question number, when
the number of any question of the assessment was found nowhere on the sheet (a skipped question looks the same as a number that was
not read, and its answer may then stand inside another one's strip), when two answers stand side by side, when another answer's line reaches into the strip, or when something is written or drawn at the
top of the next page before its first question number. A drawing without words that runs past the next question number cannot be
detected: that strip would show a part of it.
