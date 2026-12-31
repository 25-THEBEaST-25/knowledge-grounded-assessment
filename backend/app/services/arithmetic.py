"""Finds sums in an answer that do not add up as they were read: "10 + 5 = 16". Fixed rules, no AI.

Only a hint for the person who marks: it can be the student's slip, or a sign, a point or a power that was misread ("10²" as
"102"). It changes no marks. It is careful in one direction: whatever has letters, a percentage or a notation it does not know
in it is left alone, and so is a rounded result. Nothing is run as code: the text goes through the small calculator below."""
import re
from typing import List, Optional

MAX_SHOWN = 5
_MAX_LENGTH = 80  # of one side; a longer one is no simple sum
_LINE_LENGTH = 2000
_SIGNS = str.maketrans({"×": "*", "✕": "*", "·": "*", "÷": "/", "−": "-", "–": "-", "—": "-", "[": "(", "]": ")", "{": "(", "}": ")"})
_THOUSANDS = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?![\d,])")
_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?|\.\d+)|(\*\*|[-+*/^()]))")
_RESULT = re.compile(r"^\s*(-?\s*\d+(?:\.\d+)?)\s*(?:[^\W\d_]{1,12}(?:/[^\W\d_]{1,5})?)?\s*[.,;]?\s*$")  # "12", "2.5 kg", "300 m/s."
_COMPARISON = re.compile(r"[<>!=]=|=>")  # in code
_BREAK = re.compile(r"[;:]|,\s|\b(?:so|then|and|or|hence|therefore)\b", re.I)
_OPERATOR = re.compile(r"[\d)]\s*[-+*/^]\s*[-(\d.]")


class _NoSum(ValueError):
    pass


class _Calculator:
    """+ - * / ^ and brackets, with the usual precedence."""

    def __init__(self, text: str):
        self.tokens: List[str] = []
        at = 0
        text = text.strip()
        while at < len(text):
            found = _TOKEN.match(text, at)
            if not found:
                raise _NoSum
            self.tokens.append(found[1] or found[2].replace("**", "^"))
            at = found.end()
        self.at = 0

    def _next(self) -> str:
        return self.tokens[self.at] if self.at < len(self.tokens) else ""

    def _take(self) -> str:
        token = self._next()
        self.at += 1
        return token

    def value(self) -> float:
        out = self._sum()
        if self._next():
            raise _NoSum
        return out

    def _sum(self) -> float:
        out = self._product()
        while self._next() in ("+", "-"):
            out = out + self._product() if self._take() == "+" else out - self._product()
        return out

    def _product(self) -> float:
        out = self._signed()
        while self._next() in ("*", "/"):
            if self._take() == "*":
                out *= self._signed()
            else:
                by = self._signed()
                if by == 0:
                    raise _NoSum
                out /= by
        return out

    def _signed(self) -> float:
        if self._next() == "-":
            self._take()
            return -self._signed()
        return self._power()

    def _power(self) -> float:
        base = self._atom()
        if self._next() != "^":
            return base
        self._take()
        exponent = self._signed()
        if abs(exponent) > 64 or abs(base) > 1e6 or (base == 0 and exponent < 0) or (base < 0 and exponent != int(exponent)):
            raise _NoSum
        return base ** exponent

    def _atom(self) -> float:
        token = self._take()
        if token == "(":  # noqa: S105  a piece of a sum
            out = self._sum()
            if self._take() != ")":
                raise _NoSum
            return out
        if not token or not (token[0].isdigit() or token[0] == "."):
            raise _NoSum
        return float(token)


def _calculated(side: str) -> Optional[float]:
    if not _OPERATOR.search(side):
        return None
    try:
        return _Calculator(side).value()
    except (_NoSum, OverflowError, RecursionError):
        return None


def _agrees(calculated: float, written: str) -> bool:
    """Whether the written number can be the calculated one, rounded or cut off at the places it shows."""
    number = written.replace(" ", "")
    unit = 10.0 ** -len(number.partition(".")[2])
    return abs(calculated - float(number)) < unit * (1 - 1e-9) or abs(calculated - float(number)) <= 1e-9 * abs(calculated)


def _right_in_binary(sum_side: str, number: str) -> bool:
    """"1 + 1 = 10" is right in binary, and "1 + 1 = 1" in Boolean algebra."""
    digits = re.findall(r"[\d.]+", sum_side)
    if any(set(x) - {"0", "1"} for x in [*digits, number]):
        return False
    value = _calculated(re.sub(r"\d+", lambda found: str(int(found[0], 2)), sum_side))
    return value == int(number, 2) or (number == "1" and value is not None and value >= 1 and all(len(x) == 1 for x in digits))


def _side(text: str) -> str:
    """As the calculator reads it. Nothing from a text that is too long."""
    text = " ".join(text.split())
    return _THOUSANDS.sub(lambda found: found[0].replace(",", ""), text.translate(_SIGNS)) if len(text) <= _MAX_LENGTH else ""


def differing_sums(text: str) -> List[str]:
    """The sums as they stand in the text, at most MAX_SHOWN: both sides of an "=" of which one is a sum and the other a number."""
    out: List[str] = []
    for line in (text or "").splitlines():
        line = line[:_LINE_LENGTH]
        if "=" not in line or _COMPARISON.search(line):
            continue
        sides = line.split("=")
        for left, right in zip(sides, sides[1:]):
            left, right = _BREAK.split(left)[-1], _BREAK.split(right)[0]  # "x is 3; 2 + 2 = 5, so ..."
            for sum_side, number_side in ((_side(left), _side(right)), (_side(right), _side(left))):
                value, number = _calculated(sum_side), _RESULT.match(number_side)
                if value is not None and number and not _agrees(value, number[1]) and not _right_in_binary(sum_side, number[1]):
                    out.append(" ".join(f"{left} = {right}".split()))
                    break
            if len(out) == MAX_SHOWN:
                return out
    return out
