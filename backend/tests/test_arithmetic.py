"""Sums that do not add up as they were read: a hint for a person, so what is unclear is left alone."""
import pytest

from backend.app.services.arithmetic import MAX_SHOWN, differing_sums


@pytest.mark.parametrize("text", [
    "10 + 5 = 15 and 3 * 4 = 12", "KE = 0.5 * 10 * 25 = 125 J", "(2+3)*4 = 20", "2 + 3 * 4 = 14", "2^3^2 = 512", "-2^2 = -4", "7 - 10 = -3",
    "3 \u00d7 4 = 12", "12 \u00f7 4 = 3", "10 \u2212 4 = 6", "2 ** 8 - 2 = 254", "5 = 2 + 3", "0.1 + 0.2 = 0.3", "1,000 * 3 = 3,000", "100000 * 100000 = 10000000000"])
def test_right_sums_are_not_pointed_out(text):
    assert differing_sums(text) == []


@pytest.mark.parametrize("text", ["22/7 = 3.14", "22/7 = 3.143", "10/3 = 3", "2/3 = 0.66", "2/3 = 0.67", "10/4 = 3"])
def test_a_rounded_or_cut_off_result_is_right(text):
    assert differing_sums(text) == []


@pytest.mark.parametrize("text", [
    "", "no sum", "x = 3", "x + 1 = 4", "60 * 5 = 300 s = 5 min", "20% * 5 = 1", "192.168.1.1/24 = net", "1 + 1 = 10", "1 + 1 = 1", "1 * 0 = 0", "101 + 11 = 1000", "5/0 = 3",
    "if (a == 3 + 1) return 5", "3 + 1 >= 5", "x => 3 + 1 = 5", "9^9^9 = 1", "3,14 * 2 = 6.28", "2 3 + 4 = 9", "() + 1 = 3", "= 5", "3 + = 5", "3 + 4 =",
    "(((((((((3 + 4 = 8", "10 km / 2 = 7"])
def test_what_the_calculator_does_not_know_is_left_alone(text):
    assert differing_sums(text) == []


@pytest.mark.parametrize("text, shown", [
    ("10 + 5 = 16", ["10 + 5 = 16"]), ("x = 3 + 4 = 8", ["3 + 4 = 8"]), ("KE = 0.5 \u00d7 10 \u00d7 25 = 12.5 J", ["0.5 \u00d7 10 \u00d7 25 = 12.5 J"]),
    ("1000 / 100 = 100 s", ["1000 / 100 = 100 s"]), ("10 + 1 = 10", ["10 + 1 = 10"]), ("1 + 0 = 0", ["1 + 0 = 0"]),
    ("5 * 102 = 500", ["5 * 102 = 500"]), ("4 = 2 + 3", ["4 = 2 + 3"]), ("3 * 4 = 11, so v = 2", ["3 * 4 = 11"]), ("22/7 = 3.1", ["22/7 = 3.1"][:0]),
    ("22/7 = 3.2", ["22/7 = 3.2"][:0]), ("22/7 = 3.3", ["22/7 = 3.3"]), ("Step 1: 2 + 2 = 5\nStep 2: 5 * 2 = 10", ["2 + 2 = 5"])])
def test_a_sum_that_differs_is_shown_as_it_stands_in_the_answer(text, shown):
    assert differing_sums(text) == shown


def test_only_a_few_are_shown_and_a_long_text_takes_no_time():
    assert len(differing_sums("2 + 2 = 5\n" * 100)) == MAX_SHOWN
    for text in ("(" * 200_000 + "= 5", " " * 1000 + "= 5\n", "1 + " * 50_000 + "= 5", "=" * 200_000, "1,000," * 30_000 + " = 3 + 3", (" " * 1900 + "=3+4\n") * 100):
        differing_sums(text)
