"""Try to replace each branching query with two separate checkpoint visits."""

import re
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v191"), str(V / "v203")]
from compare203 import truth
from measure191 import (
    PIN,
    bind,
    dump,
    frozen,
    material,
    parse,
    plan,
    read,
    require,
    run,
    sha,
)


def formulas(m, n):
    labels, _ = bind(m, n)
    props = {}
    for i, j in combinations(range(n), 2):
        key = f"{i}_{j}"

        def symbol(label):
            prop = m["properties"][labels[label]]
            [s] = re.findall(r"^AG !(\w+)$", prop)
            return s

        at = symbol("at" + key)
        old = symbol(f"get{i}")
        new = symbol(f"get{j}")
        props["get" + str(i)] = f"AG !{old}"
        props["get" + str(j)] = f"AG !{new}"
        props["at" + key] = f"AG !{at}"
        props["left" + key] = f"AG !({at} & EF {old})"
        props["right" + key] = f"AG !({at} & EF {new})"
        props["pair" + key] = f"AG !(({at} & EF {old}) & EF {new})"
        require(
            m["properties"][labels["pair" + key]] == props["pair" + key],
            "same question",
        )
    return props


def trial(d, b, item, audit, *, generator=material, queries=formulas):
    k, r = item
    n = len(r["args"][0]) + 1
    f = generator(*r["args"])
    p = d / (k + ".zip")
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "generations",
        "--output",
        "pair.smv",
    ]
    checker = ["NuSMV", "-ctt", "-dynamic", "-df", "-dcx", "probe.smv"]

    def probe(text, m):
        core = text.partition("CTLSPEC NAME ")[0]
        return (
            core
            + "TRANS cancel_job = 0\nCTLSPEC FALSE;\n"
            + "".join("CTLSPEC " + v + ";\n" for v in queries(m, n).values())
        )

    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            for name, blob in f.items():
                (wd / name).write_bytes(blob)
            rc = {"build": run(cmd, wd, "build")}
            if rc["build"]["code"] == 0:
                text = probe(
                    (wd / "pair.smv").read_text(),
                    read((wd / "pair.smv.map.json").read_bytes()),
                )
                (wd / "probe.smv").write_text(text)
                rc["ctl"] = run(checker, wd, "ctl")
            dump(wd / "rc.json", rc)
            with zipfile.ZipFile(
                p, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for src in wd.iterdir():
                    z.write(src, src.name)
    with zipfile.ZipFile(p) as z:
        require(all(sha(z.read(name)) == r["files"][name] for name in f), "input")
        rc = read(z.read("rc.json"))
        require(rc["build"]["cmd"] == cmd, "args")
        if rc["build"]["code"] != 0:
            return {"unknown": "build"}
        require(rc["ctl"]["cmd"] == checker, "command")
        if rc["ctl"]["code"] != 0:
            return {"unknown": "ctl " + str(rc["ctl"]["code"])}
        m = read(z.read("pair.smv.map.json"))
        require(
            probe(z.read("pair.smv").decode(), m).encode() == z.read("probe.smv"),
            "probe",
        )
        a, _ = parse(z.read("ctl.log").decode(), {"properties": queries(m, n)})
        return {
            "hash": sha(p.read_bytes()),
            "model": sha(z.read("pair.smv")),
            "answers": a,
        }


def count(rows):
    t = truth()
    require(t.keys() == rows.keys(), "membership")
    controls = read((V / "v203/results.json").read_bytes())
    out = {}
    for n in (3, 4):
        c = Counter()
        flags = {}
        for k, r in rows.items():
            if k.index("-") != n - 1:
                continue
            if "unknown" in r:
                c["unknown"] += 1
                continue
            a = r["answers"]
            require(
                all(v == t[k][name] for name, v in a.items() if name in t[k]),
                "old answers",
            )
            flags[k] = {}
            c["n"] += 1
            for i, j in combinations(range(n), 2):
                key = f"{i}_{j}"
                naive = a[f"get{i}"] and a[f"get{j}"]
                either = a["left" + key] and a["right" + key]
                joint = a["pair" + key]
                require(
                    naive >= either >= joint and a["at" + key] >= either, "implication"
                )
                c["pairs"] += 1
                c["naive"] += naive
                c["checkpoint"] += either
                c["fork"] += joint
                flags[k][key] = (either, joint)
        robust = []
        for x, y in controls[str(n)]["branch_only_one_line"]:
            if x not in flags or y not in flags:
                c["unconfirmed"] += 1
                continue
            c["contrasts"] += 1
            changed = []
            same_tests = all(
                rows[x]["answers"][tag] == rows[y]["answers"][tag]
                for tag in rows[x]["answers"]
                if not tag.startswith("pair")
            )
            for key, (p, q) in flags[x].items():
                s, tgt = flags[y][key]
                if q != tgt:
                    c["changed_cells"] += 1
                    c["still_different"] += p == s
                    if p == s:
                        changed.append(key)
            if changed:
                c["some_robust"] += 1
            if same_tests:
                require(changed, "question")
                robust.append([x, y, changed])
        out[str(n)] = {"metrics": c, "unchanged_all_separate": robust}
    return out


def main(d, b, audit):
    ref = plan()
    require(sha(frozen(ref)) == PIN, "pin")
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                ref,
                pool.map(lambda item: trial(d, b, item, audit), ref.items()),
                strict=True,
            )
        )
    summary = count(rows)
    for k, v in [("results", summary), ("rows", rows)]:
        p = d / (k + ".json")
        if not audit:
            dump(p, v)
        require(read(p.read_bytes()) == v, "recount")
    for k, r in summary.items():
        print(k, r["metrics"], len(r["unchanged_all_separate"]))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
