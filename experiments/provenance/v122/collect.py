"""Two fresh selector runs must agree exactly, including errors."""

from pathlib import Path
from collections import Counter
import sys, json, hashlib


def parse(p):
    [line] = [l[7:] for l in p.read_text().splitlines() if l.startswith("RESULT ")]
    return json.loads(line)


def run(d):
    answers = parse(d / "final1.log")
    if (
        answers != parse(d / "final2.log")
        or answers.keys() != json.loads((d / "plan.json").read_text()).keys()
    ):
        raise ValueError("selector runs differ")
    dest = d / "selection.json"
    raw = (json.dumps(answers, sort_keys=True, indent=2) + "\n").encode()
    if not dest.exists():
        with dest.open("xb") as f:
            f.write(raw)
    if dest.read_bytes() != raw:
        raise ValueError("existing data")
    print(hashlib.sha256(raw).hexdigest())
    for mode in ("default", "include", "cache"):
        print(
            mode,
            Counter(
                "error"
                if "error" in v[mode]
                else "files"
                if v[mode]["files"]
                else "directory"
                if v[mode].get("entries")
                else "empty"
                for v in answers.values()
            ),
        )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
