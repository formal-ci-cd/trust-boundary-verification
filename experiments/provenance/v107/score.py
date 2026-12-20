"""Check membership and terminal markers against the stored command streams."""

from pathlib import Path
from collections import Counter
import sys
from phases import read, emit, digest, require


def main(d):
    both = {k: read(d / k / "rows.json") for k in ("full", "skip")}
    require(
        len(both["full"]) == 12 and both["full"].keys() == both["skip"].keys(), "sample"
    )
    paired = Counter()
    for name in both["full"]:
        a, b = [both[l][name] for l in ("full", "skip")]
        paths = [d / l / name for l in ("full", "skip")]
        records = [read(f / "raw.json") for f in paths]
        require(
            records[0]["model"] == records[1]["model"]
            and records[0]["args"] == records[1]["args"],
            "pair",
        )
        commands = [(f / "probe.cmd").read_text() for f in paths]
        require(
            commands[0].replace(
                "echo BEGIN107_totality\ncheck_fsm\necho END107_totality\n", ""
            )
            == commands[1],
            "setup",
        )
        for f, raw, row in zip(paths, records, [a, b], strict=True):
            require(
                raw["log"] == row["log"] == digest(f / "probe.log")
                and raw["command"] == digest(f / "probe.cmd"),
                "digests",
            )
        paired[a["stage"] + "/" + b["stage"]] += 1
    emit(
        d / "summary.json",
        dict(paired=paired, records={l: digest(d / l / "rows.json") for l in both}),
    )
    print(paired)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
