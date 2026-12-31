/** Plain words for the review reasons the backend gives (services/orchestrator.py, policy.py, assessment_engine.py,
 * answer_sheet.py, answer_mapping.py).
 * An unknown code is shown as it is. */
const LABELS: Record<string, string> = {
  ANSWER_NOT_FOUND: "No answer was found on the sheet for this question",
  EARLIER_ANSWER_KEPT: "The sheet was read again and no answer was found: the earlier answer was kept",
  SHEET_READS_DIFFERENTLY: "The sheet was read again and reads differently: the earlier answer was kept, check it",
  RUBRIC_MISSING: "No approved rubric: mark it yourself",
  MODEL_ANSWER_NOT_APPROVED: "The model answer is not approved",
  MODEL_ANSWER_EMPTY: "The model answer is empty: the AI had nothing to compare with",
  EVALUATOR_FAILED: "The AI evaluation failed: no AI marks",
  EVALUATION_CRASHED: "The evaluation of this answer broke off and nothing was stored: evaluate again, or mark it yourself",
  EVALUATOR_NOT_IMPLEMENTED: "This answer type has no AI evaluator: mark it yourself",
  READINGS_DIFFER: "The two AI readings differ: no AI marks, decide them yourself",
  JUDGED_FROM_PICTURE: "The AI judged a drawing: compare what it says it saw with the sheet",
  JUDGED_FROM_WORKING: "The AI judged calculations or code from the text that was read: check signs, powers and steps on the sheet",
  OPTION_UNCLEAR: "The chosen option could not be read with certainty: decide it from the sheet",
  SUM_DIFFERS: "A calculation in the answer does not add up as it was read: a slip, or a misread sign, point or power",
  ANSWER_IMITATES_PROMPT: "The answer contains text that looks like an attempt to instruct the AI: read it yourself",
  IDENTIFIER_REMOVED: "The student's name or number stands in the answer: it was kept from the AI, and no picture of the answer was sent",
  MATERIAL_INSTRUCTS_AI: "The model answer or the notes contain text that looks like an attempt to instruct the AI: check where they come from",
  CREDIT_WITHOUT_QUOTE: "The AI gave credit without quoting the answer",
  QUOTE_NOT_IN_ANSWER: "The AI quoted words that are not in the answer",
  LOW_OCR_CONFIDENCE: "The handwriting was hard to read",
  UNCERTAIN_QUESTION_MAPPING: "Unsure which question this answer belongs to",
  QUESTION_NUMBER_DOUBTFUL: "A number on the sheet may be a question number or part of an answer: check where this answer starts and ends",
  ANSWER_MAY_START_ABOVE: "There is a long text above the first question number: the first answer may start there",
  LOW_OVERALL_CONFIDENCE: "Low overall confidence",
  RESPONSE_FLAGGED_AT_EXTRACTION: "Flagged when the sheet was read",
  CONFLICTING_EVIDENCE: "The AI gave conflicting evidence",
  MISSING_EVIDENCE: "The AI gave no evidence for a criterion",
  UNCERTAIN_EVIDENCE: "The AI was unsure about a criterion",
  EVIDENCE_FOR_UNKNOWN_CRITERION: "The AI answered a criterion that is not in the rubric",
  PARTIAL_NOT_ALLOWED_BY_RUBRIC: "Partial credit is not allowed for a criterion the AI found partly met",
  RUBRIC_TOTAL_BELOW_QUESTION_MAX: "The rubric adds up to less than the question's marks",
  RUBRIC_TOTAL_EXCEEDS_QUESTION_MAX: "The rubric adds up to more than the question's marks",
  NUMBER_WITHOUT_TEXT: "The question number is on the sheet but no text after it: the answer may be a drawing",
  DOCX_HIDDEN_TEXT: "The document has hidden or invisible text: it was not read as an answer",
  DOCX_DELETED_TEXT: "The document has text deleted with tracked changes: it was not read as an answer",
  DOCX_COMMENTS: "The document has comments: they were not read as an answer",
  DOCX_AUTO_NUMBERS: "The document has automatic list numbers, which are not in the text: check the question numbers",
  DOCX_PARTS_NOT_READ: "The document has equations, shapes, charts, symbols or footnotes that were not read: check the original",
  DOCX_STRUCK_TEXT: "The document has crossed-out text: it was not read as an answer",
  DOCX_HEADER: "A page header or footer holds more than a name and was not read: check the original",
  LINE_HARD_TO_READ: "A line of this answer was very hard to read, although the rest was not",
  DOCX_TOO_MANY_PICTURES: "The document has more pictures than were read: check the original",
  BAND_REVIEW_RECOMMENDED: "Moderate confidence: a check is recommended",
  BAND_REVIEW_MANDATORY: "Low confidence: review required",
};

/** Reasons about one page of the sheet or one picture of a Word document: PAGE_BLURRED:2, PICTURE_BLANK:1. */
const PART_LABELS: Record<string, string> = {
  UNREADABLE: "could not be read: check it in the original",
  BLANK: "looks blank",
  NO_TEXT: "has no readable text: it may be a drawing",
  DARK: "is very dark",
  FAINT: "is very faint",
  BLURRED: "is blurred",
  TOO_SMALL: "is very small",
  SIDEWAYS: "seems to lie on its side, so its text was probably read wrongly: turn it and upload the sheet again",
  INK_NOT_READ: "has writing or a drawing that was not read: check it in the original",
  STARTS_UNMARKED: "starts with text before any question number: it may belong to the answer before it",
  UNPLACED: "comes before any question number: it belongs to no answer",
};

export function reasonLabel(code: string): string {
  const [name, number] = code.split(":");
  const [part, ...problem] = name.split("_");
  const words = PART_LABELS[problem.join("_")];
  if (number && words && (part === "PAGE" || part === "PICTURE")) return `${part === "PAGE" ? "Page" : "Picture"} ${number} ${words}`;
  if (number && name === "PDF_TEXT_DIFFERS") return `Page ${number} of the PDF holds text that is not visible or was not read: it was not used`;
  return LABELS[code] ?? code;
}

