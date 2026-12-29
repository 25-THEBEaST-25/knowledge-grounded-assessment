"""Which numbers on a sheet start an answer. Every case here put text under another question without a word before
December 2026: now it is right, or both answers are flagged. Pure: no database, no OCR."""
import pytest

from backend.app.services import policy
from backend.app.services.answer_mapping import AnswerSheetMapper, DocumentPart
from backend.app.services.ocr_service import OCRLine, OCRResult, build_result
from backend.app.services.question_numbers import decide, read
from backend.app.services.segmentation_service import segment_answers

Q123 = ["Q1", "Q2", "Q3"]


def page(text: str) -> OCRResult:
    return build_result([OCRLine(t, 0.95, [0, i * 40, 400, i * 40 + 30]) for i, t in enumerate(text.split("\n"))], "fake")


def mapped(*pages, expected=None):
    """question -> (its text, whether faculty are told that something is uncertain)"""
    mapper = AnswerSheetMapper(expected or Q123)
    for number, one in enumerate(pages, start=1):
        mapper.add_page(number, page(one) if isinstance(one, str) else one, [800, 1200])
    found = mapper.answers()
    for a in found.values():
        flagged = a.mapping_confidence < policy.review_threshold() or bool(a.flags)
        if flagged:  # whose writing a strip holds is just as uncertain
            assert all(region["bands"] is None for region in a.regions) or a.flags == ["ANSWER_MAY_START_ABOVE"]
    return {key: (a.text, a.mapping_confidence < policy.review_threshold() or bool(a.flags)) for key, a in found.items()}


# ---------- text that only begins with a number ----------
@pytest.mark.parametrize("inside", [
    "Steps are:\n1. SYN is sent\n2. SYN-ACK is returned\n3. ACK is sent", "Layers:\n1) physical\n2) data link\nand so on",
    "the mass was\n2.5 kg after heating", "it starts\n2:30 pm and ends\n3-12-2026 at noon", "it rose by\n3.2% a year",
    "in about\n1-5 days", "V=IR where\nI - current in ampere", "phases:\nI. prophase\nII. metaphase", "it uses a\n3-way handshake",
    "as shown in\nanswer 2 below it holds", "it says\nAnswer logically follows", "table\nSr\tName\n1.\tTCP\n2.\tUDP\n3.\tSCTP",
    "it weighs\nAns 3 moles"])
@pytest.mark.parametrize("where", [0, 1, 2])
def test_a_number_inside_an_answer_stays_there_unchanged(inside, where):
    answers = ["alpha", "beta", "gamma"]
    answers[where] = inside
    found = mapped("\n".join(f"Q{n}. {a}" for n, a in enumerate(answers, start=1)))
    assert found == {f"Q{n}": (a, False) for n, a in enumerate(answers, start=1)}


@pytest.mark.parametrize("inside", ["we obtain\n0.3 mol of water", "see fig\n1 (a) shows it", "ratio\n2: 1 of both"])
def test_a_number_that_is_probably_text_stays_and_is_flagged(inside):
    assert mapped(f"Q1. alpha\nQ2. {inside}\nQ3. gamma") == {"Q1": ("alpha", False), "Q2": (inside, True), "Q3": ("gamma", False)}


def test_a_list_goes_on_over_a_page_end():
    found = mapped("Q1. a\nQ2. b\nQ3. Steps:\n1. SYN", "2. ACK\n3. FIN")
    assert found["Q3"] == ("Steps:\n1. SYN\n2. ACK\n3. FIN", True) and not found["Q1"][1] and not found["Q2"][1]


def test_a_page_without_a_number_goes_on_with_the_open_answer():
    found = mapped("Q1. alpha\nQ2. beta\nQ3. gamma begins", "and goes on here")
    assert found == {"Q1": ("alpha", False), "Q2": ("beta", False), "Q3": ("gamma begins\nand goes on here", True)}


def test_a_number_in_the_middle_of_a_row_starts_nothing():
    def box(text, x, y):
        return OCRLine(text, 0.95, [x, y, x + 300, y + 30])
    found = mapped(build_result([box("Q1. The mass is about", 0, 0), box("2.  kg in total", 310, 0), box("Q2. beta", 0, 40),
                                 box("Q3. gamma: x = ", 0, 80), box("1) + y", 310, 80)], "fake"))
    assert found == {"Q1": ("The mass is about\n2.  kg in total", False), "Q2": ("beta", False), "Q3": ("gamma: x =\n1) + y", False)}


# ---------- when it cannot be known ----------
@pytest.mark.parametrize("sheet, flagged", [
    ("1. Layers:\n1) physical\n2) data link\n2. UDP\n3. x", {"Q1", "Q2", "Q3"}),
    ("1. a\n2. Steps\n1) s\n2) t\n3) u\n3. gamma", {"Q1", "Q2", "Q3"}),
    ("3. Steps\n1. a\n2. b", Q123),
    ("Q1. alpha\nthe number of beta was not read\n2. second point\nQ3. gamma", {"Q1", "Q2"}),
    ("1. alpha\n2. beta\n3. gamma is the same as in\nQ1 above, but slower", {"Q1", "Q3"}),
    ("Q1. alpha\nQ2. beta\nQ2. gamma\nQ3. delta", {"Q2"}),
    ("Q1. alpha\nQ2. beta\nQ7. whose number is this\nQ3. gamma", {"Q2"}),
])
def test_what_cannot_be_known_is_flagged(sheet, flagged):
    assert {key for key, (_, flag) in mapped(sheet).items() if flag} == set(flagged)


