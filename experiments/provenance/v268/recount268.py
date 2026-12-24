"""Reassemble non-overlapping answers, and keep timing inference in the retry cohort."""

from collections import Counter
from statistics import median

from extend268 import V, read, require, score, setup


def report():
    ref, controls, _ = setup()
    a, b, f, r, d = [
        read((V / f"v{i}/results.json").read_bytes()) for i in [261, 267, 263, 266, 268]
    ]
    score(d)
    pending = Counter()
    counts = Counter()
    for k, v in ref.items():
        attempts = [trial["rows"][k] for trial in [a, b, d] if k in trial["rows"]]
        answers = [x for x in attempts if "answers" in x]
        require(len(answers) == 1, k)
        alt = f["groups"]["skip"][k]
        if "unknown" in alt:
            alt = r["rows"][k]
        x = answers[0]
        require(
            len(x["answers"]) == 13
            and x["answers"] == alt["answers"] == v["expected"]
            and all(type(val) is bool for val in x["answers"].values()),
            k,
        )
        require(all(alt[t] == y[t] for t in ["probe", "model"] for y in attempts), k)
        counts["answers"] += len(x["answers"])
        counts["models"] += 1
        if k in controls:
            pending["/".join(y["unknown"] for y in attempts[:2])] += 1
    print(counts, pending)
    obs = d["rows"]
    for suffix in ("atomic", "split", ""):
        keys = [k for k in obs if k.endswith(suffix)]
        ratios = [obs[k]["ms"] / controls[k]["ms"] for k in keys]
        print(
            suffix or "total",
            len(keys),
            sum(q > 1 for q in ratios),
            round(median(ratios), 3),
        )
        for rows in [obs, controls]:
            print(
                "min med max (seconds)",
                [
                    round(calc(rows[k]["ms"] for k in keys) / 1000, 3)
                    for calc in [min, median, max]
                ],
                "max RSS (MiB)",
                round(max(rows[k]["rss"] for k in keys) / 2**20, 2),
            )


if __name__ == "__main__":
    report()
