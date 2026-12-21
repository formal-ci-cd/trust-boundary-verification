"""Audit single EF tests from the fixed Rust test capture, with separate CTL probes."""

import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v165"))
from panel import dump, need, read, run, sha

PIN = "8428bf7d1147d3899e8a1ce4786c66fa2e34163cdf74fd529deb0ca95732c5e8"


def verdict(log, formula):
    need(
        "No deadlock state exists" in log
        and re.search(r"(?m)^-- specification FALSE\s+is false\s*$", log),
        "domain",
    )
    need(
        not re.search(r"\b(error|aborting|undefined|fatal)\b", log, re.IGNORECASE),
        "diagnosis",
    )
    [value] = re.findall(
        r"(?m)^-- specification " + formula + r"\s+is (true|false)\s*$", log
    )
    return value == "true"


def audit_file(root, path, expected_hash, audit):
    original = path.read_bytes()
    need(sha(original) == expected_hash, "original")
    prefix, sep, end = original.decode().partition("CTLSPEC NAME additional := EF ")
    if not sep:
        return None
    need("CTLSPEC" not in prefix and end.strip().endswith(";"), "unexpected spec")
    phi = end.strip()[:-1]
    need(
        not re.search(r"\b(?:A[GFX]|E[GFX]|INIT|TRANS|CTLSPEC)\b|[;\n]", phi),
        "nested CTL",
    )
    old = verdict(path.with_suffix(".log").read_text(), r"EF [^\n]+?")
    probe = (
        prefix
        + "\nDEFINE\n  event175 := ("
        + phi
        + ");\nCTLSPEC FALSE;\nCTLSPEC EF event175;\nCTLSPEC AG !event175;\n"
    )
    if not audit:
        root.mkdir()
        (root / "probe.smv").write_text(probe)
        dump(
            root / "rc.json",
            run(["NuSMV", "-dynamic", "-ctt", "probe.smv"], root, "raw"),
        )
    need(
        probe == (root / "probe.smv").read_text()
        and read((root / "rc.json").read_bytes())["code"] == 0,
        "execution",
    )
    log = (root / "raw.log").read_text()
    every = verdict(log, "EF event175")
    some = not verdict(log, "AG !event175")
    need(every == old and (not every or some), "replay")
    return {
        "key": expected_hash,
        "expression": phi,
        "every": every,
        "some": some,
        "log": sha(log.encode()),
    }


def main(src, d, audit):
    rows = sorted([(sha(p.read_bytes()), p) for p in src.glob("*/additional-*.smv")])
    need(sha(("\n".join(k for k, _ in rows) + "\n").encode()) == PIN, "capture")
    if not audit:
        d.mkdir()

    def one(pair):
        i, (k, p) = pair
        return audit_file(d / str(i), p, k, audit)

    with ThreadPoolExecutor(4) as pool:
        items = [r for r in pool.map(one, enumerate(rows)) if r]
    values = Counter(
        "every" if r["every"] else "some_only" if r["some"] else "none" for r in items
    )
    mixed = [r for r in items if r["some"] != r["every"]]
    out = {
        "pin": PIN,
        "captured": len(rows),
        "excluded": len(rows) - len(items),
        "ef": len(items),
        "classes": values,
        "mixed": [r["expression"] for r in mixed],
    }
    print(out)
    for name, data in [("rows", items), ("results", out)]:
        p = d / (name + ".json")
        if not audit:
            dump(p, data)
        need(read(p.read_bytes()) == data, name)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