@pytest.mark.parametrize("sheet", ["1. alpha\n2. beta\n3. gamma", "1) alpha\n2) beta\n3) gamma", "1-alpha\n2-beta\n3-gamma",
                                   "0.1 alpha\n0.2 beta\n0.3 gamma", "Q3. gamma\nQ1. alpha\nQ2. beta", "1\talpha\n2\tbeta\n3\tgamma",
                                   "१. alpha\n२. beta\n३. gamma", "प्रश्न १ alpha\nप्रश्न २ beta\nप्रश्न ३ gamma",
                                   "Q-1 alpha\nQ. No. 2 beta\nQ(3) gamma", "[1] alpha\n[2] beta\n[3] gamma",
                                   "Ans to Q1 alpha\nAns-2. beta\nQuestion No. 3 gamma"])
def test_an_ordinary_sheet_is_not_flagged(sheet):
    assert mapped(sheet) == {"Q1": ("alpha", False), "Q2": ("beta", False), "Q3": ("gamma", False)}


def test_a_copied_question_and_a_continued_answer_are_not_flagged():
    found = mapped("Q1. What is TCP?\nAns 1. A protocol\nQ2. beta\nQ3. gamma", "Q3. more\nQ1 contd. still more")
    assert found == {"Q1": ("What is TCP?\nA protocol\ncontd. still more", False), "Q2": ("beta", False), "Q3": ("gamma\nmore", False)}


# ---------- parts ----------
PARTS = ["Q1a", "Q1b", "Q2a", "Q2b"]


@pytest.mark.parametrize("sheet", [
    "Q1(a) alpha\n(b) beta\nQ2(a) gamma\n(b) delta", "Q1.\n(a) alpha\n(b) beta\nQ2.\n(a) gamma\n(b) delta",
    "1.\n(a) alpha\n(b) beta\n2.\n(a) gamma\n(b) delta", "Q1a alpha\nQ1b beta\nQ2a gamma\nQ2b delta",
    "1.a) alpha\n1.b) beta\n2.a) gamma\n2.b) delta", "1 a) alpha\nb) beta\n2 a) gamma\nb) delta",
    "1. (a) alpha\nb. beta\n2. (a) gamma\nb. delta"])
def test_the_ways_to_number_parts(sheet):
    assert mapped(sheet, expected=PARTS) == {"Q1a": ("alpha", False), "Q1b": ("beta", False), "Q2a": ("gamma", False), "Q2b": ("delta", False)}


def test_a_copied_question_above_its_parts_is_not_put_into_the_answer_before():
    found = mapped("Q1(a) alpha\n(b) beta\nQ2. Define TCP\nand compare\n(a) gamma\n(b) delta", expected=PARTS)
    assert found["Q1b"] == ("beta", False) and found["Q2a"] == ("Define TCP\nand compare\ngamma", False)


def test_a_list_with_letters_inside_a_part():
    found = mapped("Q1(a) types:\n(a) one\n(b) two\nQ1(b) real\nQ2(a) c\nQ2(b) d", expected=PARTS)
    assert found["Q1a"] == ("types:\n(a) one\n(b) two", False) and found["Q1b"] == ("real", False)
    unknown = mapped("Q1(a) types:\n(a) one\n(b) two\nQ2(a) c\nQ2(b) d", expected=PARTS)
    assert unknown["Q1a"][1] and unknown["Q1b"] == ("two", True)


def test_a_skipped_part_is_flagged_and_a_number_without_parts_is_not_lost():
    assert mapped("Q1.\n(b) beta\nQ2(a) c\nQ2(b) d", expected=PARTS)["Q1b"] == ("beta", True)
    found = mapped("Q1(a) alpha\nQ1(b) beta\nQ2. gamma without its letter", expected=["Q1a", "Q1b", "Q2a"])
    assert found["Q1b"] == ("beta\nQ2. gamma without its letter", True)


def test_a_part_that_was_not_asked_for_stays_in_its_answer():
    assert mapped("Q1. alpha\nQ2(a) one\nQ2(b) two\nQ3. gamma")["Q2"] == ("(a) one\n(b) two", False)


# ---------- the heading of the sheet ----------
def test_the_name_above_the_first_number_is_in_no_answer_and_not_lost():
    mapper = AnswerSheetMapper(Q123)
    mapper.add_page(1, page("Name: Made Up  Roll 12\nQ1. alpha\nQ2. beta\nQ3. gamma"), [800, 1200])
    found = mapper.answers()
    assert found["Q1"].text == "alpha" and found["Q1"].flags == [] and mapper.above_first_number == "Name: Made Up  Roll 12"


