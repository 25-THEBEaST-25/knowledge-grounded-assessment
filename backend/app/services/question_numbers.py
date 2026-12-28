"""Decides which lines of a sheet start the answer to a question, and which merely begin with a number.

"3." may start answer 3, or be the third point of a list; "2.5 kg" and "3-way" start nothing. One line alone cannot tell,
so the whole sheet is looked at, and what stays unclear is said (``Decision.doubtful``) instead of guessed in silence.

- A number with a word before it ("Q1", "Ans 2", "प्रश्न ३") is **named**; "1.", "(1)" and "1(a)" are **bare**.
- If the sheet's first question number is named, its writer names them. A bare number whose question has a named one is then
  text: a list, if it counts on from 1; otherwise the answer around it is in doubt. A bare number whose question has no
  named one starts that answer, in doubt, unless it counts on a list.
- On a sheet that starts with a bare number, a number that comes twice or goes backwards puts the answers around it in doubt.
- "(a)" on its own line starts part a of the question whose number came last, if that question has such a part and it is its
  turn.
- A number in the middle of a row starts nothing if bare, and is in doubt if named.

Nothing is lost: a line that starts no answer stays, unchanged, in the answer it stands in."""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

_ROMAN = ("i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x")
_LETTERS = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"})
_DEVANAGARI = str.maketrans("०१२३४५६७८९", "0123456789")

_NUM = r"(?P<num>[0-9OoIl]{1,3})"
_PART = r"(?:[a-h]|[ivx]{1,4})"


def _parts(glued_before: str) -> str:
    """The part of a question: "(a)", ". (a)", "a)", ".a)", or a letter right after the number, before `glued_before`."""
    return (rf"(?:\s*[.\-]?\s*\(\s*(?P<p1>{_PART})\s*\)|(?P<p2>[a-h])(?={glued_before})"
            rf"|\s*[.\-]?\s*(?P<p3>{_PART})\s*\))?")


_SEP = r"\s*[.):\]\-–—]"
_GLUED = rf"{_SEP}|\s*$"
_NAMED = re.compile(  # Q1, Q.1, Q-1, Q(1), Q. No. 1, Ques 1, Question No. 1, Ans 1, Ans to Q1; with "Q1a text"
    rf"^\s*[(\[]?\s*(?P<word>Q(?:ue(?:s(?:tion)?)?|n|u)?|Ans(?:wer)?|प्रश्न|उत्तर)"
    rf"(?P<gap>\s*\.?\s*(?:No\b\s*\.?|Number\b|to\s+Q(?:uestion)?\b\s*\.?|to\s+Q(?=\d))?\s*[\-–—(\[]?\s*)"
    rf"{_NUM}{_parts(_GLUED + '|' + chr(92) + 's')}(?P<sep>(?:{_SEP}){{0,2}})\s*(?P<rest>.*)$", re.I)
_A = re.compile(rf"^\s*A\s*\.?\s*(?P<num>\d{{1,3}}){_parts(_GLUED)}(?P<sep>{_SEP})\s*(?P<rest>.*)$", re.I)
_BARE = re.compile(rf"^\s*[(\[]?\s*{_NUM}{_parts(_GLUED)}(?P<sep>{_SEP}|\t|)\s*(?P<rest>.*)$", re.I)
_MISREAD = re.compile(  # "Q.1" read as "0.1", "0 1" or "O.1"
    rf"^\s*[0Oo]\s*[.\s]\s*(?P<num>[1-9][0-9]?){_parts(_GLUED)}(?P<sep>(?:{_SEP})?)\s*(?P<rest>.*)$", re.I)
_PART_ALONE = re.compile(rf"^\s*(?:\(\s*(?P<p1>{_PART})\s*\)|(?P<p3>[a-h]|[ivx]{{1,4}})\s*\)|(?P<p2>[a-h])\.(?=\s))\s*(?P<rest>.*)$")
_CONTINUED = re.compile(r"^[\W_]*cont(?:\b|d\b|inu)", re.I)


@dataclass(frozen=True)
class Number:
    """A line that begins like a question number."""
    num: int
    part: str  # "" for the whole question
    rest: str
    rest_with_part: str  # the rest if the question has no such part
    named: bool
    hyphenated: bool = False  # "3-way", "1-The"
    answer: bool = False  # "Ans 1", "A1.": it may follow "Q1" where the question was copied

    @property
    def continued(self) -> bool:
        return bool(_CONTINUED.match(self.rest))


def _squeezed(line: str) -> Tuple[str, List[int]]:
    """The line with one space for every run of them, and where each character stands in `line`. The patterns allow spaces in
    many places: a student's line with hundreds in a row would keep the server busy for minutes."""
    at = [i for i, c in enumerate(line) if not (c.isspace() and i and line[i - 1].isspace())]
    return "".join(line[i] for i in at), [*at, len(line)]


