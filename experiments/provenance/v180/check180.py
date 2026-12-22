"""Retain the first 8 disagreements and test a narrower explanation."""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v179"))
from check179 import bind as earlier
from check179 import inspect
from control import data, design, dump, need
from measure import evaluate, read
from trace165 import decode

PIN = "48625a314d88fe83afd5ce5467e1468b35cf824648b57619b796212ec037ee3f"


def bind(m, r):
    spec = earlier(m, {"params": r["params"][:-1]})
    flags = [name for name in m["variables"] if name.startswith("upload_filtered_")]
    need(len(flags) <= 1, "filter")
    bit = flags[0] if flags else "FALSE"
    spec["no_filter_explanation"] = f"({spec['without_save']} & !{bit})"
    return spec


def check(m, a, blocks):
    result = inspect(m, a, blocks)
    if a["without_save"]:
        states, actions = decode(blocks["without_save"])
        flags = [name for name in m["variables"] if name.startswith("upload_filtered_")]
        result["filtered"] = bool(flags) and states[-1][flags[0]] == "TRUE"
        result["at_upload"] = any(
            s["pc_j0"] == "s3"
            and action["actor"] == "1"
            and len(flags) == 1
            and s[flags[0]] == "TRUE"
            for s, action in zip(states[:-1], actions, strict=True)
        )
    return result


def main(src, d, b, audit):
    p = d / "plan.json"
    need(read(p.read_bytes()) == design(src / "plan.json"), "oracle")
    idx, rows = evaluate(p, d / "trials", b, audit, PIN, data, bind, check)
    report = {"pin": PIN, "unknown": {}, "different": [], "mismatch": [], "groups": {}}
    original = read((src / "trials/rows.json").read_bytes())["rows"]
    for k, r in rows.items():
        params = idx[k]["params"]
        c = report["groups"].setdefault(
            "include" if params[-1] else "default", Counter()
        )
        if "unknown" in r:
            report["unknown"][k] = r["unknown"]
            continue
        a = r["answers"]
        if not params[-1] and any(
            a[name] != value for name, value in original[k[:-2]]["answers"].items()
        ):
            report["different"].append(k)
        if any(a[name] != value for name, value in idx[k]["expected"].items()):
            report["mismatch"].append(k)
        c["n"] += 1
        for name in ("yes", "no", "without_save", "no_filter_explanation"):
            c[name] += a[name]
        c["at_upload"] += r["traces"].get("at_upload", False)
        c["conditional_both"] += params[4] and params[-2] and a["yes"] and a["no"]
    out = d / "results.json"
    if not audit:
        dump(out, report)
    need(read(out.read_bytes()) == report, "recount")
    print(report)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        Path(sys.argv[3]).resolve(),
        "--audit" in sys.argv,
    )
