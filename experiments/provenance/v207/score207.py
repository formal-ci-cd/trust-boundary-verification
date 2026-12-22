"""Keep measured model answers separate from the expected table and alerts."""

import json
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from expand import dump, prepare
from test207 import PIN, V, check, expand, frozen, plan, read, require, sha

sys.path.insert(0, str(V / "v203"))
import compare203

P = Path(__file__).parent
REG = "ff0adaea05eef9edf7929ab888c7b191e1568599a87271afc9299655136707f2"


def encode(ref, rows):
    require(rows.keys() == ref.keys(), "population")
    return "".join(
        k + "\t" + "".join("1" if a[n] else "0" for n in sorted(a)) + "\n"
        for k, r in sorted(rows.items())
        for a in [r["answers"]]
    )


def decode(ref, text):
    rows = {}
    for line in text.splitlines():
        k, bits = line.split("\t")
        require(
            k in ref and k not in rows and not set(bits) - set("01"),
            "answer key or bit",
        )
        rows[k] = {
            "answers": dict(
                zip(sorted(ref[k]["expected"]), [x == "1" for x in bits], strict=True)
            )
        }
    require(encode(ref, rows) == text, "order")
    return rows


def measured(d, reg, z):
    prior = read((V / "v203/signatures.json").read_bytes())
    require(
        z["binary"] == prior["zizmor"]
        and z["runs"].keys() == {r["scanner"] for r in reg.values()},
        "zizmor",
    )
    names = {}
    ids = {}
    failed = {}
    for k, r in sorted(reg.items()):
        try:
            obs = compare203.alert(d, k, r, z)
        except (ValueError, OSError, IndexError, KeyError) as e:
            failed[k] = type(e).__name__
            continue
        h = sha(json.dumps(obs, sort_keys=True).encode())[:16]
        require(names.setdefault(h, obs) == obs, "signature collision")
        ids[k] = h
    return {
        "signatures": names,
        "signature_by_pair": ids,
        "failed": failed,
        "registry": REG,
        "zizmor": z["binary"],
    }


def merge(extra, files):
    old = read((V / "v203/signatures.json").read_bytes())
    require(extra["registry"] == REG and old["zizmor"] == extra["zizmor"], "registry")
    names = old["signatures"].copy()
    for h, r in extra["signatures"].items():
        require(
            h == sha(json.dumps(r, sort_keys=True).encode())[:16]
            and names.setdefault(h, r) == r,
            "signature",
        )
    ids = extra["signature_by_pair"].copy()
    failed = extra["failed"].copy()
    added = {k for k in files if set(k[:2]) & set("FDL")}
    require(
        len(added) == 270
        and set(ids) | set(failed) == added
        and not set(ids) & set(failed),
        "extra trials",
    )
    prior = 0
    for k, f in compare203.series():
        if k not in files:
            continue
        require(k not in added and f == files[k], "baseline inputs")
        if k in old["failed"]:
            failed[k] = old["failed"][k]
        else:
            ids[k] = old["signature_by_pair"][k]
        prior += 1
    require(
        prior == 216 and set(ids) | set(failed) == files.keys(), "baseline coverage"
    )
    return {k: names[v] for k, v in ids.items()}, failed


def symmetric(key):
    # Remove receiver permission and exchange the two values of the PR predicate.
    stem = key.rsplit("-", 1)[0]
    return stem, stem[:2].translate(str.maketrans("FDTL", "DFLT")) + stem[2:]


def canonical(x, y):
    return min(tuple(sorted(p)) for p in zip(symmetric(x), symmetric(y), strict=True))


