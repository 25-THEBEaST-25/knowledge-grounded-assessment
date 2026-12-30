"""MCQ evaluator: compares the option a student chose with the option in the approved model answer. Fixed rules, no AI, and
evidence only: the marks come from the rubric, and a person decides them, as for every other answer.

It says something only if nothing has to be interpreted: the question lists its options, the model answer names exactly one of
them, the rubric has one criterion, no reason is asked for, and the answer is an option and nothing else. In every other case
judge() says why not, and a person marks the answer. An answer that cannot be read as an option is never "wrong"."""
import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, Optional, Sequence

VERSION = "choice-rules-v2"  # stored with every result; raise it when the same texts could get another verdict

MAX_QUESTION, MAX_ANSWER = 5000, 300  # characters; a longer text is no choice question, or no option
_LETTER = r"[(\[]?\s*([A-Ha-h])\s*[).\]:]"
_LINE = re.compile(rf"^[^\S\n]*{_LETTER}[^\S\n]*(\S.*)$", re.M)
_IN_ROW = re.compile(rf"(?:^|(?<=\s)){_LETTER}\s*(\S.*?)(?=\s+[(\[]?\s*[A-Ha-h]\s*[).\]:]\s*\S|$)", re.M)
_LABEL = re.compile(r"^(?:(?:the\s+)?(?:correct\s+|right\s+)?(?:ans(?:wer)?|option|choice)\b\s*(?:is\b|[:.=\-–—])?\s*)+", re.I)
# What may stand between the letter and the words. A point or a dash right before a digit belongs to the number: ".5", "-1".
_CHOSEN = re.compile(r"^[(\[]?\s*([a-h])\s*(?:(?:[)\]:,]|[.\-](?!\s*\d)|\.(?=\s+\d))+\s*|\s+|$)(.*)$", re.S)
_SIGNS = str.maketrans({"−": "-", "–": "-", "—": "-", **{sup: f"^{n}" for n, sup in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")}})
_POINT = re.compile(r"(?<![\d.])\.(?=\d)")
_ASKS_FOR_MORE = re.compile(r"\b(?:why|because|expla(?:in\w*|nations?)|justif\w+|reasons?|describe\w*|working|steps?|show how|"
                            r"all that apply|one or more|more than one|select all)\b", re.I)


@dataclass(frozen=True)
class Verdict:
    """`right` is None if the rules cannot tell. `reason` is for faculty; `student_unclear`: the question can be marked by these
    rules, but not this answer."""
    right: Optional[bool]
    reason: str
    student_unclear: bool = False

    @property
    def is_choice(self) -> bool:
        """The question, its model answer and its rubric are those of a choice question."""
        return self.right is not None or self.student_unclear


def _plain(text: str) -> str:
    """To compare two texts: without what makes no difference, but a sign, a decimal point and a power do. ".5" is "0.5"."""
    text = unicodedata.normalize("NFKC", (text or "").translate(_SIGNS)).casefold()
    return _POINT.sub("0.", " ".join(text.split())).strip(" .,;:")


def options(question: str) -> Dict[str, str]:
    """The options by letter, in one line each or beside each other. Empty unless they run a, b, c ... without a gap: a letter
    that is missing was not read, and one that comes twice belongs to something else."""
    if len(question or "") > MAX_QUESTION:
        return {}
    for pattern in (_LINE, _IN_ROW):
        found = [(letter.lower(), _plain(text)) for letter, text in pattern.findall(question or "")]
        if len(found) >= 2 and [letter for letter, _ in found] == [chr(ord("a") + i) for i in range(len(found))]:
            texts = [text for _, text in found]
            if all(texts) and len(set(texts)) == len(texts):
                return dict(found)
    return {}


def chosen(text: str, given: Dict[str, str]) -> Optional[str]:
    """The one option a text names: "b", "(b)", "Ans: B", "b) TCP" or "TCP". None if there is anything else in it, if the letter
    and the words are of two options, or if it can be read as either: "C" where option a is the language C."""
    text = " ".join((text or "").split())
    if len(text) > MAX_ANSWER:
        return None
    plain = _plain(_LABEL.sub("", text))
    named = {letter for letter, words in given.items() if words == plain}
    found = _CHOSEN.match(plain)
    if found and found[1] in given and _plain(found[2]) in ("", given[found[1]]):
        named.add(found[1])
    return named.pop() if len(named) == 1 else None


def judge(question: str, model_answer: str, answer: str, criteria: Sequence[Dict]) -> Verdict:
    given = options(question)
    if not given:
        return Verdict(None, "The options could not be read from the question, one letter after the other.")
    key = chosen(model_answer, given)
    if key is None:
        return Verdict(None, "The model answer is not exactly one of the options.")
    if len(criteria) != 1:
        return Verdict(None, "The rubric has more than one criterion, so more than the option counts.")
    if _ASKS_FOR_MORE.search(f"{question}\n{criteria[0]['description']}"):
        return Verdict(None, "The question or its rubric asks for more than one option, or for a reason.")
    choice = chosen(answer, given)
    if choice is None:
        return Verdict(None, "The answer is not clearly one of the options: read it on the sheet.", student_unclear=True)
    return Verdict(choice == key, f"Option {choice} was chosen; the model answer is option {key}.")
