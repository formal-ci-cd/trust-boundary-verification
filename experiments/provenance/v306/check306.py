"""Compare fixed synthetic controls using actual object receipt latches and named CTL."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from controls306 import V, data, encode, registry

sys.path.insert(0, str(V / "v187"))
from evaluate import digest, dump, need, parse, read, run
from panel297 import SYMBOLS

PIN = "a72ac4f86804e59404989dc741750dfc40b26fa849f10794a6c3ab3d86694574"


def one(d, b, k, files, audit):
    work = d / k
    if not audit:
        work.mkdir()
        for n, v in files.items():
            (work / n).write_bytes(v)
    need(all((work / n).read_bytes() == v for n, v in files.items()), k)

    def call(cmd, tag):
        p = work / (tag + ".json")
        if not audit:
            dump(p, run(cmd, work, tag))
        c = read(p.read_bytes())
        need(c["cmd"] == cmd, k)
        return c["code"]

    if call(
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        "build",
    ):
        return {"unknown": "build"}
    m = read((work / "pair.smv.map.json").read_bytes())
    rows = m["object_receipts"]
    need(len(rows) == 1 and m["primary_property"] == "no_pr_artifact_boundary", k)
    [receipt] = rows
    [obj] = [x for x in m["objects"] if x["id"] == receipt["object"]]
    need(
        (obj["name"], obj["job"], obj["step"], receipt["job"], receipt["step"])
        == ("notes", 0, 1, 1, 0),
        k,
    )
    props = {t: m["properties"]["no_" + t] for t in SYMBOLS}
    props["any_origin"] = "AG !" + receipt["received"]
    model = (work / "pair.smv").read_bytes()
    core, sep, rest = model.partition(b"CTLSPEC NAME ")
    need(sep and all(s.startswith(sep) for s in (sep + rest).splitlines()), k)
    query = (
        core
        + b"CTLSPEC FALSE;\n"
        + b"".join(f"CTLSPEC {v};\n".encode() for v in props.values())
    )
    p = work / "probe.smv"
    if not audit:
        p.write_bytes(query)
    need(p.read_bytes() == query, k)
    result = {
        "diagnostics": sorted({t["code"] for t in m["ir"]["diagnostics"]}),
        "model": digest(model),
        "probe": digest(query),
    }
    if call(["NuSMV", "-ctt", "-dcx", "-dynamic", "probe.smv"], "check"):
        return {**result, "unknown": "solver"}
    raw = (work / "check.log").read_bytes()
    try:
        values, _ = parse(raw.decode(), {"properties": props})
    except (ValueError, KeyError):
        return {**result, "unknown": "answers"}
    return {**result, "log": digest(raw), "values": [values[x] for x in props]}


def counts(record, strict):
    ref = registry()
    need(
        record["pin"] == sha256(encode(ref)).hexdigest() == PIN
        and record["rows"].keys() == ref.keys(),
        "registry",
    )
    totals = Counter()
    for k, v in record["rows"].items():
        if "unknown" in v:
            totals["unknown"] += 1
            continue
        actual = v["values"]
        need(len(actual) == 6 and all(type(i) is bool for i in actual), k)
        if v["diagnostics"] != ["cache-inventory-closed"]:
            totals["conditional"] += 1
        diff = [a != e for a, e in zip(actual, ref[k]["expected"], strict=True)]
        totals["different_rows"] += any(diff)
        totals["different_answers"] += sum(diff)
        totals["different_policy"] += diff[4]
        totals["different_receipt"] += diff[5]
        for name, x in zip((*SYMBOLS, "any_origin"), actual, strict=True):
            totals[name] += x
    print(dict(totals))
    if strict:
        need(
            not any(totals[t] for t in ("unknown", "conditional", "different_rows")),
            "unexpected",
        )
    return totals


def compare(old, new, invalid):
    need(
        old["tools"] == invalid["tools"]
        and old["tools"][1] == new["tools"][1]
        and old["tools"][0] != new["tools"][0],
        "comparison",
    )
    need(
        invalid["pin"]
        == "b48ba31182b7d11100b2d93f3ef8f2b43e4b27832bec54f3be2a9acdf0ddce2e"
        and invalid["rows"].keys() == old["rows"].keys(),
        "first attempt",
    )
    before = counts(old, False)
    counts(new, True)
    need(
        [
            before[x]
            for x in (
                "unknown",
                "conditional",
                "different_rows",
                "different_answers",
                "different_policy",
                "different_receipt",
            )
        ]
        == [0, 48, 20, 52, 8, 20],
        "prior observations",
    )
    for k, row in old["rows"].items():
        need(
            invalid["rows"][k]
            == ({"unknown": "build"} if k.endswith("-negated") else row),
            k,
        )
        control = k.split("-")[-1] in ("base", "moved", "stopped")
        later = new["rows"][k]
        need(
            row["diagnostics"]
            == ["cache-inventory-closed"] + ([] if control else ["expression"]),
            k,
        )
        need((row["model"] == later["model"]) == control, k)
        need(
            all(
                x or not y for x, y in zip(row["values"], later["values"], strict=True)
            ),
            k,
        )


def main(d, b, audit):
    need(sha256(encode(registry())).hexdigest() == PIN, "pin")
    if not audit:
        d.mkdir()
    tools = [b, Path(shutil.which("NuSMV"))]
    stamp = [digest(t.read_bytes()) for t in tools]
    with ThreadPoolExecutor(6) as pool:
        results = {k: pool.submit(one, d, b, k, y, audit) for k, y, _ in data()}
        rows = {k: v.result() for k, v in results.items()}
    need(stamp == [digest(t.read_bytes()) for t in tools], "versions")
    obj = {"pin": PIN, "tools": stamp, "rows": rows}
    p = d / "results.json"
    if not audit:
        dump(p, obj)
    need(read(p.read_bytes()) == obj, "replay")
    counts(obj, False)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        old, new, invalid = [
            read(Path(__file__).with_name(n + ".json").read_bytes())
            for n in ("before", "after", "invalid")
        ]
        compare(old, new, invalid)
    else:
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
