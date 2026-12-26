"""Keep each lifted state and input, without repeated copies of unchanged state fields."""

import gzip
import re
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v489"))
from lift489 import (
    check,
    compact,
    encode,
    frames,
    inventory,
    normalize,
    read,
    require,
    schedule,
    sha,
    xml,
)


def delta(steps):
    prev = {}
    updates = []
    for s in steps:
        require(s and prev.keys() <= s.keys(), "fields")
        updates.append({n: v for n, v in s.items() if prev.get(n) != v})
        prev = s
    return updates


def expand(updates):
    x = {}
    steps = []
    for diff in updates:
        x = {**x, **diff}
        steps.append(x)
    require(
        steps and delta(steps) == updates and all(s.keys() == x.keys() for s in steps),
        "delta",
    )
    return steps


def pack(work):
    out = {}
    for group in ("pilot", "rest"):
        report = read((work / group / "results.json").read_bytes())
        check(group, report)
        for tag in report["compact"]:
            if tag in out:
                continue
            m = read((work / tag / "pair.smv.map.json").read_bytes())
            w = read((work / tag / "route.log").read_bytes())["witnesses"][0]
            xs, us, _ = normalize(w["states"], m)
            out[tag] = [delta(xs), delta(us)]
        for k, r in report["full"].items():
            d = work / group / k
            for name, field in [
                ("pair.smv", "model"),
                ("pair.smv.map.json", "mapping"),
                ("expand.xml", "xml"),
                ("expand-full.xml", "expanded"),
                ("values.xml", "observation"),
            ]:
                require(sha((d / name).read_bytes()) == r[field], k)
            require(sha((d / "extend.log").read_bytes()) == r["execution"]["log"], k)
            m = read((d / "pair.smv.map.json").read_bytes())
            require(schedule(m["ir"]["jobs"], int(k.split("-")[0])) == r["schedule"], k)
            ys, vs = frames((d / "expand-full.xml").read_bytes(), m, True)
            out[k] = [delta(ys), delta(vs)]
    return out


def fingerprint(xs, us):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "fixed.xml"
        xml(path, xs, us)
        return sha(path.read_bytes())


def validate(tag, k, r, small, big):
    xs, us = small
    ys, vs = big
    n = int(k.split("-")[0])
    t = r["pos"]
    offset = (n - 2) * 3
    require(
        len(xs) == len(us) + 1
        and len(ys) == len(vs) + 1 == len(xs) + offset == r["steps"] + 1,
        k,
    )
    require(
        xs[t]["pc_j1"] == "done"
        and xs[t - 1]["pc_j1"] != "done"
        and xs[t]["pc_j2"] == "waiting",
        k,
    )
    require(
        len(xs[0]) == 122
        and len(ys[0]) == 122 + 17 * (n - 2)
        and len(us[0]) == len(vs[0]) == 7,
        k,
    )
    names = {
        v: re.sub(r"(?<=_j)2(?=_|$)", str(n), v) for v in xs[0].keys() | us[0].keys()
    }

    def project(x):
        return {
            names[v]: (str(n + 1) if v == "actor" and z == "3" else z)
            for v, z in x.items()
        }

    expanded = [project(x) for x in xs]
    expanded[t + 1 : t + 1] = [expanded[t]] * offset
    actions = [project(u) for u in us]
    actions[t:t] = [{"actor": str(j + 1)} for j in r["schedule"] for _ in range(3)]
    for little, larger in ((expanded, ys), (actions, vs)):
        require(
            all(a.items() <= b.items() for a, b in zip(little, larger, strict=True)),
            (k, "preserved"),
        )
    require(fingerprint(expanded, actions) == r["xml"], k)
    labels = ["build", *sorted(f"report{i}" for i in range(1, n)), "inspect"]
    for i, j in enumerate(r["schedule"]):
        idx = t + 3 * i
        require(
            [y[f"pc_j{j}"] for y in ys[idx : idx + 4]]
            == ["waiting", "s0", "s1", "done"]
            and ys[idx + 3][f"object_{j + 3}"] == "TRUE",
            (k, j),
        )
        if k.split("-")[1] == "chain":
            require(labels[j] == f"report{i + 2}", k)
    o, j, step, to, rights, save, take = r["route"]
    require(
        int(o.split("_")[1]) == step - 4
        and j == 0
        and to == n
        and tag.endswith(rights)
        and 0 < save < take == len(vs),
        k,
    )
    require(
        vs[save - 1]["actor"] == "1"
        and vs[-1]["actor"] == str(n + 1)
        and vs[-1][f"choice_j{n}_s0"] == str(step - 3),
        k,
    )
    require(
        all(y[o] == "FALSE" for y in ys[:save])
        and all(y[o] == y[o + "_untrusted"] == "TRUE" for y in ys[save:]),
        k,
    )
    for i in range(4):
        prop = f"object_receipt_{i}_pr_restored"
        require(
            all(x[prop] == "FALSE" for x in ys[:-1])
            and ys[-1][prop] == str(i == step - 4).upper(),
            (k, prop),
        )
    require(
        ys[-1][f"pc_j{n}"] == "done"
        and ys[-1]["fork_r0"] == "TRUE"
        and ys[-1]["send_write_tokens"] == "FALSE",
        k,
    )


def check_archive(data, root):
    tally = Counter()
    inputs = inventory()
    for g in ("pilot", "rest"):
        path = (root / g / "results.json") if root else D.parent / "v489" / f"{g}.json"
        doc = read(path.read_bytes())
        check(g, doc)
        compact_paths = {}
        for tag, ref in doc["compact"].items():
            pair = tuple(map(expand, data[tag]))
            require(fingerprint(*pair) == ref["fixed"][0], tag)
            compact_paths[tag] = pair
        for k, r in doc["full"].items():
            tag = compact(k, inputs[k])[0]
            validate(tag, k, r, compact_paths[tag], tuple(map(expand, data[k])))
            tally.update(
                paths=1,
                steps=r["steps"],
                inserted=3 * len(r["schedule"]),
                controls=r["negative"] is not None,
            )
    require(data.keys() == inputs.keys() | compact_paths.keys(), "all")
    print(tally, flush=True)


if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    path = D / "paths.json.gz"
    if root:
        data = pack(root)
        check_archive(data, root)
        with path.open("xb") as f:
            f.write(gzip.compress(encode(data), mtime=0))
    else:
        check_archive(read(gzip.decompress(path.read_bytes())), root)
