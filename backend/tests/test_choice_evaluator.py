"""Choice questions: fixed rules compare the option, and say nothing where anything would have to be interpreted."""
import pytest

from backend.app.services.choice_evaluator import chosen, judge, options

LINES = "Which protocol is connection-oriented? [1 mark]\n(a) UDP\n(b) TCP\n(c) IP\n(d) ARP"
GIVEN = {"a": "udp", "b": "tcp", "c": "ip", "d": "arp"}
ONE = [{"description": "Correct option"}]


@pytest.mark.parametrize("question", [
    LINES, "Which?\nA. UDP\nB. TCP\nC. IP\nD. ARP", "Which?\n A) UDP\n B) TCP\n C) IP\n D) ARP", "Which?\na: UDP\nb: TCP\nc: IP\nd: ARP",
    "Which? (a) UDP (b) TCP (c) IP (d) ARP", "Which?\nA) UDP  B) TCP  C) IP  D) ARP", "Which?\n(\uff21) UDP\n(B) TCP".replace("\uff21", "A") + "\n(C) IP\n(D) ARP"])
def test_options_are_found_in_lines_and_beside_each_other(question):
    assert options(question) == GIVEN


@pytest.mark.parametrize("question", [
    "", "Explain TCP.", "Which?\n(a) UDP", "Which?\n(a) UDP\n(c) IP", "Which?\n(b) TCP\n(c) IP", "Which?\n(a) UDP\n(b) TCP\n(b) IP",
    "Which?\n(a) TCP\n(b) TCP", "Which?\n(a) UDP\n(a) TCP"])
def test_a_gap_or_a_repeated_letter_means_that_the_options_were_not_read(question):
    assert options(question) == {}


@pytest.mark.parametrize("text", ["b", "B", "(b)", "b)", "b.", " [B] ", "Ans: b", "Answer - (b)", "Option B", "The correct answer is b", "correct option: (B)",
                                  "b) TCP", "(b) tcp.", "B - TCP", "TCP", "tcp.", "Ans. TCP", "b TCP", "The answer is option b"])
def test_what_names_an_option(text):
    assert chosen(text, GIVEN) == "b"


@pytest.mark.parametrize("text", [
    "", " ", "?", "e", "6", "a b", "a, b", "a or b", "b c", "(a) (b)", "b) UDP", "a) TCP", "not b", "b is wrong", "TCP is wrong", "TCP because it has a handshake",
    "UDP TCP", "b\nc", "bb", "a connection is needed", "because", "x) b"])
def test_what_does_not_is_left_to_a_person(text):
    """Above all the letter of one option with the words of another, and two letters."""
    assert chosen(text, GIVEN) is None


@pytest.mark.parametrize("answer, right", [("b", True), ("(b) TCP", True), ("TCP", True), ("a", False), ("UDP", False), ("d) ARP", False)])
@pytest.mark.parametrize("key", ["b", "(b) TCP", "TCP", "Ans: B"])
def test_the_chosen_option_is_compared_with_the_model_answer(answer, key, right):
    verdict = judge(LINES, key, answer, ONE)
    assert verdict.right is right and verdict.is_choice and "option b" in verdict.reason


@pytest.mark.parametrize("answer", ["", "b or c", "b) UDP", "6", "TCP, because it is reliable"])
def test_an_answer_that_is_no_clear_option_is_never_wrong(answer):
    verdict = judge(LINES, "b", answer, ONE)
    assert verdict.right is None and verdict.student_unclear and verdict.is_choice


@pytest.mark.parametrize("question, key, criteria, says", [
    ("Explain TCP.", "b", ONE, "options could not be read"),
    (LINES, "The client sends SYN", ONE, "not exactly one"),
    (LINES, "b and c", ONE, "not exactly one"),
    (LINES, "(b) TCP because it has a handshake", ONE, "not exactly one"),
    (LINES, "b", [], "criterion"),
    (LINES, "b", [*ONE, {"description": "Names the handshake"}], "criterion"),
    (LINES, "b", [{"description": "Correct option with a reason"}], "reason"),
    (LINES.replace("Which", "Choose and justify: which"), "b", ONE, "reason"),
    (LINES.replace("Which", "Select all that apply. Which"), "b", ONE, "more than one option")])
def test_a_question_that_asks_for_more_is_left_to_a_person(question, key, criteria, says):
    verdict = judge(question, key, "b", criteria)
    assert verdict.right is None and not verdict.is_choice and says in verdict.reason


LETTERS = "Which language was Unix rewritten in?\n(a) C\n(b) Java\n(c) Python\n(d) B"
NUMBERS = "Solve it.\n(a) 1\n(b) -1\n(c) 0.5\n(d) 5"
POWERS = "How many?\n(a) 102\n(b) 10^2\n(c) 12"


@pytest.mark.parametrize("question, text, letter", [
    # "C" is the words of option a and the letter of option c: nobody can tell which was meant.
    (LETTERS, "C", None), (LETTERS, "Ans: B", None), (LETTERS, "(c)", "c"), (LETTERS, "c) Python", "c"), (LETTERS, "(a) C", "a"), (LETTERS, "a", "a"),
    (LETTERS, "Java", "b"), (LETTERS, "c) C", None),
    # A sign or a point is part of the number.
    (NUMBERS, "a -1", None), (NUMBERS, "a)-1", None), (NUMBERS, "a) -1", None), (NUMBERS, "b -1", "b"), (NUMBERS, "b)-1", "b"), (NUMBERS, "-1", "b"),
    (NUMBERS, "a - 1", None), (NUMBERS, "\u22121", "b"), (NUMBERS, ".5", "c"), (NUMBERS, "c) .5", "c"), (NUMBERS, "5.", "d"), (NUMBERS, "d. 5", "d"),
    # A power is not two more digits.
    (POWERS, "10\u00b2", "b"), (POWERS, "102", "a"), (POWERS, "a) 10\u00b2", None)])
def test_an_option_that_could_be_another_one_is_left_to_a_person(question, text, letter):
    assert chosen(text, options(question)) == letter


def test_a_right_answer_is_not_called_wrong_because_two_options_look_alike():
    assert judge(LETTERS, "(c) Python", "C", ONE).right is None
    assert judge(LETTERS, "C", "(a)", ONE) == judge(LETTERS, "C", "(c)", ONE)  # the model answer itself is unclear
    assert judge(NUMBERS, "(c) 0.5", ".5", ONE).right is True


def test_a_long_text_does_not_keep_the_server_busy():
    for text in ("(a) x " * 30_000, "a" * 200_000, " " * 200_000, "(" * 200_000, "answer is " * 20_000):
        judge(text, text, text, ONE)
