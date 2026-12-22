"""Count conclusions only when model identity, proof obligations and replay agree."""

import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

from late import V, larger, plan, read, record, require

P = Path(__file__).parent


def derive(k, model, proof, late, link):
    require(not any("unknown" in x for x in [proof, late, link]), "unknown")
    require(
        model["support"]["status"] == "ok" and model["support"]["answers"] == [],
        "domain",
    )
    require(
        model["sha"] == proof["model"]
        and model["probes"]["queries"]
        == proof["queries"]
        == late["original"]
        == link["queries"],
        "identity",
    )
    require(link["valid"] == "proved", "binding")
    n = int(k.split("-")[0])
    for name in ["skip", "hit"]:
        if name not in proof:
            require(name == "hit" and name not in link, "missing path")
            continue
        require(
            link[name] == proof[name]["states"] == 3 * n + 2 + int(name == "hit")
            and proof[name]["checkpoint"] == 2 * n + 2,
            "terminal loop",
        )
        require(
            len(proof[name]["prefix"]) == 64 and proof[name]["width"] > 0, "checkpoint"
        )
    require(proof["induction"][0] == "inconclusive", "weak")
    hit = "hit" in proof
    require(
        proof["induction"][1] == ("inconclusive" if hit else "proved"),
        "induction or path",
    )
    require(proof["answers"] == [True, hit, hit, True, hit, True, hit], "seven")
    if hit:
        require(
            proof["hit"]["prefix"] == proof["skip"]["prefix"]
            and proof["hit"]["width"] == proof["skip"]["width"],
            "prefix",
        )
        require(late["induction"] == "proved", "persistence")
    else:
        require(late["induction"] == "inconclusive", "negative control")
    return proof["answers"] + [False]


def combine(src):
    ctl = read(V / "v212/rows.json") | read(V / "v213/rows.json")
    ref = plan() | larger()
    require(ctl.keys() == ref.keys(), "timing panel")
    out = {}
    for platform, q in src.items():
        proofs, late, links = q["proofs"], q["late"], q["links"]
        require(
            proofs.keys() == late.keys() == links.keys() == ref.keys(), "population"
        )
        c = Counter()
        for k, r in proofs.items():
            obs = derive(k, ctl[k], r, late[k], links[k])
            require(obs == ref[k]["expected"], "prediction")
            c["inputs"] += 1
            c["derived"] += len(obs)
            c["replayed_loops"] += 1 + int("hit" in r)
            c["restored"] += int(obs[1])
            c["blocked"] += int(not obs[1])
            c["late_proof"] += int(late[k]["induction"] == "proved")
            comparisons = 0
            for engine in ["all", "coi"]:
                result = ctl[k][engine]
                if result["status"] == "ok":
                    require(obs == result["answers"], "CTL mismatch")
                    comparisons += 1
                    c[engine + "_matched"] += 1
            c["both_timed_out"] += not comparisons
        out[platform] = c
    if set(out) == {"replayed"}:
        return out
    require(out["mac"] == out["linux"], "cross results")
    pairs = zip(
        *[src[host]["proofs"].items() for host in ("mac", "linux")], strict=True
    )
    equal = 0
    for (k, a), (other, b) in pairs:
        require(
            k == other
            and a["queries"] == b["queries"]
            and src["mac"]["late"][k]["extension"]
            == src["linux"]["late"][k]["extension"],
            "cross model",
        )
        equal += a["skip"]["prefix"] == b["skip"]["prefix"]
    out["same_prefix_cross_platform"] = equal
    return out


def negative(doc):
    tests = [
        ("proofs", "31-same", ("hit", "prefix"), "0" * 64),
        ("proofs", "31-same", ("answers",), [False] * 7),
        ("proofs", "31-different", ("induction",), ["inconclusive"] * 2),
        ("proofs", "31-same", ("induction",), ["inconclusive", "proved"]),
        ("late", "31-same", ("induction",), "inconclusive"),
        ("links", "31-same", ("valid",), "inconclusive"),
        ("links", "31-different", ("skip",), 1),
        ("links", "31-same", ("queries",), "0" * 64),
    ]
    errors = []
    for group, k, fields, fake in tests:
        alt = deepcopy(doc)
        here = alt["linux"][group][k]
        for field in fields[:-1]:
            here = here[field]
        here[fields[-1]] = fake
        try:
            combine(alt)
        except ValueError as e:
            errors.append(str(e))
            continue
        raise ValueError("accepted corruption")
    return errors


def raw(mac, aux, linux):
    return {
        "mac": {
            "tools": read(mac / "tools.json"),
            "proofs": read(mac / "results.json"),
            "links": read(aux / "loops/summary.json"),
            "late": read(aux / "grid/results.json"),
        },
        "linux": {
            "tools": read(linux / "tools.json"),
            "proofs": read(linux / "results.json"),
            "links": read(linux / "summary.json"),
            "late": read(linux / "late.json"),
        },
    }


if __name__ == "__main__":
    if sys.argv[1:2] == ["--replay"]:
        grid, late, loops = map(Path, sys.argv[2:])
        item = {
            "proofs": read(grid / "results.json"),
            "late": read(late / "results.json"),
            "links": read(loops / "summary.json"),
        }
        report = combine({"replayed": item})
        require(report["replayed"] == read(P / "results.json")["mac"], "replay")
        print(report)
        sys.exit(0)
    if len(sys.argv) > 1:
        data = raw(*map(Path, sys.argv[1:4]))
        combine(data)
        for host, val in data.items():
            record(P / (host + ".json"), val, "--record" not in sys.argv)
    docs = {host: read(P / (host + ".json")) for host in ("linux", "mac")}
    report = combine(docs)
    report["rejected"] = negative(docs)
    record(P / "results.json", report, "--record" not in sys.argv)
    print(report)
