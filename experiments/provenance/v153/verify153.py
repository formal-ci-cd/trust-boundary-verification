import json

from controls import Path, design, digest, guards, manifest, require, sys
from demo import build, extract, one, read, verify


def check(b, d, audit, series):
    freeze = d / "design.json"
    pin = (
        "8d34380f9e24c3d75844f792a6add471a6f325f7295ca00b553f644b8627f5f4"
        if series is design
        else "6975bcde43e2091925af04c8cf87c1af093666565e24159ac35788f9cf02a7ae"
    )
    require(digest(freeze) == pin and read(freeze) == manifest(series), "design")
    rows = {}
    for name, files, opts, expected in series():
        dest = d / "models" / name
        meta = build(b, dest, files, audit, opts)
        require(isinstance(meta, dict), name + " model")
        m = dest / "pair.smv"
        record = {"model": digest(m), "mapping": digest(dest / "pair.smv.map.json")}
        fast = one(b, dest, dest / "staged", record, 60, audit)
        verify(b, m, dest / "ctl", "ctl", 60, audit)
        full = extract(read(dest / "ctl/answer.json"))
        bits = lambda xs: "".join(
            {"reach": "1", "unreachable": "0", "unknown": "?"}[x] for x in xs
        )
        [receipt] = [
            p["receipt"]
            for p in meta["run_pair"]["placements"]
            if p["receipt"]["relative_path"] == "sample.txt"
        ]
        rows[name] = {
            "ctl": bits(full),
            "staged": bits(fast["answer"]),
            "expected": expected,
            "destination": receipt["destination"],
            "model": record["model"],
        }
        print(
            name,
            rows[name]["ctl"],
            rows[name]["staged"],
            expected,
            receipt["destination"],
        )
    p = d / "answers.json"
    if not audit:
        p.write_text(json.dumps(rows, sort_keys=True, indent=2) + "\n")
    require(read(p) == rows, "answers")


if __name__ == "__main__":
    check(
        Path(sys.argv[1]).resolve(),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        guards if "--guards" in sys.argv else design,
    )