def compare(ref, rows, extra):
    summary = check(ref, rows)
    require(not summary["unknown"], "unanswered model")
    data = {k[:-5]: r["answers"] for k, r in rows.items() if k.endswith("-free")}
    files = {k: expand(*ref[k + "-free"]["args"]) for k in data}
    raw = {
        k: f["source.yml"].splitlines() + f["reader.yml"].splitlines()
        for k, f in files.items()
    }
    dims = {k: (*k[:2], *k.split("-")[1:]) for k in data}
    old = {k for k in data if not set("FDL") & set(k[:2])}
    alerts, failed = (
        merge(extra, files)
        if extra is not None
        else ({}, dict.fromkeys(data, "pending"))
    )
    total = defaultdict(Counter)
    examples = []
    model_only = []
    for x, y in combinations(sorted(data), 2):
        if sum(a != b for a, b in zip(dims[x], dims[y], strict=True)) != 1:
            continue
        c = total[["new-new", "old-new", "old-old"][int(x in old) + int(y in old)]]
        c["all"] += 1
        lines = sum(a != b for a, b in zip(raw[x], raw[y], strict=True))
        require(lines >= 1, "duplicate")
        if lines != 1:
            continue
        c["one_line"] += 1
        a, b = data[x], data[y]
        diff = [n[4:] for n in a if n.startswith("pair") and a[n] != b[n]]
        strict = bool(diff) and all(a[n] == b[n] for n in a if not n.startswith("pair"))
        if strict:
            require(all(a["at" + t] and b["at" + t] for t in diff), "checkpoint")
            model_only.append([x, y, sorted(diff)])
        c["branch_only"] += strict
        if x in failed or y in failed:
            c["unscored"] += 1
            continue
        c["scored"] += 1
        same = alerts[x] == alerts[y]
        c["same_alerts"] += same
        c["branch_only_same_alerts"] += strict and same
        if strict and same:
            examples.append([x, y, sorted(diff)])
    require(sum(c["all"] for c in total.values()) == 4617, "one coordinate")
    stats = Counter()
    for k, obs in alerts.items():
        if k in old:
            continue
        for tool, signals in obs.items():
            stats[tool + "_alerts"] += len(signals)
            stats[tool + "_flagged_inputs"] += bool(signals)
    return {
        "summary": summary,
        "input_alerts_extra": stats,
        "metrics": dict(total),
        "failed": failed,
        "branch_only": model_only,
        "same_alerts": examples,
        "without_permission": len({(x[:-2], y[:-2]) for x, y, _ in examples}),
        "without_permission_and_mirror": sorted(
            [list(t) for t in {canonical(x, y) for x, y, _ in examples}]
        ),
    }


def main():
    ref = plan()
    require(sha(frozen(ref)) == PIN, "expectation")
    tsv = P / "answers.tsv"
    if len(sys.argv) > 1:
        d = Path(sys.argv[1])
        raw = read((d / "rows.json").read_bytes())
        text = encode(ref, raw)
        out = compare(ref, raw, None)
        require(out["summary"] == read((d / "summary.json").read_bytes()), "raw")
        if "--record-model" in sys.argv:
            with tsv.open("x") as f:
                f.write(text)
        require(text == tsv.read_text(), "archive")
        if "--only-model" in sys.argv:
            print(out["metrics"], len(out["branch_only"]), out["branch_only"][:5])
            return
        scan = Path(sys.argv[2])
        reg = prepare(scan, True)
        require(sha((scan / "registry.json").read_bytes()) == REG, "registry")
        doc = measured(scan, reg, read((scan / "zizmor.json").read_bytes()))
        if "--record" in sys.argv:
            dump(P / "signatures.json", doc)
        require(doc == read((P / "signatures.json").read_bytes()), "scanner archive")
    answers = decode(ref, tsv.read_text())
    extra = read((P / "signatures.json").read_bytes())
    out = compare(ref, answers, extra)
    if "--record" in sys.argv:
        dump(P / "results.json", out)
    require(out == read((P / "results.json").read_bytes()), "recount")
    print(out["metrics"], out["input_alerts_extra"])
    print(
        len(out["same_alerts"]),
        out["without_permission"],
        out["without_permission_and_mirror"],
    )


if __name__ == "__main__":
    main()
