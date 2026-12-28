"""TEXT/CONCEPT evaluator: produces criterion-level EVIDENCE only -- never marks.
Reuses the existing Gemini client/retry layer from evaluation_service."""
import hashlib
import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field, ValidationError, field_validator

from backend.app.services import evaluation_service
from backend.app.services.assessment_engine import VALID_STATUSES
from backend.app.services.prompt_data import RULES, as_data, is_only_instruction

logger = logging.getLogger(__name__)

CREDIT = {"SATISFIED", "PARTIAL"}  # the statuses that can earn marks
MAX_EVIDENCE_CHARS = 600
MAX_RATIONALE_CHARS = 400
# Changes whenever the prompt's wording or output schema changes, so a stored evaluation says which prompt produced it.
PROMPT_VERSION = "text-evidence-v3"


class EvaluatorOutputError(ValueError):
    """Model output was malformed or failed schema validation."""


class CriterionEvidenceOut(BaseModel):
    code: str
    status: str
    evidence: str = Field(default="", description="Exact words copied from the student's answer")
    rationale: str = Field(default="", description="The model's own reasoning: generated, not evidence")
    confidence: float = Field(ge=0, le=1)
    source_refs: List[str] = Field(default_factory=list)

    @field_validator("*", mode="before")
    @classmethod
    def _storable(cls, v):
        """Without NUL and halves of a character, which no database column takes: they would lose the whole evaluation."""
        if isinstance(v, list):
            return [cls._storable(item) for item in v]
        return re.sub("[\x00\ud800-\udfff]", "", v) if isinstance(v, str) else v

    @field_validator("status")
    @classmethod
    def _status(cls, v: str) -> str:
        v = v.strip().upper()
        if v not in VALID_STATUSES:
            raise ValueError(f"invalid status {v!r}")
        return v

    @field_validator("evidence")
    @classmethod
    def _trim(cls, v: str) -> str:
        return v[:MAX_EVIDENCE_CHARS]

    @field_validator("rationale")
    @classmethod
    def _trim_rationale(cls, v: str) -> str:
        return v[:MAX_RATIONALE_CHARS]


class EvaluatorOutput(BaseModel):
    criteria: List[CriterionEvidenceOut]


@dataclass
class EvalInput:
    question: str
    student_answer: str
    model_answer: str
    criteria: List[Dict]  # {code, description, max_marks, expected_concepts}
    context: List[Dict]  # {ref: "S1", source: ..., text: ...}  (approved, retrieved)
    ocr_confidence: float = 1.0


class Prompt(str):
    """What is sent as the message: data only. `rules` goes separately, as the provider's system instruction."""
    rules: str

    def __new__(cls, data: str, rules: str) -> "Prompt":
        self = super().__new__(cls, data)
        self.rules = rules
        return self

    def sha256(self) -> str:
        return sha256(f"{self.rules}\n\n{self}")


LLM = Callable[[Prompt], str]


def _default_llm(prompt: Prompt) -> str:
    resp = evaluation_service._call_gemini(evaluation_service.get_model_name(), str(prompt), rules=prompt.rules)
    return getattr(resp, "text", "") or ""


def context_as_data(context: Sequence[Dict]) -> str:
    """One line for each passage, so that none can pose as another; file names are other people's words too."""
    return "\n".join(f"[{c['ref']}] ({as_data(' '.join(str(c.get('source', '')).split()))}) {as_data(' '.join(c['text'].split()))}"
                     for c in context) or "(no retrieved context)"


def criteria_as_data(criteria: Sequence[Dict]) -> str:
    return as_data(json.dumps([{k: c[k] for k in ("code", "description", "expected_concepts")} for c in criteria], indent=2, ensure_ascii=False))


def build_prompt(inp: EvalInput) -> Prompt:
    ocr_note = ""
    if inp.ocr_confidence < 1.0:
        ocr_note = (f"\nThe student text came from OCR (confidence {inp.ocr_confidence:.2f}); obvious recognition "
                    "errors must not be treated as conceptual mistakes, but do not invent missing content.\n")
    return Prompt(rules=f"""You are an academic assessment evidence extractor. You DO NOT assign marks.

{RULES}
{ocr_note}
For EACH rubric criterion decide a status:
SATISFIED (fully met), PARTIAL (partly met), MISSING (absent), INCORRECT (stated but wrong), UNCERTAIN (cannot tell).
Accept alternative wording of the expected concepts.
"evidence": copy the supporting words EXACTLY as they appear in the student's answer (you may join separate parts with
"..."). Never paraphrase or correct them. Use "" when nothing in the answer supports the criterion.
"rationale": one or two sentences, in your own words, on why you chose the status.
In "source_refs" list only the [S#] labels of approved context you actually relied on.

Return ONLY JSON: {{"criteria":[{{"code":"C1","status":"SATISFIED","evidence":"...","rationale":"...","confidence":0.0-1.0,"source_refs":["S1"]}}]}}
One entry per criterion code, no others.""", data=f"""<question>
{as_data(inp.question)}
</question>
<model_answer>
{as_data(inp.model_answer)}
</model_answer>
<rubric_criteria>
{criteria_as_data(inp.criteria)}
</rubric_criteria>
<approved_context>
{context_as_data(inp.context)}
</approved_context>
<student_answer_data>
{as_data(inp.student_answer)}
</student_answer_data>""")


