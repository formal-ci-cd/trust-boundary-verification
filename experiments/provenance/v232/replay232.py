"""Complete and execute witnesses from identical saved states. No CI operations."""

import resource
import shutil
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

from contrast import V, design, key, need, orders

sys.path[:0] = [str(V / "v196"), str(V / "v229")]
from endpoints229 import dump, read, run, sha
from paths196 import frames, preserves
from replay196 import complete_log, completion

PIN = "033fd34292aa4129a423c4daf565ad2bc9eb3cf7f77999cf744e2315ac94d0fe"


def layout(m):
    jobs = m["ir"]["jobs"]
    need(
        len(jobs) == 3 and len(m["objects"]) == 2 and len(m["object_receipts"]) == 2,
        "layout",
    )
    ids = {j["id"]: i for i, j in enumerate(jobs)}
    loc = {}
    for slug in "ab":
        i = ids[slug]
        [o] = [x for x in m["objects"] if x["job"] == i and x["step"] == 1]
        [rec] = [
            t
            for t in m["object_receipts"]
            if t["object"] == o["id"] and t["job"] == ids["receive"] and t["step"] == 0
        ]
        slot = 1 + m["objects"].index(o)
        loc[slug] = (
            i,
            o["id"],
            m["run_pair"]["object_restorations"][rec["received"]],
            slot,
        )
    return loc, ids["receive"]


def schedule(loc, j, row):
    a = loc[row["first"]][0]
    b = loc[row["second"]][0]
    return [a] * 3 + [b] * 3 + [j] * (1 + row["receive"])


def xml(loc, j, row, prefix):
    order = schedule(loc, j, row)
    doc = ET.Element("counter-example", type="0", id="1", desc="Two writers")

    def put(node, tag, n, items):
        section = ET.SubElement(node, tag, id=str(n))
        for k, v in sorted(items.items()):
            ET.SubElement(section, "value", variable=k).text = v

    for i in range(len(order) + 1):
        node = ET.SubElement(doc, "node")
        put(
            node,
            "state",
            i + 1,
            prefix[0][i] if prefix and i <= 5 else {"fork_r0": "TRUE"},
        )
        if i == len(order):
            break
        u = {"actor": str(order[i] + 1), "cancel_job": "0"}
        if prefix and i <= 5:
            u = prefix[1][i].copy()
        if i == 5 and row["remove"] is not None:
            u[f"artifact_delete_j{order[i]}_s1"] = str(row["remove"]).upper()
        put(node, "input", i + 2, u)
    ET.SubElement(doc, "loops").text = " "
    return ET.tostring(doc, encoding="utf-8", xml_declaration=True)


def verify(loc, j, row, pair, prev):
    st, us = pair
    order = schedule(loc, j, row)
    a, first = loc[row["first"]][:2]
    b, second = loc[row["second"]][:2]
    need(
        [int(u["actor"]) - 1 for u in us] == order
        and all(u["cancel_job"] == "0" for u in us),
        "order",
    )
    need(all(s["fork_r0"] == "TRUE" for s in st), "fork")
    need(
        st[2][f"pc_j{a}"] == "s1"
        and st[2][first] == "FALSE"
        and all(
            x[first] == x[first + "_untrusted"] == "TRUE"
            and x[second] == "FALSE"
            and x[f"pc_j{j}"] == "waiting"
            for x in st[3:6]
        ),
        "checkpoint",
    )
    need(st[3][f"pc_j{a}"] == "done" and st[5][f"pc_j{b}"] == "s1", "pending")
    deletion = f"artifact_delete_j{b}_s1"
    if row["remove"] is not None:
        need(us[5][deletion] == str(row["remove"]).upper(), "deletion")
    if prev:
        need(
            st[:6] == prev[0][:6]
            and us[:5] == prev[1][:5]
            and {k for k in us[5] if us[5][k] != prev[1][5][k]} == {deletion},
            "common prefix",
        )
    end = st[-1]
    need(end[f"pc_j{b}"] == ("done" if row["success"] else "failed"), "upstream")
    need(end[f"pc_j{j}"] == ("done" if row["receive"] else "skipped"), "reader")
    for slug, (_, oid, hist, slot) in loc.items():
        stored = slug == row["stored"]
        hit = stored and row["receive"]
        need(all(x[oid] == str(stored).upper() for x in st[6:]), "final inventory")
        if stored:
            need(end[oid + "_untrusted"] == "TRUE", "end origin")
        need(
            all(s[hist] == "FALSE" for s in st[:-1]) and end[hist] == str(hit).upper(),
            "receipt history",
        )
        if hit:
            need(
                us[-1][f"choice_j{j}_s0"] == str(slot) and st[-2][f"pc_j{j}"] == "s0",
                "receiver selection",
            )
    return {
        "common": key([st[:6], us[:5]]),
        "at_c": key(st[3]),
        "at_d": key(st[6]),
        "full": key(pair),
    }


def one(home, out, k, r, audit):
    wd = out / k
    if not audit:
        wd.mkdir()
    with zipfile.ZipFile(home / (k + ".zip")) as z:
        for n, b in orders.material(r["args"]).items():
            need(z.read(n) == b, n)
        body = z.read("both.smv")
        m = read(z.read("pair.smv.map.json"))
    dest = wd / "all.smv"
    if not audit:
        dest.write_bytes(body)
    need(dest.read_bytes() == body, "source")
    loc, j = layout(m)
    prev = {}
    paths = []
    for i, ex in enumerate(r["paths"]):
        stem = f"p{i}"
        first = prev.get(ex["first"])
        seed = xml(loc, j, ex, first)
        target = wd / (stem + ".xml")
        script = completion(stem)
        cmd = ["NuSMV", "-int"]
        meta = wd / (stem + ".json")
        if not audit:
            target.write_bytes(seed)
            dump(meta, run(cmd, wd, stem, script))
        result = read(meta.read_bytes())
        need(
            result["cmd"] == cmd
            and result["code"] == 0
            and target.read_bytes() == seed,
            "solver",
        )
        log = (wd / (stem + ".log")).read_bytes()
        complete_log(log.decode(), len(schedule(loc, j, ex)) + 1)
        raw = (wd / (stem + "-full.xml")).read_bytes()
        pair = frames(raw, m, True)
        preserves(frames(seed, m, False), pair)
        entry = verify(loc, j, ex, pair, first)
        entry.update(log=sha(log), xml=sha(raw), cmd=sha(script))
        paths.append(entry)
        prev[ex["first"]] = pair
    return {"source": sha(body), "paths": paths}


def main(home, out, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    d = design()
    need(key(d) == PIN, "design")
    solver = Path(shutil.which("NuSMV"))
    sig = sha(solver.read_bytes())
    if not audit:
        out.mkdir()
    entries = list(d)
    if pilot:
        entries = [
            next(
                k
                for k, r in d.items()
                if r["args"][0] == o
                and r["args"][1] == g
                and r["args"][2:4] == [True, True]
            )
            for o in ["ab", "ba", "free"]
            for g in ["success", "failure", "all"]
        ]

    def task(k):
        return one(home, out, k, d[k], audit)

    with ThreadPoolExecutor(6) as pool:
        rows = dict(zip(entries, pool.map(task, entries), strict=True))
    need(sig == sha(solver.read_bytes()), "solver")
    payload = {"rows": rows, "solver": sig, "design": PIN}
    path = out / "results.json"
    if not audit:
        dump(path, payload)
    else:
        need(read(path.read_bytes()) == payload, "recount")
    print(len(rows), sum(len(r["paths"]) for r in rows.values()), flush=True)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