def read(line: str) -> Optional[Number]:
    plain, at = _squeezed(line.translate(_DEVANAGARI))  # one character for one: positions in `at` are positions in `line`
    for pattern in (_NAMED, _A, _MISREAD, _BARE):
        found = pattern.match(plain)
        if not found:
            continue
        raw, part = found["num"], (found["p1"] or found["p2"] or found["p3"] or "").lower()
        digits = raw.translate(_LETTERS)
        if not digits.isdigit() or not 0 < int(digits) <= 500:
            continue
        named = pattern in (_NAMED, _A)
        after = plain[found.end("num"):]
        if raw.isalpha():  # "Ql" is Q1, but "Quell", "Answer logically" and "I think" have no number
            if after[:1].isalpha() or (pattern is _NAMED and len(found["word"]) > 1 and not found["gap"]):
                continue
        if pattern is _NAMED and found["word"].lower().startswith("ans") and not (found["sep"] or part):
            hyphen = found["gap"].strip(" .") in tuple("-–—")
            if "q" not in found["gap"].lower() and (found["rest"][:1].islower() or (hyphen and found["rest"])):
                continue  # "Ans 4 moles", "answer 2 below", "Ans - 42 kg"
        if pattern is _BARE:
            if not (part or found["sep"]):
                continue
            if not part and re.match(r"\s*[.:\-–—]\d", after):
                continue  # 2.5 kg, 2:30 pm, 3-12-2026
        rest_with_part = re.sub(rf"^(?:{_SEP}){{0,2}}\s*", "", line[at[found.end("num")]:]).strip()
        if part and found["p1"] and not rest_with_part.startswith("("):
            rest_with_part = line[at[found.start("p1") - 1]:].strip()
        return Number(int(digits), part, line[at[found.start("rest")]:].strip(), rest_with_part, named,
                      bool(not named and re.match(r"[\-–—][^\W\d_]", after)),
                      pattern is _A or (pattern is _NAMED and found["word"].lower().startswith(("ans", "उत्तर"))))
    return None


def _part_alone(line: str) -> Optional[Tuple[str, str]]:
    found = _PART_ALONE.match(line)
    return ((found["p1"] or found["p2"] or found["p3"]).lower(), found["rest"].strip()) if found else None


def _split(question_id: str) -> Tuple[int, str]:
    found = re.fullmatch(r"Q(\d+)([a-z]*)", question_id)
    return (int(found[1]), found[2]) if found else (0, "")


def _key(question_id: str) -> tuple:
    num, part = _split(question_id)
    return num, (0, 0) if not part else (2, _ROMAN.index(part)) if part in _ROMAN else (1, ord(part[0]))


@dataclass
class Decision:
    markers: List[List[Tuple[int, str, str]]]  # per page: line, question id, the text after the number
    replaced: List[Dict[int, str]]  # per page: line -> its text without the "(a)" that was taken as a number
    doubtful: Set[str] = field(default_factory=set)  # where these answers start or end is uncertain


