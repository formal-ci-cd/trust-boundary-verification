"""Assess unlinked input and synthetic completions separately."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v187"))
from evaluate import digest, dump, need, panel, parse, read, run
from trace165 import decode, step


def fixtures():
    [(_, src, _, _, _)] = [x for x in panel() if x[0] == "v186-04"]
    yield "original", src, {"Prepare": True}, "Another"
    for selected, p, a, reverse in product(
        ("Prepare", "Another"), (True, False), (True, False), (True, False)
    ):
        flags = {"Prepare": p, "Another": a}
        if reverse:
            flags = dict(reversed(flags.items()))
        cfg = read(src["settings.json"])
        pr, consumer = cfg["runs"]
        cfg["runs"] = [pr, {**pr, "run": "run1"}, {**consumer, "run": "run2"}]
        files = {}
        for i, (name, ok) in enumerate(flags.items()):
            raw = src["source.yml"].decode().replace("name: Prepare", "name: " + name)
            if not ok:
                raw = raw.replace("      - uses:", "      - if: false\n        uses:")
            files[["source.yml", "extra.yml"][i]] = raw.encode()
        files["reader.yml"] = src["reader.yml"].replace(
            b"[Another]", ("[" + selected + "]").encode()
        )
        files["settings.json"] = json.dumps(cfg, sort_keys=True).encode()
        yield f"{selected}-{int(p)}{int(a)}-{int(reverse)}", files, flags, selected


def task(d, b, row, audit):
    k, files, flags, selected = row
    w = d / k
    if not audit:
        w.mkdir()
        for n, blob in files.items():
            (w / n).write_bytes(blob)
    need(all((w / n).read_bytes() == v for n, v in files.items()), k)
    cmd = [
        b,
        "compile",
        *[n for n in files if n.endswith(".yml")],
        "--scenario",
        "settings.json",
        "--trace-object-receipts",
        "--trace-artifact-origins",
        "--output",
        "pair.smv",
    ]

    def invoke(stem, argv):
        p = w / (stem + ".json")
        if not audit:
            dump(p, run(argv, w, stem))
        rec = read(p.read_bytes())
        need(rec["code"] == 0 and rec["cmd"] == list(map(str, argv)), stem)

    invoke("compile", cmd)
    m = read((w / "pair.smv.map.json").read_bytes())
    names = [x["name"] for x in m["ir"]["workflows"]]
    need(names == [*flags, "Receive"], "runs")
    jobs = m["ir"]["jobs"]
    [reader] = [
        j for j, v in enumerate(jobs) if v["run"] == len(flags) and v["id"] == "receive"
    ]
    [lookup] = m["upstream_downloads"]
    need(
        lookup["job"] == reader
        and lookup["step"] == 0
        and lookup["name"] == "note"
        and lookup["authenticated"],
        "site",
    )
    ids = {names[jobs[o["job"]]["run"]]: o["id"] for o in m["objects"]}
    need(ids.keys() == flags.keys() and len(m["objects"]) == len(ids), "producers")
    expected = [ids[selected]] if selected in flags else []
    need(list(lookup["candidates"]) == expected, "upstream selection")
    specs = {
        "at": f"(pc_j{reader} = s0)",
        "success": f"(outcome_j{reader}_s0 = v73756363657373)",
    }
    for name, oid in ids.items():
        u = names.index(name)
        specs["saved_" + name] = (
            f"(event_r{u} = v70756c6c5f72657175657374 & fork_r{u} & {oid} & {oid}_untrusted)"
        )
    receipts = m.get("object_receipts", [])
    need([r["object"] for r in receipts] == expected, "received id")
    if expected:
        [receipt] = receipts
        need(receipt["job"] == reader and receipt["step"] == 0, "receiver")
        specs["received"] = receipt["untrusted"]
    core = (w / "pair.smv").read_text().partition("CTLSPEC NAME ")[0]
    props = {name: "AG !q_" + name for name in specs}
    text = (
        core
        + "TRANS cancel_job = 0\nDEFINE\n"
        + "".join(f"  q_{n} := {v};\n" for n, v in specs.items())
        + "CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {e};\n" for e in props.values())
    )
    if not audit:
        (w / "query.smv").write_text(text)
    need((w / "query.smv").read_text() == text, "probe")
    invoke("ctl", ["NuSMV", "-ctt", "-dynamic", "query.smv"])
    a, blocks = parse((w / "ctl.log").read_text(), {"properties": props})
    for name, oid in ids.items():
        if a["saved_" + name]:
            st, ac = decode(blocks["saved_" + name])
            t = next(i for i, s in enumerate(st) if s[oid] == "TRUE")
            step(st, ac, t, names.index(name), 1)
    if a.get("received"):
        st, ac = decode(blocks["received"])
        t = next(i for i, s in enumerate(st) if s[receipt["received"]] == "TRUE")
        oid = ids[selected]
        s0 = next(i for i, s in enumerate(st) if s[oid] == "TRUE")
        step(st, ac, s0, names.index(selected), 1)
        step(st, ac, t, reader, 0)
        need(
            0 < s0 < t
            and all(
                s[oid] == "TRUE" and s[oid + "_untrusted"] == "TRUE" for s in st[s0:t]
            ),
            "lineage",
        )
    return {
        "answers": a,
        "expected": flags.get(selected),
        "source": selected,
        "index": ids,
        "candidates": expected,
        "codes": sorted(d["code"] for d in m["ir"]["diagnostics"]),
        "probe": digest(text.encode()),
        "log": digest((w / "ctl.log").read_bytes()),
    }


def main(d, b, audit):
    if not audit:
        d.mkdir()
    cases = list(fixtures())
    with ThreadPoolExecutor(3) as pool:
        rows = dict(
            zip(
                [it[0] for it in cases],
                pool.map(lambda x: task(d, b, x, audit), cases),
                strict=True,
            )
        )
    c = Counter()
    for k, _, flags, src in cases:
        r = rows[k]
        a = r["answers"]
        need(
            a["at"] and all(a["saved_" + name] == val for name, val in flags.items()),
            "premise",
        )
        if k == "original":
            need(
                "external-workflow-run" in r["codes"] and "received" not in a,
                "disconnected",
            )
            continue
        need(a == rows[k[:-1] + str(1 - int(k[-1]))]["answers"], "permutation")
        c["pairs"] += 1
        c["success"] += a["success"]
        c["received"] += a["received"]
        c["wrong"] += a["received"] != flags[src]
        c["other"] += a["received"] and src != "Prepare"
        c["other_if_prepare_saved"] += (
            a["received"] and src != "Prepare" and flags["Prepare"]
        )
    print(c, rows["original"]["answers"])
    for k, x in [("rows", rows), ("summary", c)]:
        p = d / (k + ".json")
        if not audit:
            dump(p, x)
        need(read(p.read_bytes()) == x, k)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