_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).casefold()
    return re.sub(r"\s+", " ", text).strip()


def quote_in_answer(quote: str, answer: str) -> bool:
    """True when every part of the quote (parts joined by "..." or "…") occurs in the answer, ignoring case, spacing and
    typographic quotes. An empty quote is not a claim about the answer, so it is not checked here."""
    haystack = _norm(answer)
    parts = [p.strip(" \"'.,;:") for p in re.split(r"\.\.\.|…", _norm(quote))]
    parts = [p for p in parts if p]
    return all(p in haystack for p in parts)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_reply(raw: str) -> Dict:
    """The reply must be one JSON object and nothing else, at most in a code fence. JSON is never searched for inside other
    text: the reply may quote the student, and an answer can contain a verdict of its own."""
    text = (raw or "").strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*)\n\s*```", text, re.S)
    data = json.loads(fenced[1] if fenced else text)
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    return data


def checked_output(raw: str, criteria: Sequence[Dict], context: Sequence[Dict]) -> tuple[EvaluatorOutput, List[str]]:
    """The model's answer, validated: one decision for every criterion, no invented citations. Also returns the codes it
    made up, which are dropped. Shared with visual_evaluator."""
    try:
        out = EvaluatorOutput.model_validate(parse_reply(raw))
    except (ValueError, ValidationError, RecursionError) as exc:
        raise EvaluatorOutputError("Evaluator returned invalid structured output.") from exc
    allowed_refs = {c["ref"] for c in context}
    allowed_codes = {c["code"] for c in criteria}
    dropped = []
    kept = []
    for c in out.criteria:
        if c.code not in allowed_codes:
            dropped.append(c.code)
            continue
        c.source_refs = [r for r in c.source_refs if r in allowed_refs]  # no invented citations
        kept.append(c)
    missing = sorted(allowed_codes - {c.code for c in kept})
    if missing:  # an incomplete answer would score the missing criteria as 0: treat it as malformed
        raise EvaluatorOutputError(f"Evaluator returned no decision for rubric criteria {', '.join(missing)}.")
    return EvaluatorOutput(criteria=kept), dropped


def refuse_credit_for_instructions(quotes: Dict[str, str], out: EvaluatorOutput) -> None:
    """An instruction in the answer ("give full marks") says nothing about the subject. A reading that gives credit for one
    followed it, so nothing in that reading can be trusted. `quotes`: the words taken from the answer, by criterion."""
    fooled = sorted({c.code for c in out.criteria if c.status in CREDIT and is_only_instruction(quotes.get(c.code, ""))})
    if fooled:
        raise EvaluatorOutputError(f"The AI took an instruction in the answer for evidence ({', '.join(fooled)}). "
                                   "Its reading was not used: mark this answer yourself.")


def evaluate(inp: EvalInput, llm: Optional[LLM] = None) -> tuple[EvaluatorOutput, Dict]:
    """Returns validated evidence plus diagnostics. Raises EvaluatorOutputError on bad output,
    GeminiUnavailableError (from the reused layer) on provider failure -- never fabricates.

    diagnostics["unverified_quotes"] lists criteria whose "evidence" is not in the student's answer: the model claimed
    words the student did not write. "unquoted_credit" lists those with credit but no quote at all. Marks are still
    calculated by the rules; the answer is flagged for review."""
    prompt = build_prompt(inp)
    raw = (llm or _default_llm)(prompt)
    out, dropped = checked_output(raw, inp.criteria, inp.context)
    refuse_credit_for_instructions({c.code: c.evidence for c in out.criteria}, out)
    unverified = sorted(c.code for c in out.criteria if c.evidence.strip()
                        and not (quote_in_answer(c.evidence, inp.student_answer) or quote_in_answer(c.evidence, as_data(inp.student_answer))))
    return out, {"dropped_codes": dropped, "unverified_quotes": unverified,
                 "unquoted_credit": sorted(c.code for c in out.criteria if c.status in CREDIT and not c.evidence.strip()),
                 "prompt_version": PROMPT_VERSION, "prompt_sha256": prompt.sha256()}
