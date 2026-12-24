"""Match fixed model outcomes to paired alert signatures. Fail closed on missing records."""

import sys
from collections import Counter
from pathlib import Path

from panel311 import P, V, digest, encode, need, panel, prepare

sys.path.insert(0, str(V / "v203"))
from compare203 import alert, dump, read, signature

PIN = "29b9b53bbeb287f0090473499776821f8e33d444be963e0ba7665b0f021b9b53"
METHODS = ("default", "broad", "zizmor")


def measured(d):
    cases = prepare(d, True)
    z = read((d / "zizmor.json").read_bytes())
    need(z["runs"].keys() == {c["scanner"] for c in cases.values()}, "zizmor coverage")
    rows = {}
    for k, r in cases.items():
        if k[0] == "0":
            continue
        code = r["scanner"]
        rows[code] = alert(d, k, r, z)
    return {"registry": PIN, "zizmor": z["binary"], "alerts": rows}


def contrasts():
    for suffix in [
        "11-job-identity",
        "11-step-identity",
        "11-job-stopped",
        "10-job-base",
        "11-job-moved",
    ]:
        yield "11-job-base", suffix
    for c in ("base", "identity", "different"):
        a = "11-job-" + c
        yield a + "-read", a + "-constant"


def summarize(scanners, model):
    design = panel()
    need(
        encode(design) == (P / "registry.json").read_bytes()
        and digest(encode(design)) == PIN == model["registry"] == scanners["registry"],
        "design",
    )
    prev = read((V / "v306/after.json").read_bytes())
    answers = model["rows"]
    need(
        model["tools"] == prev["tools"]
        and answers.keys() == design.keys()
        and all(answers[k] == x for k, x in prev["rows"].items()),
        "replay",
    )
    for k, r in answers.items():
        need(
            r.get("diagnostics") == ["cache-inventory-closed"]
            and len(r.get("values", [])) == 6
            and all(type(x) is bool for x in r["values"]),
            k,
        )
    hits = scanners["alerts"]
    need(
        scanners["zizmor"] == read((V / "v185/results.json").read_bytes())["zizmor"],
        "zizmor",
    )
    need(hits.keys() == {r["scanner"] for r in design.values()}, "scan coverage")
    for code, row in hits.items():
        need(
            set(row) == set(METHODS) and all(isinstance(x, list) for x in row.values()),
            code,
        )
    pairs = []
    for a, b in contrasts():
        x, y = [hits[design[k]["scanner"]] for k in (a, b)]
        pairs.append(
            {
                "pair": [a, b],
                "from": answers[a]["values"],
                "to": answers[b]["values"],
                "signature_changed": [
                    m for m in METHODS if signature(x[m]) != signature(y[m])
                ],
                "positions_changed": [m for m in METHODS if x[m] != y[m]],
            }
        )
    return {
        "unmatched": [
            k for k, r in answers.items() if r["values"] != design[k]["expected"]
        ],
        "counts": [
            sum(col)
            for col in zip(*(r["values"] for r in answers.values()), strict=True)
        ],
        "models": len(answers),
        "pairs": len(hits),
        "warning_pairs": {m: sum(bool(v[m]) for v in hits.values()) for m in METHODS},
        "warnings": {
            m: dict(Counter(rule for v in hits.values() for rule, _ in v[m]))
            for m in METHODS
        },
        "contrasts": pairs,
    }


if __name__ == "__main__":
    publish = "--publish" in sys.argv
    if len(sys.argv) > 1:
        data = measured(Path(sys.argv[1]))
        if publish:
            dump(P / "scanners.json", data)
        need(read((P / "scanners.json").read_bytes()) == data, "scanners")
    else:
        data = read((P / "scanners.json").read_bytes())
    result = summarize(data, read((P / "observed.json").read_bytes()))
    if publish:
        dump(P / "summary.json", result)
    need(read((P / "summary.json").read_bytes()) == result, "summary")
    print({k: v for k, v in result.items() if k != "contrasts"})
    for row in result["contrasts"]:
        print(
            *row["pair"],
            [int(i) for i in row["from"]],
            [int(i) for i in row["to"]],
            row["signature_changed"],
            row["positions_changed"],
        )