def test_a_long_text_above_the_first_number_may_be_an_answer():
    long = " ".join(["word"] * 30)
    mapper = AnswerSheetMapper(Q123)
    mapper.add_page(1, page(f"{long}\nQ1. alpha\nQ2. beta\nQ3. gamma"), [800, 1200])
    found = mapper.answers()
    assert mapper.above_first_number == long and found["Q1"].flags == ["ANSWER_MAY_START_ABOVE"] and not found["Q2"].flags


def test_a_typed_document_is_decided_the_same_way():
    typed = "Made Up Person\nQ1. alpha\nQ2. Steps:\n1. one\n2. two\nQ3. gamma".split("\n")
    lines = [OCRLine(t, 1.0, [0, 0, 0, 0]) for t in typed]
    mapper = AnswerSheetMapper(Q123)
    mapper.add_document([DocumentPart(OCRResult(text="\n".join(typed), lines=lines, mean_confidence=1.0))])
    found = mapper.answers()
    assert {k: (a.text, a.flags) for k, a in found.items()} == {
        "Q1": ("alpha", []), "Q2": ("Steps:\n1. one\n2. two", []), "Q3": ("gamma", [])}
    assert mapper.above_first_number == "Made Up Person"


# ---------- one line, and faculty's own documents ----------
@pytest.mark.parametrize("line", ["Quell. x", "Ans I think", "AI: x", "A cell", "In 1990 y", "2 H2 + O2", "1990. x", "Quiz 1", "I think",
                                  "e.g. this", "", "   ", "0. x", "Ans - 42 kg"])
def test_lines_that_are_no_number_at_all(line):
    assert read(line) is None


def test_a_list_in_a_model_answer_does_not_become_other_questions():
    found = segment_answers("Q1. Handshake:\n1. SYN\n2. SYN-ACK\n3. ACK\nQ2. beta\nQ3a. gamma")
    assert {s.question_id: s.text for s in found.segments} == {"Q1": "Handshake:\n1. SYN\n2. SYN-ACK\n3. ACK", "Q2": "beta", "Q3a": "gamma"}


def test_no_text_is_ever_lost_or_duplicated():
    """Whatever the numbers on a sheet look like, each word of it is in exactly one place."""
    import random
    rng = random.Random(7)
    starts = ["", "", "1. ", "2) ", "3: ", "Q1. ", "Q2 ", "Q3) ", "Q7. ", "(a) ", "(b) ", "b. ", "Q2(a) ", "2.5 ", "Ans 1. ", "I. ", "Q1\n", "2.\n"]
    for expected in (Q123, PARTS, ["Q1", "Q2a", "Q2b", "Q3"]):
        for _ in range(400):
            words = [f"w{n}w" for n in range(12)]
            pages = ["\n".join(rng.choice(starts) + w for w in words[at:at + 4]) for at in (0, 4, 8)]
            mapper = AnswerSheetMapper(expected)
            for number, one in enumerate(pages, start=1):
                mapper.add_page(number, page(one), [800, 1200])
            found = mapper.answers()
            everything = " ".join([mapper.above_first_number, *(a.text for a in found.values())])
            assert sorted(w for w in words if everything.count(w) == 1) == sorted(words), pages


# ---------- hostile text ----------
SEEDS = (" ", "\n", " \n", "\t", "Q", "Q ", "Q No ", "Ans ", "1", "1.", "1 .", "1)", "(a)", "(", "- ", "0 ", "0 . ", "...", "; ", "<", "</")


@pytest.mark.parametrize("seed", SEEDS)
def test_no_text_keeps_the_server_busy(seed):
    """A sheet or a rubric of 200,000 characters, the most that is accepted, in under two seconds for each step. Before, 300 spaces
    after a "Q" took four seconds, and 3,000 did not come to an end. Python cannot do anything else while it matches a pattern, so
    this would stop the server for everyone."""
    import time

    from backend.app.services import materials_service, orchestrator, prompt_data
    for text in (seed * (200_000 // len(seed)), seed * (200_000 // len(seed)) + "x", "Q" + seed * 50_000 + "No" + seed * 50_000 + "1"):
        for step in (lambda: decide([text.splitlines()], ["Q1", "Q2a"]), lambda: orchestrator.classify_response(text, text),
                     lambda: prompt_data.as_data(text), lambda: prompt_data.tries_to_instruct(text, material=True),
                     lambda: materials_service.parse_rubric_text("Q1\n" + text)):
            began = time.process_time()
            step()
            assert time.process_time() - began < 2


def test_many_spaces_change_nothing_but_the_time():
    wide, narrow = read("Q  \t 1   ( a )   two   words  "), read("Q 1 ( a ) two   words")
    assert (wide.num, wide.part, wide.rest) == (narrow.num, narrow.part, narrow.rest) == (1, "a", "two   words")
    assert read("Q" + " " * 5000 + "1. SYN").rest == "SYN"
