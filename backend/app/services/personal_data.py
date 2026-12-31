"""Takes what identifies a student out of an answer before the answer goes to the AI provider. Marking does not need it.

What goes: the student's name and roll number as SNAPTIX knows them, also with the usual reading errors; numbers and names after
a label such as "Seat No:"; e-mail addresses and phone numbers. A placeholder stands in their place, so the AI sees that
something was there. The stored answer is never changed, and the answer is flagged IDENTIFIER_REMOVED for the person who marks it.

An answer must not lose its subject matter, so words of the question, the model answer and the rubric always stay (`keep`): a
student named Newton may write about Newton. A single part of a name goes only where it is written as a name. So this is a
strong reduction and no guarantee: a nickname, a misread name or another person's name can still be sent (docs/security.md)."""
import re
import sys
import unicodedata
from bisect import bisect_right
from dataclasses import dataclass
from itertools import accumulate
from typing import Iterable, List, Sequence, Set, Tuple

NAME, ROLL_NO, EMAIL, PHONE = "name", "roll number", "e-mail address", "phone number"
PLACEHOLDER = re.compile(r"\[(?:%s) removed\]" % "|".join((NAME, ROLL_NO, EMAIL, PHONE)), re.I)

# Vowel signs and accents that are characters of their own, as in every Indian script: Python does not count them as letters, so a
# name would end at the first one.
_SIGNS = "".join(ch for ch in map(chr, range(0x300, sys.maxunicode + 1)) if unicodedata.category(ch)[0] == "M") + "\u200c\u200d"
_LETTER = f"[^\\W\\d_][{_SIGNS}]*"

# Signs that OCR and people mix up. Each class matches all of its members.
_ALIKE = {ch: f"[{group}]" for group in ("0Oo", "1Il|", "2Zz", "5Ss", "8Bb") for ch in group}
# Every repetition has a limit: a text made to be slow must not be.
_NUMBER_LABEL = (r"(?:\b(?:roll|reg(?:istration|n|d)?|enrol?l?ment|admission|seat|hall[ -]?ticket|exam(?:ination)?)[ .]{0,6}(?:no|num(?:ber)?|id)\b[ .]{0,6}[:\-\u2013#]?"
                 r"|\b(?:prn|usn|urn|erp)(?:[ .]{0,6}(?:no|number)\b)?[ .]{0,6}[:\-\u2013]"
                 r"|\b(?:prn|usn|urn|erp)[ ]{1,6}(?=(?:[A-Z]{0,3}\d){6}))")  # without a colon only before a long number
_LABELLED_NUMBER = re.compile(_NUMBER_LABEL + r"[ ]{0,6}(?P<value>(?=[A-Z\-/]{0,12}\d)[A-Z0-9](?:[A-Z0-9/\-]{0,24}[A-Z0-9])?)", re.I)
_HAS_NUMBER_LABEL = re.compile(_NUMBER_LABEL, re.I)
_LABELLED_NAME = re.compile(
    r"^[ \t]{0,20}(?P<sure>(?:student|candidate)(?:['\u2019]?s)?[ ]{1,6}name|name[ ]{1,6}of[ ]{1,6}(?:the[ ]{1,6})?(?:student|candidate)|full[ ]{1,6}name)?(?(sure)|name)"
    r"[ ]{0,6}[:\-\u2013][ ]{0,6}(?P<value>[^\W\d_][\w.'\u2019" + _SIGNS + r"]*(?:[ ]{1,6}(?!(?:roll|reg|seat|class|div|date|prn|sub|exam|sem)\w*\b)[^\W\d_][\w.'\u2019" + _SIGNS + r"]*){0,5})", re.I | re.M)
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LABELLED_PHONE = re.compile(r"\b(?:mob(?:ile)?|(?:tele)?phone|ph|tel|contact|whats ?app)\b[ .]{0,6}(?:(?:no|number)\b)?[ .]{0,6}[:\-\u2013]?[ ]{0,6}(?P<value>\+?\d[\d \-]{8,14}\d)", re.I)
_PHONE = re.compile(r"(?<![\w+])\+91[ \-]?[6-9]\d{4}[ \-]?\d{5}(?!\w)|^[6-9]\d{9}$", re.M)  # the second: alone on its line
_WORD = re.compile(f"(?:{_LETTER})+(?:['\u2019](?:{_LETTER})+)?")
_BETWEEN_NAMES = re.compile(r"[\s.,\-]{0,4}")
_FEW = 4  # a line of at most this many other words is a heading or a signature, not a sentence


@dataclass(frozen=True)
class Cleaned:
    text: str
    removed: Tuple[str, ...] = ()  # which kinds, never the values


def _fold(word: str) -> str:
    return unicodedata.normalize("NFKC", word).casefold()


def _words(text: str) -> Set[str]:
    return {_fold(w) for w in re.findall(f"[\\w{_SIGNS}]+", text or "")}


