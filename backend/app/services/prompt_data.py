"""Text that other people wrote, inside a prompt. Prompts mark it with tags such as <student_answer_data> and tell the AI that
everything between them is data. That only holds if the text cannot contain the closing tag itself."""
import re

_TAGS = ("student_answer_data", "approved_context", "ocr_text_data", "model_answer", "rubric_criteria", "faculty_rubric", "question")
_IMITATED = re.compile(r"[<\uff1c]\s*/?\s*(?:%s)\b[^<>\uff1c\uff1e]*[>\uff1e]" % "|".join(_TAGS), re.I)


def as_data(text: str) -> str:
    """The text with every imitation of one of our tags made harmless: ‹/student_answer_data› reads the same to a person and
    closes nothing. Any other text, also "a < b" or "<html>", stays as it is."""
    return _IMITATED.sub(lambda tag: f"\u2039{tag[0][1:-1]}\u203a", text or "")


def imitates_tags(text: str) -> bool:
    """Whether the text has one of our tags in it. Nobody writes that in an exam by accident, so a person should look."""
    return bool(_IMITATED.search(text or ""))
