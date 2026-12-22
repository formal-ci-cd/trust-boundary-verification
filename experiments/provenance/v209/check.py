"""Confirm denominators and measured answers in an isolated, rebuilt checkout."""

import json
import sys
from datetime import datetime
from hashlib import sha256
from pathlib import Path

REV = "7d47a2dbf7ba6f763d78ff534363fdca3417ace5"


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(p):
    def unique(rows):
        d = dict(rows)
        need(len(d) == len(rows), "duplicate key")
        return d

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def verify(root):
    d = root / "outputs"
    v = root / "experiments/provenance"
    need((d / "source").read_text().strip() == REV, "revision")
    raw = [r.split() for r in (d / "steps.log").read_text().splitlines()]
    names = [
        "build",
        "demo",
        "baseline",
        "cli",
        "serial",
        "separate",
        "conditional",
        "parallel",
        "scanners",
        "done",
    ]
    need([r[1] for r in raw] == names, "incomplete pipeline")
    clocks = [datetime.fromisoformat(r[0]) for r in raw]
    need(clocks == sorted(clocks), "non-monotone timestamps")
    checks = {}
    binary = digest(root / "target/release/workflow-smv")
    solver = read(d / "panel/meta.json")["solver"]
    for name, location, old in [
        ("dataset", "sample/summary.json", "v163/summary.json"),
        ("panel", "panel/summary.json", "v165/summary.json"),
        ("stages", "panel/stages.json", "v165/stages.json"),
        ("cli", "cli/summary.json", "v202/grid.json"),
        ("serial", "serial/results.json", "v191/results.json"),
        ("separate", "separate/results.json", "v206/results.json"),
        ("parallel", "parallel/results.json", "v193/local.json"),
    ]:
        obs = read(d / location)
        ref = read(v / old)
        if name in ("panel", "cli", "serial"):
            a, b = (obs["meta"], ref["meta"]) if name == "panel" else (obs, ref)
            need(a.pop("binary") == binary and b.pop("binary"), "binary")
            if name != "cli":
                need(a.pop("solver") == solver and b.pop("solver"), "solver")
        need(obs == ref, name)
        checks[name] = digest(v / old)
    [demo] = d.glob("generation-lab-*/report.md")
    need(
        demo.read_bytes()
        == (root / "examples/generation-lab/expected.md").read_bytes(),
        "demo",
    )
    checks["demo"] = digest(demo)
    cli = read(d / "cli/rows.json")
    exceptions = {k: r["unknown"] for k, r in cli.items() if "unknown" in r}
    need(len(cli) == 128 and exceptions == {"v186-04": "unlinked"}, "coverage")
    for unit, version, count in [
        ("serial", "v191", 1512),
        ("conditional", "v207", 1458),
    ]:
        rows = read(d / unit / "rows.json")
        need(len(rows) == count, "answers")

        def bits(k, rows=rows):
            a = rows[k]["answers"]
            need(a and all(type(x) is bool for x in a.values()), "truth value")
            return "".join("1" if a[name] else "0" for name in sorted(a))

        obs = "".join(k + "\t" + bits(k) + "\n" for k in sorted(rows))
        f = v / version / "answers.tsv"
        need(obs == f.read_text(), "per-answer comparison " + unit)
        checks[unit + "_answers"] = digest(f)
    rp = read(d / "parallel/run.json")
    need(rp["binary"] == binary and rp["solver"] == solver, "parallel provenance")
    return {
        "revision": REV,
        "binary": binary,
        "solver": solver,
        "compared": checks,
        "cli_exceptions": exceptions,
        "step_seconds": {
            name: int((clocks[i + 1] - clocks[i]).total_seconds())
            for i, name in enumerate(names[:-1])
        },
        "elapsed_seconds": int((clocks[-1] - clocks[0]).total_seconds()),
    }


if __name__ == "__main__":
    result = verify(Path(sys.argv[1]))
    record = Path(__file__).with_name("results.json")
    if "--record" in sys.argv:
        with record.open("x") as f:
            json.dump(result, f, sort_keys=True, indent=2)
            f.write("\n")
    saved = read(record)
    for k in ("revision", "compared", "cli_exceptions"):
        need(result[k] == saved[k], k)
    print(
        result["revision"],
        len(result["compared"]),
        result["elapsed_seconds"],
        result["cli_exceptions"],
    )