def _nearly(a: str, b: str) -> bool:
    """Equal, or one sign read wrongly, left out or added, in a word long enough for that to say something."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:]


def _name_spans(text: str, name: str, keep: Set[str]) -> Iterable[Tuple[int, int]]:
    parts = [_fold(w) for w in _WORD.findall(name)]
    full, initials = [p for p in parts if len(p) > 1], {p for p in parts if len(p) == 1}
    if not full:
        return
    initials |= {p[0] for p in full}
    joined = {a + b for a in full for b in full if a != b}
    words = [(w.start(), w.end(), _fold(w[0])) for w in _WORD.finditer(text)]

    def which(word: str):
        return next((p for p in full if _nearly(p, word)), None)

    def initial(at: int) -> bool:
        return words[at][2] in initials and not text[words[at][0]].islower()

    i = 0
    while i < len(words):
        start, end, word = words[i]
        if word in joined:
            yield start, end
        # as many words of the name in a row as there are, in any order
        found, at, last = {which(word)} - {None}, i + 1, i
        while (found or initial(i)) and at < min(len(words), i + len(parts) + 1) and _BETWEEN_NAMES.fullmatch(
                text, words[at - 1][1], words[at][0]) and (which(words[at][2]) or initial(at)):
            if which(words[at][2]):
                found, last = found | {which(words[at][2])}, at
            at += 1
        if len(found) > 1 and not {w[2] for w in words[i:last + 1]} <= keep:
            yield start, words[last][1]
            i = last + 1
            continue
        if word in full and len(word) > 2 and word not in keep and not text[start].islower() and _as_a_name(text, start, end):
            yield start, end
        i += 1


def _as_a_name(text: str, start: int, end: int) -> bool:
    """One capitalised word is a name in the middle of a sentence or on a line of its own. A sentence can begin with "Will". In a script
    without capitals only a line of its own tells."""
    line_start, line_end = text.rfind("\n", 0, start) + 1, text.find("\n", end)
    line = text[line_start:line_end if line_end >= 0 else len(text)]
    begins = not text[line_start:start].strip() or text[line_start:start].rstrip()[-1:] in ".!?"
    capital = text[start].isupper()
    return (capital and not begins) or (len(line) < 200 and len(_WORD.findall(line)) <= 1 + (_FEW if capital else 1))


def _roll_no_spans(text: str, roll_no: str, keep: str) -> Iterable[Tuple[int, int]]:
    signs = re.findall(r"[^\W_]", roll_no or "")
    digits = sum(ch.isdigit() for ch in signs)
    # "42" or "R1" may be anything; such a number goes only after its label.
    if not (digits and (len(signs) >= 6 if digits == len(signs) else len(signs) >= 4)):
        return
    between = "" if digits == len(signs) else r"[ \-/_.]?"
    pattern = re.compile(r"(?<![^\W_])" + between.join(_ALIKE.get(ch, re.escape(ch)) for ch in signs) + r"(?![^\W_])", re.I)
    if not pattern.search(keep):
        yield from (found.span() for found in pattern.finditer(text))


def _labelled_name_spans(text: str, name: str) -> Iterable[Tuple[int, int]]:
    """After "Student name:" always. After "Name:" only if it is the student's, or stands with a roll or seat number: an
    answer can have a "Name:" of its own."""
    known = [_fold(w) for w in _WORD.findall(name)]
    lines = text.split("\n")
    starts = list(accumulate((len(line) + 1 for line in lines), initial=0))  # looked up, not counted from the top each time
    for found in _LABELLED_NAME.finditer(text):
        here = bisect_right(starts, found.start("value")) - 1
        near = "\n".join(lines[max(0, here - 1):here + 2])
        said = [_fold(w) for w in _WORD.findall(found["value"])]
        if found["sure"] or _HAS_NUMBER_LABEL.search(near) or any(len(k) > 1 and _nearly(k, w) for k in known for w in said):
            yield found.span("value")


def without_identifiers(text: str, *, name: str = "", roll_no: str = "", account: Sequence[str] = (), keep: str = "") -> Cleaned:
    """`name` and `roll_no`: of the student who wrote the text, if known. `account`: the name and e-mail address of their account,
    which need not be those on the roster. `keep`: the question, model answer and rubric."""
    text = text or ""
    keep_words = _words(keep)
    spans: List[Tuple[int, int, str]] = []

    def add(kind: str, found: Iterable[Tuple[int, int]]) -> None:
        spans.extend((start, end, kind) for start, end in found if end > start)

    about_addresses = "@" in keep  # a question on e-mail: only the student's own address goes
    own = [_fold(w) for w in re.findall(r"[^\W_]{3,}", f"{name} {roll_no}")] + [_fold(a) for a in account if "@" in a]
    add(EMAIL, (f.span() for f in _EMAIL.finditer(text)
                if f[0] not in keep and (not about_addresses or any(p in _fold(f[0]) for p in own))))
    add(PHONE, (f.span("value") for f in _LABELLED_PHONE.finditer(text)))
    add(PHONE, (f.span() for f in _PHONE.finditer(text) if f[0].strip() not in keep))
    add(ROLL_NO, _roll_no_spans(text, roll_no, keep))
    add(ROLL_NO, (f.span("value") for f in _LABELLED_NUMBER.finditer(text) if _fold(f["value"]) not in keep_words))
    for known in {name, *(a for a in account if "@" not in a)}:
        add(NAME, _labelled_name_spans(text, known))
        add(NAME, _name_spans(text, known, keep_words))
    if not spans:
        return Cleaned(text)
    out, at, removed = [], 0, []
    for start, end, kind in sorted(spans, key=lambda s: (s[0], -s[1])):
        if start >= at:
            out += [text[at:start], f"[{kind} removed]"]
            removed.append(kind)
        at = max(at, end)
    return Cleaned("".join([*out, text[at:]]), tuple(sorted(set(removed))))