class _Sheet:
    def __init__(self, pages: Sequence[Sequence[str]], expected: Optional[Sequence[str]], mid_row: Sequence[Set[int]]):
        self.pages, self.mid_row = pages, mid_row
        self.expected = None if expected is None else set(expected)
        self.numbers = [[read(line) for line in page] for page in pages]
        for page, numbers in enumerate(self.numbers):
            for i in mid_row[page]:
                if numbers[i] and not numbers[i].named:
                    numbers[i] = None
        ids = [(n, self.resolve(n)[0]) for numbers in self.numbers for n in numbers if n]
        ids = [(n, qid) for n, qid in ids if qid]
        self.names_them = bool(ids) and ids[0][0].named
        self.named = {qid for n, qid in ids if n.named}
        self.out = Decision([[] for _ in pages], [{} for _ in pages])
        self.current: Optional[str] = None
        self.before: Dict[str, Optional[str]] = {}  # each question found: the answer that was open when it was
        self.page_of_current = -1
        self.last_point = 0  # of a list inside the open answer
        self.after_repeat = False
        self.last_answer, self.last_part = False, ""  # of the last number
        self.heading: Optional[Tuple[int, int, int, bool]] = None  # "Q2." of a question that has only parts: page, line, number, named

    def resolve(self, n: Number) -> Tuple[Optional[str], str]:
        whole, part = f"Q{n.num}", f"Q{n.num}{n.part}"
        if self.expected is None or part in self.expected:
            return part, n.rest
        return (whole, n.rest_with_part) if whole in self.expected else (None, "")

    def doubt(self, *ids: Optional[str]) -> None:
        self.out.doubtful |= {qid for qid in ids if qid}

    def parts_of(self, num: int) -> List[str]:
        return sorted((q for q in self.expected or () if _split(q)[0] == num and _split(q)[1]), key=_key)

    def start(self, page: int, line: int, qid: str, rest: str) -> None:
        self.out.markers[page].append((line, qid, rest))
        self.before.setdefault(qid, self.current)
        self.current, self.page_of_current = qid, page
        self.heading = None

    def decide(self) -> Decision:
        for page, lines in enumerate(self.pages):
            for i, line in enumerate(lines):
                n = self.numbers[page][i]
                qid, rest = self.resolve(n) if n else (None, "")
                if qid and n.named:
                    self.named_number(page, i, n, qid, rest)
                elif qid:
                    self.bare_number(page, i, n, qid, rest)
                elif n:
                    self.unknown_number(page, i, n)
                else:
                    self.part_alone(page, i, line)
        self.end_heading()
        return self.out

    def named_number(self, page: int, i: int, n: Number, qid: str, rest: str) -> None:
        self.end_heading()
        if qid in self.before and not n.continued:
            goes_on = qid == self.current and (page != self.page_of_current or n.answer != self.last_answer
                                               or n.part != self.last_part)
            if not goes_on:  # two answers under one number, or a sentence such as "Q1 above"
                self.doubt(qid, self.current)
        if i in self.mid_row[page]:
            self.doubt(qid, self.current)
        self.last_answer, self.last_part = n.answer, n.part
        self.start(page, i, qid, rest)
        self.last_point, self.after_repeat = 0, False

    def bare_number(self, page: int, i: int, n: Number, qid: str, rest: str) -> None:
        repeated = False
        if self.names_them:
            point = not n.part and n.num == self.last_point + 1
            if qid in self.named or (point and self.last_point):
                if not point and not n.hyphenated:
                    self.doubt(self.current)
                self.last_point = n.num if point or n.num == 1 else 0
                return
            self.last_point = n.num
            if self.expected is not None or n.num == 1:
                self.doubt(qid, self.current)
        elif qid in self.before and not n.continued:
            if qid == self.current and page == self.page_of_current:
                if n.part == self.last_part:  # not the next part of a question asked as a whole
                    self.doubt(qid, self.before[qid])
                    self.after_repeat = True
                self.last_part = n.part
                return
            if qid != self.current:
                self.doubt(qid, self.current, self.before[qid])
                repeated = True
        elif self.after_repeat or (self.before and _key(qid) < max(map(_key, self.before))):
            self.doubt(qid, self.current)
        self.end_heading()
        self.start(page, i, qid, rest)
        self.after_repeat, self.last_part = repeated, n.part

    def unknown_number(self, page: int, i: int, n: Number) -> None:
        if not n.part and self.parts_of(n.num) and (n.named or not self.names_them):
            self.end_heading()
            self.heading = (page, i, n.num, n.named)
        elif n.named:  # the number of a question that this paper does not have
            self.doubt(self.current)

    def end_heading(self) -> None:
        """No part followed the number of a question that has only parts: its text stays in the answer before it."""
        if self.heading and self.heading[3]:
            self.doubt(self.current)
        self.heading = None

    def part_alone(self, page: int, i: int, line: str) -> None:
        found = _part_alone(line)
        num = self.heading[2] if self.heading else _split(self.current)[0] if self.current else 0
        parts = self.parts_of(num) if found and num else []
        if not parts or f"Q{num}{found[0]}" not in parts:
            return
        if i in self.mid_row[page] and not (self.heading and self.heading[:2] == (page, i - 1)):
            return
        qid, (part, rest) = f"Q{num}{found[0]}", found
        if qid in self.named:
            self.after_repeat = True  # a list with letters: "(b)" may be its next point
            return
        if qid in self.before:
            self.doubt(qid, self.current)
            self.after_repeat = True
            return
        turn = parts.index(qid) - (0 if self.heading else parts.index(self.current) + 1 if self.current in parts else 0)
        if turn < 0:
            return
        if turn > 0 or self.after_repeat:
            self.doubt(qid, self.current)
        self.after_repeat = False
        if self.heading and self.heading[0] == page:
            _, at, _, _ = self.heading
            self.out.replaced[page][i] = rest
            rest, i = self.numbers[page][at].rest, at
        elif self.heading:
            self.doubt(self.current)
        self.start(page, i, qid, rest)


def decide(pages: Sequence[Sequence[str]], expected: Optional[Sequence[str]] = None,
           mid_row: Optional[Sequence[Set[int]]] = None) -> Decision:
    """`pages`: the lines of each page. `expected`: the ids of the questions asked, normalised (Q1, Q2a); None: any number
    counts. `mid_row`: per page, the lines that have other writing on their left."""
    return _Sheet(pages, expected, mid_row or [set() for _ in pages]).decide()
