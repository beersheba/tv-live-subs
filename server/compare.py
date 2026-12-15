"""Compare runs of the same recording (JSONL from test_client.py / soniox_client.py --out).

    uv run python compare.py rec.local.jsonl rec.soniox.jsonl [--ref rec.ref.txt] [--source]

Prints a summary per run (lines, lag where known, source WER against a hand-checked reference
transcript if given) and then all lines merged on one timeline, so the translations can be read
side by side.
"""
import argparse
import json
import re
import statistics
from pathlib import Path

_NIQQUD = re.compile(r"[֑-ׇ]")
_PUNCT = re.compile(r"[^\w\s]")


def words(text: str) -> list[str]:
    """Words for WER: no niqqud, punctuation, geresh/gershayim (צה"ל = צהל) or case."""
    return _PUNCT.sub("", _NIQQUD.sub("", text)).lower().split()


def wer(ref: list[str], hyp: list[str]) -> float:
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1] / max(1, len(ref))


def label(path: str) -> str:
    """rec.soniox.jsonl -> soniox; rec.jsonl -> rec."""
    parts = Path(path).name.split(".")
    return parts[-2] if len(parts) > 2 else parts[0]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("runs", nargs="+", help="JSONL files")
    p.add_argument("--ref", help="reference transcript of the source (plain text)")
    p.add_argument("--source", action="store_true", help="show source text in the timeline too")
    a = p.parse_args()

    ref = words(Path(a.ref).read_text(encoding="utf-8")) if a.ref else None
    runs = {label(f): [json.loads(x) for x in Path(f).read_text(encoding="utf-8").splitlines() if x.strip()]
            for f in a.runs}
    width = max(map(len, runs))

    for name, lines in runs.items():
        source = " ".join(x["text"] for x in lines)
        lags = [x["lag"] for x in lines if x.get("lag") is not None]
        stats = [f"{len(lines)} lines", f"{len(words(source))} source words"]
        if lags:
            stats.append(f"lag median {statistics.median(lags):.1f}s, max {max(lags):.1f}s")
        if ref is not None:
            stats.append(f"WER {wer(ref, words(source)):.1%}")
        print(f"{name:>{width}}: {', '.join(stats)}")
    print()

    timeline = sorted(((name, x) for name, lines in runs.items() for x in lines), key=lambda r: r[1]["t"])
    for name, x in timeline:
        print(f"[{x['t']:6.1f}s] {name:>{width}}  {x['translation']}")
        if a.source:
            print(f"{'':{width + 11}}{x['text']}")


if __name__ == "__main__":
    main()
