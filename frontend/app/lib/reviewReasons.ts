/** Plain words for the review reasons the backend gives (services/orchestrator.py, policy.py, assessment_engine.py).
 * An unknown code is shown as it is. */
const LABELS: Record<string, string> = {
  ANSWER_NOT_FOUND: "No answer was found on the sheet for this question",
  EARLIER_ANSWER_KEPT: "The sheet was read again and no answer was found: the earlier answer was kept",
  SHEET_READS_DIFFERENTLY: "The sheet was read again and reads differently: the earlier answer was kept, check it",
  RUBRIC_MISSING: "No approved rubric: mark it yourself",
  MODEL_ANSWER_NOT_APPROVED: "The model answer is not approved",
  MODEL_ANSWER_EMPTY: "The model answer is empty: the AI had nothing to compare with",
  EVALUATOR_FAILED: "The AI evaluation failed: no AI marks",
  EVALUATOR_NOT_IMPLEMENTED: "This answer type has no AI evaluator: mark it yourself",
  READINGS_DIFFER: "The two AI readings differ: no AI marks, decide them yourself",
  ANSWER_IMITATES_PROMPT: "The answer contains text that looks like an attempt to instruct the AI: read it yourself",
  MATERIAL_INSTRUCTS_AI: "The model answer or the notes contain text that looks like an attempt to instruct the AI: check where they come from",
  CREDIT_WITHOUT_QUOTE: "The AI gave credit without quoting the answer",
  QUOTE_NOT_IN_ANSWER: "The AI quoted words that are not in the answer",
  LOW_OCR_CONFIDENCE: "The handwriting was hard to read",
  UNCERTAIN_QUESTION_MAPPING: "Unsure which question this answer belongs to",
  LOW_OVERALL_CONFIDENCE: "Low overall confidence",
  RESPONSE_FLAGGED_AT_EXTRACTION: "Flagged when the sheet was read",
  CONFLICTING_EVIDENCE: "The AI gave conflicting evidence",
  MISSING_EVIDENCE: "The AI gave no evidence for a criterion",
  UNCERTAIN_EVIDENCE: "The AI was unsure about a criterion",
  EVIDENCE_FOR_UNKNOWN_CRITERION: "The AI answered a criterion that is not in the rubric",
  PARTIAL_NOT_ALLOWED_BY_RUBRIC: "Partial credit is not allowed for a criterion the AI found partly met",
  RUBRIC_TOTAL_BELOW_QUESTION_MAX: "The rubric adds up to less than the question's marks",
  RUBRIC_TOTAL_EXCEEDS_QUESTION_MAX: "The rubric adds up to more than the question's marks",
  BAND_REVIEW_RECOMMENDED: "Moderate confidence: a check is recommended",
  BAND_REVIEW_MANDATORY: "Low confidence: review required",
};

export const reasonLabel = (code: string): string => LABELS[code] ?? code;
