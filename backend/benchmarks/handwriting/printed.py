"""Makes a dataset of printed answer sheets whose text is known, for the benchmark in this folder.

    python -m backend.benchmarks.handwriting.printed --out datasets/handwriting/printed
    python -m backend.benchmarks.handwriting --dataset datasets/handwriting/printed/manifest.json --out benchmark-results/printed
    python -m backend.benchmarks.handwriting.printed --summary benchmark-results/printed

The words are made up, so no student's work is needed, and the expected text is exact because the picture is drawn from it. Each text is
drawn once clean and once for each defect of a photo or scan. The same command draws the same pictures. This measures reading PRINT and
finding the questions. It says nothing about handwriting: docs/handwriting-validation.md."""
import argparse
import json
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ANSWERS = {
    "networks": {"Q1a": ["The client sends a SYN segment to the server.", "The server replies with SYN and ACK.", "The client then sends an ACK."],
                 "Q1b": ["The sliding window limits the data in flight,", "so a slow receiver is not flooded."],
                 "Q2": ["A router forwards packets between networks", "by looking at the destination address."]},
    "databases": {"Q1a": ["A primary key identifies every row of a table.", "It is unique and never empty."],
                  "Q1b": ["A foreign key points to a row of another table."],
                  "Q2": ["In third normal form no attribute depends on", "another attribute that is not a key."],
                  "Q3": ["A transaction is atomic: all of it happens or", "nothing happens, even after a power failure."]},
    "systems": {"Q1a": ["A process has its own memory. Threads of one", "process share the memory and the open files."],
                "Q1b": ["Deadlock needs four conditions: mutual exclusion,", "hold and wait, no preemption and circular wait."],
                "Q2": ["Paging divides memory into frames of equal size."]},
    "numbers": {"Q1a": ["With 3 bits for the subnet there are 8 subnets", "and 30 hosts in each of them."],
                "Q1b": ["The delay is 12000 bits / 10 Mbps = 1.2 ms."],
                "Q2": ["Efficiency = 1 / (1 + 2 x 0.5) = 50 %"]},
}


def _label(question: str) -> str:
    return f"Q{question[1]}({question[2]})" if len(question) == 3 else f"{question}."


def _draw(answers: dict) -> tuple:
    page = Image.new("L", (1240, 1200), 255)
    draw, font, y, lines = ImageDraw.Draw(page), ImageFont.load_default(34), 90, []
    for question, text in answers.items():
        for i, line in enumerate(text):
            lines.append(f"{_label(question)} {line}" if i == 0 else line)
            draw.text((90, y), lines[-1], font=font, fill=25)
            y += 62
        y += 34
    return page, lines


def _noise(page, seed: int):
    noise = Image.frombytes("L", page.size, random.Random(seed).randbytes(page.width * page.height))
    return Image.blend(page, noise, 0.35)


def _shadow(page, _seed):
    shade = Image.linear_gradient("L").resize(page.size).point(lambda v: 90 + v * 165 // 255)
    return Image.composite(page, Image.new("L", page.size, 0), shade)


CONDITIONS = {
    "clean": lambda page, seed: page,
    "blurred": lambda page, seed: page.filter(ImageFilter.GaussianBlur(2.2)),
    "noisy": _noise,
    "faint": lambda page, seed: ImageEnhance.Contrast(page).enhance(0.25),
    "shadow": _shadow,
    "tilted-3-degrees": lambda page, seed: page.rotate(3, fillcolor=255, resample=Image.Resampling.BICUBIC),
    "small": lambda page, seed: page.resize((page.width * 2 // 5, page.height * 2 // 5), Image.Resampling.LANCZOS),
    # So bad that reading is expected to suffer:
    "badly-blurred": lambda page, seed: page.filter(ImageFilter.GaussianBlur(5)),
    "very-small": lambda page, seed: page.resize((page.width // 5, page.height // 5), Image.Resampling.LANCZOS),
    "tilted-15-degrees": lambda page, seed: page.rotate(15, expand=True, fillcolor=255, resample=Image.Resampling.BICUBIC),
    "sideways": lambda page, seed: page.transpose(Image.Transpose.ROTATE_90),
}


def make(out: Path, only=tuple(CONDITIONS)) -> Path:
    (out / "sheets").mkdir(parents=True, exist_ok=True)
    samples = []
    for number, (topic, answers) in enumerate(ANSWERS.items()):
        page, lines = _draw(answers)
        for condition in only:
            name = f"{condition}.{topic}"
            CONDITIONS[condition](page, number).save(out / "sheets" / f"{name}.png")
            samples.append({"sample_id": name, "file": f"sheets/{name}.png", "pages": [{"lines": lines}],
                            "answers": {q: "\n".join(text) for q, text in answers.items()}, "notes": condition})
    manifest = out / "manifest.json"
    manifest.write_text(json.dumps({"schema_version": 1, "dataset_id": "printed-made-up", "provenance": "test-fixture", "samples": samples,
                                    "description": "Printed, made-up answers drawn by a program. No handwriting."}, indent=2) + "\n")
    return manifest


def summary(results: list) -> str:
    """The figures of one or more runs for each condition."""
    samples = [s for folder in results for s in json.loads((folder / "results.json").read_text())["samples"]]
    rows = ["| Condition | Sheets | CER | WER | Answers under the right question | OCR confidence |", "| --- | --- | --- | --- | --- | --- |"]
    return "\n".join(rows + [_row(c, part) for c in CONDITIONS if (part := [s for s in samples if s["sample_id"].startswith(f"{c}.")])])


def _row(condition: str, samples: list) -> str:
    if any(s["status"] != "evaluated" for s in samples):
        raise SystemExit(f"{condition}: a sheet was not evaluated; see summary.md of that run")
    m, mapping = [s["metrics"] for s in samples], [s["mapping"] for s in samples]
    rate = [f"{100 * sum(x[wrong] for x in m) / sum(x[total] for x in m):.1f}%" for wrong, total in (("char_edits", "ref_chars"), ("word_edits", "ref_words"))]
    sure = sum(s["ocr_confidence"] or 0 for s in samples) / len(samples)
    return f"| {condition} | {len(samples)} | {rate[0]} | {rate[1]} | {sum(x['correct'] for x in mapping)} of {sum(x['questions'] for x in mapping)} | {100 * sure:.1f}% |"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Printed, made-up answer sheets with a known text.")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--out", type=Path, help="write the dataset to this folder")
    what.add_argument("--summary", type=Path, nargs="+", help="show the results of benchmark runs on it, for each condition")
    parser.add_argument("--only", nargs="+", choices=CONDITIONS, default=list(CONDITIONS), help="only these conditions, for example to run parts side by side")
    args = parser.parse_args(argv)
    print(f"Written: {make(args.out, args.only)}" if args.out else summary(args.summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
