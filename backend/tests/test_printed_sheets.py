"""The made-up printed sheets of the OCR benchmark: the same each time, valid for the benchmark, and summed up correctly."""
import json

from backend.benchmarks.handwriting import printed
from backend.benchmarks.handwriting.dataset import load_dataset


def test_the_dataset_is_the_same_each_time_and_the_benchmark_accepts_it(tmp_path):
    first, again = (printed.make(tmp_path / name, ["clean", "noisy"]) for name in ("a", "b"))
    assert first.read_bytes() == again.read_bytes()
    for sheet in (tmp_path / "a/sheets").iterdir():
        assert sheet.read_bytes() == (tmp_path / "b/sheets" / sheet.name).read_bytes()
    dataset = load_dataset(first)
    assert len(dataset.samples) == 8 and dataset.provenance == "test-fixture"
    assert dataset.samples[0].pages[0][0] == "Q1(a) The client sends a SYN segment to the server."


def test_the_summary_adds_up_edits_and_not_averages(tmp_path):
    def sample(name, edits, chars, correct):
        return {"sample_id": name, "status": "evaluated", "ocr_confidence": 0.9, "mapping": {"correct": correct, "questions": 3},
                "metrics": {"char_edits": edits, "ref_chars": chars, "word_edits": edits, "ref_words": 10}}
    (tmp_path / "results.json").write_text(json.dumps({"samples": [sample("clean.a", 1, 10, 3), sample("clean.b", 0, 90, 2)]}))
    assert printed.summary([tmp_path]).splitlines()[2:] == ["| clean | 2 | 1.0% | 5.0% | 5 of 6 | 90.0% |"]
