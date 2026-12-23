"""Score one-line contrasts only after matching archived scanner input identities."""

import json
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from reference273 import V, design, frozen, inputs, require, sha

P = Path(__file__).parent
sys.path.insert(0, str(V / "v203"))
from prepare203 import series

PIN = "d3478ebda613422785b164037b0fe462778c4aa91b01ebe3ca2321228b7ed536"
SCANNED = "1f4f85cf8c5a8b0f32bc18653f978dfdd319732c063f64c8b051cc92fb95f651"


def read(path):
    def unique(kvs):
        result = dict(kvs)
        require(len(kvs) == len(result), "duplicate key")
        return result

    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def warnings(ref):
    s = read(V / "v203/signatures.json")
    index = {}
    for k, y in series():
        index[k] = {
            "hashes": {n: sha(y[n]) for n in ("source.yml", "reader.yml")},
            "scanner": sha(y["source.yml"] + b"\x00" + y["reader.yml"])[:16],
        }
    require(
        sha(frozen(index)) == s["registry"] == SCANNED
        and not s["failed"]
        and index.keys() == s["signature_by_pair"].keys(),
        "scanner inventory",
    )
    for code, signals in s["signatures"].items():
        require(
            sha(json.dumps(signals, sort_keys=True).encode())[:16] == code
            and set(signals) == {"default", "broad", "zizmor"},
            "signature",
        )
    for k, r in ref.items():
        require(
            all(r["hashes"][n] == h for n, h in index[k]["hashes"].items()), "files"
        )
    return {k: s["signatures"][s["signature_by_pair"][k]] for k in ref}


def pack(path):
    z = read(path)
    require(z["pin"] == PIN, "registry")
    lines = [json.dumps({**z["meta"], "pin": PIN, "raw": sha(path.read_bytes())})]
    for k, rows in sorted(z["rows"].items()):
        require(
            len({x["core"] for x in rows}) == 1
            and all("unknown" not in x for x in rows),
            k,
        )
        lines.append(
            json.dumps(
                [k, rows[0]["core"], *[x["observed"] for x in rows]],
                separators=(",", ":"),
            )
        )
    with (P / "answers.jsonl").open("x") as f:
        f.write("\n".join(lines) + "\n")


def observations(ref):
    header, *lines = (P / "answers.jsonl").read_text().splitlines()
    require(json.loads(header)["pin"] == PIN, "record")
    observed = {}
    for line in lines:
        k, h, *answers = json.loads(line)
        require(k not in observed and len(h) == 64, k)
        require(all(len(s) == 14 and set(s) <= {"0", "1"} for s in answers), k)
        values = [[v == "1" for v in s] for s in answers]
        require(values == ref[k]["expected"], k)
        observed[k] = values
    require(observed.keys() == ref.keys(), "keys")
    return observed


def contrasts(n, ref, obs, alert):
    keys = [k for k in ref if k.index("-") == n - 1]
    files = {}
    dims = {}
    views = {}
    stats = Counter()
    examples = []
    for k in keys:
        y = inputs(k, ref[k])
        files[k] = y["source.yml"].splitlines() + y["reader.yml"].splitlines()
        s, g, w = k.split("-")
        dims[k] = [*s, g, w]
        a = obs[k]
        any_receipt = any(v[1] for v in a)
        views[k] = {
            t: tuple(v[i] for v in a)
            for t, i in [
                ("save", 0),
                ("target", 1),
                ("write", 2),
                ("fork", 6),
                ("initial", 13),
            ]
        }
        views[k]["any"] = any_receipt
        for t, warnings in alert[k].items():
            stats[t + "_flagged"] += bool(warnings)
        stats["inputs"] += 1
        stats["any"] += any_receipt
        for v in a:
            stats["routes"] += 1
            stats["independent"] += v[4] and v[5]
            for tag, i in [
                ("saved", 0),
                ("restored", 1),
                ("write", 2),
                ("fork", 6),
                ("initial", 13),
            ]:
                stats[tag] += v[i]
            for label, guess in [("name", True), ("separate", v[0] and any_receipt)]:
                stats[label + "_fp"] += guess and not v[1]
                stats[label + "_fn"] += not guess and v[1]
    pairs = Counter()
    for i in range(n + 1):
        groups = defaultdict(list)
        for key, values in dims.items():
            groups[tuple(values[:i] + values[i + 1 :])].append(key)
        for cluster in groups.values():
            for x, y in combinations(sorted(cluster), 2):
                if sum(v != w for v, w in zip(files[x], files[y], strict=True)) != 1:
                    continue
                pairs["pairs"] += 1
                diff = {k for k in views[x] if views[x][k] != views[y][k]}
                tests = {k: k in diff for k in views[x]}
                tests["target_only_vs_any"] = "target" in diff and "any" not in diff
                tests["fork_without_receipt_change"] = (
                    "fork" in diff
                    and not diff.intersection({"target", "any", "save", "write"})
                )
                tests["fork_only"] = diff == {"fork"}
                for label, hit in tests.items():
                    if hit:
                        pairs[label] += 1
                        if alert[x] == alert[y]:
                            pairs[label + "_same_alerts"] += 1
                            if label == "fork_only":
                                examples.append([x, y])
                for scanner in alert[x]:
                    pairs[scanner + "_changed"] += (
                        alert[x][scanner] != alert[y][scanner]
                    )
    return {
        "inputs": dict(stats),
        "contrasts": dict(pairs),
        "fork_only_equal_alerts": examples,
    }


def main():
    ref = design()
    require(sha(frozen(ref)) == PIN, "design")
    if len(sys.argv) > 1:
        pack(Path(sys.argv[1]))
    obs = observations(ref)
    alert = warnings(ref)
    totals = {str(n): contrasts(n, ref, obs, alert) for n in (3, 4)}
    require(
        sum(t["contrasts"]["pairs"] for t in totals.values()) == 5868, "one-line pairs"
    )
    if len(sys.argv) > 1:
        with (P / "summary.json").open("xb") as f:
            f.write(frozen(totals))
    require(read(P / "summary.json") == totals, "totals")
    for name in ("inputs", "contrasts"):
        print(name, sum((Counter(x[name]) for x in totals.values()), Counter()))
    print([t["fork_only_equal_alerts"][:1] for t in totals.values()])


if __name__ == "__main__":
    main()
