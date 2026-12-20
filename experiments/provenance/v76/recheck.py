"""Run the same expectation tables and queries. Validate both layers of CLI arguments."""

from pathlib import Path
import os, sys, argparse

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v75"))
import check, disjoint
from check import sha, store, read, require


def run(a):
    real = a.binary.resolve()
    os.environ["TBV_BINARY"] = str(real)
    os.environ["TBV_MODE"] = a.mode
    a.binary = Path(__file__).resolve().with_name("compile.py")
    a.pilot = a.kind == "pilot"
    a.follow = a.kind == "extended"
    root = a.source / (
        "follow" if a.follow else "negative" if a.kind == "disjoint" else "input75"
    )
    a.src = root
    a.out = a.destination / a.mode / a.kind
    a.out.parent.mkdir(exist_ok=True, parents=True)
    (disjoint.execute if a.kind == "disjoint" else check.main)(a)
    r = read(a.out / "results.json")
    require(r["binary"] == sha(a.binary), "adapter hash")
    for key, row in r["rows"].items():
        d = a.out / key
        require(
            row["status"] in ("target", "coverage", "unknown"),
            key + " " + row["status"],
        )
        for label in ["coverage", "target"]:
            if not (d / (label + ".json")).exists():
                continue
            base = read(d / (label + ".json"))["args"]
            extra = (
                ["--observe-member", "object_0:item.txt"] if label == "coverage" else []
            )
            if a.mode == "finite" and "--path-model" in base:
                extra += ["--path-value", "blue", "--path-value", "red"]
            require(read(d / (label + ".smv.args.json")) == base + extra, "CLI " + key)
    evidence = dict(
        adapter=sha(a.binary),
        compiler=sha(real),
        mode=a.mode,
        results=sha(a.out / "results.json"),
    )
    p = a.out / "compiler.json"
    if not a.audit:
        store(p, evidence)
    require(read(p) == evidence, "compiler mismatch")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ["binary", "source", "destination"]:
        p.add_argument(k, type=Path)
    p.add_argument("mode", choices=["open", "finite"])
    p.add_argument("kind", choices=["pilot", "grid75", "extended", "disjoint"])
    p.add_argument("--workers", type=int, default=10)
    p.add_argument("--audit", action="store_true")
    run(p.parse_args())
