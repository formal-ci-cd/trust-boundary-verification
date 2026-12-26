"""Report every comparison, keeping the one-property repeats separate."""

from statistics import median

from timing447 import D, check, ctl, read, require


def summary():
    pairs = {}
    for phase in ctl.LEVELS:
        doc = read((D / f"{phase}.json").read_bytes())
        check(doc, phase)
        pairs.update(doc["rows"])
    print(
        "input,questions,witnesses,trace_seconds,answer_seconds,trace_rss_mib,answer_rss_mib,ratio"
    )
    for mode in ("one", "all"):
        ratios = []
        for k, cell in sorted(pairs.items()):
            if not k.endswith("_" + mode):
                continue
            a, t = cell["answers"], cell["trace"]
            require(all(r["exit"] == 0 and not r["timeout"] for r in (a, t)), k)
            ratio = a["elapsed_ms"] / t["elapsed_ms"]
            ratios.append(ratio)
            print(
                ",".join(
                    [
                        k.split("_")[0],
                        str(len(t["answers"])),
                        str(len(t["lengths"])),
                        *[f"{r['elapsed_ms'] / 1000:.2f}" for r in (t, a)],
                        *[f"{r['rss_bytes'] / 2**20:.1f}" for r in (t, a)],
                        f"{ratio:.4f}",
                    ]
                )
            )
        require(len(ratios) == 20, mode)
        print(
            mode,
            "pairs",
            len(ratios),
            "faster",
            sum(x < 1 for x in ratios),
            "median",
            median(ratios),
        )


if __name__ == "__main__":
    summary()
