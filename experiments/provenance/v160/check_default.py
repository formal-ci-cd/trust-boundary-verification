"""Compare the default exports of the new binary to the audited v158 evidence."""

import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ablation import REFERENCE, build, check, corpus, record, sha


def test(b, z, prior, out):
    cases = corpus(z)
    b = b.resolve()
    summary = json.loads((prior / "summary.json").read_bytes())
    rows = dict(map(json.loads, (prior / "trials.jsonl").read_bytes().splitlines()))
    check(
        summary["reference"] == REFERENCE
        and len(rows) == 4960
        and rows.keys() == cases.keys(),
        "cohort",
    )

    def one(k):
        raw, opts, *_ = cases[k]
        files = dict(
            zip(("source.yml", "reader.yml", "settings.json"), raw, strict=True)
        )
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / k
            result = build(
                b, d, files, False, ["--trace-pr-placement", "objects", *opts]
            )
            check(
                isinstance(result, dict)
                and sha((d / "pair.smv").read_bytes()) == rows[k]["model"]
                and sha((d / "pair.smv.map.json").read_bytes()) == rows[k]["map"],
                k,
            )
        return 1

    with ThreadPoolExecutor(4) as pool:
        n = sum(pool.map(one, sorted(cases)))
    print(n)
    record(
        out,
        {
            "same_model_and_map": n,
            "binary": sha(b.read_bytes()),
            "previous": summary["binary"],
            "reference": REFERENCE,
        },
    )


if __name__ == "__main__":
    test(*map(Path, sys.argv[1:]))
