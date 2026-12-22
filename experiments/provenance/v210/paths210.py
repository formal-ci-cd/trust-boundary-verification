"""Complete all predicted terminal outcomes after the very same fixed prefix."""

import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from xml.etree import ElementTree as ET

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v208"), str(V / "v196")]
from check208 import PIN, encode, probe, read, registry, require, run, save, sha
from paths196 import frames, preserves
from replay196 import complete_log, completion


def destinations(a, n):
    targets = {str(i) for i in range(n) if a["origin" + str(i)]}
    if a["empty"]:
        targets.add("none")
    require(targets and a["at"] and a["finish"] and not a["no_completion"], "domain")
    return sorted(targets)


def sequence(ops):
    return [str(i + 1) for i in range(len(ops)) for _ in range(2)] + ["1"]


def length(ops, mode, goal):
    pending = sum(c in "RK" for c in ops) if mode.startswith("two") else 0
    return 3 * len(ops) + pending + 1 + int(goal != "none")


def records(meta, n):
    r = {}
    for i in range(n):
        [obj] = [o for o in meta["objects"] if o["job"] == i and o["step"] == 1]
        [rec] = [
            x
            for x in meta["object_receipts"]
            if x["object"] == obj["id"] and x["job"] == n and x["step"] == 0
        ]
        r[str(i)] = (
            obj["id"],
            rec,
            meta["run_pair"]["object_restorations"][rec["received"]],
        )
    return r


def partial(ops, mode, goal, meta, first):
    n = len(ops)
    start = sequence(ops)
    end = length(ops, mode, goal)
    tree = ET.Element(
        "counter-example", type="0", id="1", desc="Synthetic terminal path"
    )

    def vals(parent, tag, index, entries):
        g = ET.SubElement(parent, tag, id=str(index))
        for k, v in sorted(entries.items()):
            ET.SubElement(g, "value", variable=k).text = v

    lookup = records(meta, n)
    for i in range(end + 1):
        row = ET.SubElement(tree, "node")
        state = {"fork_r0": "TRUE"}
        if first and i <= len(start):
            state = first[0][i]
        if i == end:
            state[f"pc_j{n}"] = "skipped" if goal == "none" else "done"
            for j, (_, _, flag) in lookup.items():
                state[flag] = "TRUE" if goal == j else "FALSE"
        vals(row, "state", i + 1, state)
        if i == end:
            break
        u = {"cancel_job": "0"}
        if i < len(start):
            u = first[1][i] if first else {**u, "actor": start[i]}
        vals(row, "input", i + 2, u)
    ET.SubElement(tree, "loops").text = " "
    return ET.tostring(tree, encoding="utf-8", xml_declaration=True)


def inspect(ops, mode, goal, m, pair, first):
    xs, us = pair
    n = len(ops)
    seq = sequence(ops)
    t = len(seq)
    end = length(ops, mode, goal)
    require(
        len(xs) == end + 1 and len(us) == end and [u["actor"] for u in us[:t]] == seq,
        "prefix length or order",
    )
    if first:
        require(
            xs[: t + 1] == first[0][: t + 1] and us[:t] == first[1][:t],
            "different prefix",
        )
    require(
        all(
            x["fork_r0"] == "TRUE"
            and x["event_r0"] == "v70756c6c5f72657175657374"
            and x["event_r1"] == "v776f726b666c6f775f72756e"
            for x in xs
        ),
        "context",
    )
    require(all(u["cancel_job"] == "0" for u in us), "cancel")
    table = records(m, n)
    first_oid = table["0"][0]
    pending = [
        f"artifact_pending_j{i}_s1"
        for i, k in enumerate(ops)
        if k in "RK" and mode.startswith("two")
    ]
    s = xs[t]
    require(
        s["pc_j0"] == "done"
        and s[f"pc_j{n}"] == "waiting"
        and all(s[f"pc_j{i}"] == "s1" for i in range(1, n))
        and all(s[p] == "FALSE" for p in pending),
        "pc",
    )
    require(
        s[first_oid] == s[first_oid + "_untrusted"] == "TRUE"
        and all(s[table[str(i)][0]] == "FALSE" for i in range(1, n)),
        "checkpoint",
    )

    def owner(x):
        found = [j for j, (oid, _, _) in table.items() if x[oid] == "TRUE"]
        require(len(found) <= 1, "slot")
        if found:
            require(x[table[found[0]][0] + "_untrusted"] == "TRUE", "origin")
        return found[0] if found else "-"

    live = [owner(x) for x in xs]
    require(
        live[:t] == ["-"] * t and live[t] == "0" and xs[t - 1]["pc_j0"] == "s1", "first"
    )
    calls = []
    for i, u in enumerate(us[t:], t):
        x, y = xs[i], xs[i + 1]
        j = int(u["actor"]) - 1
        require(0 <= j <= n, "idle or actor")
        if j == n:
            continue
        require(x[f"pc_j{j}"] == "s1" and j > 0, "unexpected upload")
        pend = f"artifact_pending_j{j}_s1"
        deletion = ops[j] in "RK" and (pend not in pending or x[pend] == "FALSE")
        success = deletion and u[f"artifact_delete_j{j}_s1"] == "TRUE"
        if mode[-1] == "1" and deletion:
            require(success, "fixed delete")
        value = "-" if success else live[i]
        if pend in pending and x[pend] == "FALSE":
            require(y[pend] == "TRUE" and y[f"pc_j{j}"] == "s1", "interrupted phase")
            kind = "delete" if success else "retain"
        else:
            saved = value == "-"
            if saved:
                value = str(j)
            require(
                y[f"outcome_j{j}_s1"]
                == ("v73756363657373" if saved else "v6661696c757265"),
                "result",
            )
            require(
                y[f"pc_j{j}"] == ("done" if saved or ops[j] in "CK" else "failed"),
                "conclusion",
            )
            kind = "store" if saved else "collision"
        require(live[i + 1] == value, "store change")
        calls.append([j, kind, value])
    require(
        all(xs[-1][f"pc_j{i}"] in {"done", "failed"} for i in range(n))
        and live[-1] != "-",
        "terminal",
    )
    for j, (oid, r, flag) in table.items():
        require(
            all(x[flag] == x[r["received"]] == "FALSE" for x in xs[:-1]),
            "early receipt",
        )
        require(
            xs[-1][flag] == xs[-1][r["received"]] == ("TRUE" if goal == j else "FALSE"),
            "receipt",
        )
        if goal == j:
            require(live[-2] == j and xs[-1][r["untrusted"]] == "TRUE", "generation")
    require(us[-1]["actor"] == str(n + 1), "reader job")
    if goal == "none":
        require(
            xs[-2][f"pc_j{n}"] == "waiting" and xs[-1][f"pc_j{n}"] == "skipped",
            "reader skip",
        )
    else:
        require(
            xs[-2][f"pc_j{n}"] == "s0"
            and xs[-1][f"pc_j{n}"] == "done"
            and xs[-1][f"outcome_j{n}_s0"] == "v73756363657373",
            "reader site",
        )
    return {
        "checkpoint": t + 1,
        "states": len(xs),
        "width": len(xs[t]),
        "steps": calls,
        "prefix": sha(encode([xs[: t + 1], us[:t]])),
    }


def one(inputs, d, info, audit):
    key, mode, answers, expected = info
    ops = key.split("-")[0]
    base = inputs / (key + "-" + mode[:-1] + ".zip")
    dest = d / (key + "-" + mode + ".zip")
    require(sha(base.read_bytes()) == expected, "matching archive")
    with zipfile.ZipFile(base) as z:
        m = read(z.read("pair.smv.map.json"))
        text, _ = probe(ops, mode[:-1], int(mode[-1]), m, z.read("pair.smv").decode())
        require(z.read(mode[-1] + ".smv") == text.encode(), "binding")
    goals = destinations(answers, len(ops))
    report = {"goals": goals, "paths": {}, "probe": sha(text.encode())}
    with tempfile.TemporaryDirectory(dir=d) as tmp:
        wd = Path(tmp)
        if audit:
            with zipfile.ZipFile(dest) as z:
                for fn in z.namelist():
                    require(Path(fn).name == fn and fn not in {".", ".."}, "archive")
                    with (wd / fn).open("xb") as f:
                        f.write(z.read(fn))
        else:
            (wd / "all.smv").write_text(text)
        require((wd / "all.smv").read_bytes() == text.encode(), "model")
        first = None
        for goal in goals:
            tag = "p" + goal
            part = partial(ops, mode, goal, m, first)
            xml = wd / (tag + ".xml")
            cmd = ["NuSMV", "-int"]
            ctl = completion(tag)
            if not audit:
                xml.write_bytes(part)
                (wd / (tag + ".cmd")).write_bytes(ctl)
                save(wd / (tag + ".json"), run(cmd, wd, tag, control=ctl))
            rec = read((wd / (tag + ".json")).read_bytes())
            require(
                part == xml.read_bytes()
                and rec["cmd"] == cmd
                and (wd / (tag + ".cmd")).read_bytes() == ctl,
                "call",
            )
            try:
                require(rec["code"] == 0, "solver")
                full = frames((wd / (tag + "-full.xml")).read_bytes(), m, True)
                complete_log((wd / (tag + ".log")).read_text(), len(full[0]))
                preserves(frames(part, m, False), full)
                report["paths"][goal] = inspect(ops, mode, goal, m, full, first)
                if first is None:
                    first = full
            except (ValueError, FileNotFoundError, KeyError, ET.ParseError) as e:
                report["unknown"] = [goal, repr(e)]
                break
        if not audit:
            with zipfile.ZipFile(
                dest, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3
            ) as z:
                for p in wd.iterdir():
                    z.write(p, p.name)
    report["archive"] = sha(dest.read_bytes())
    return key + "-" + mode, report


def main(inputs, d, audit, pilot):
    ref = registry()
    require(sha(encode(ref)) == PIN, "plan")
    rows = read((inputs / "rows.json").read_bytes())
    args = []
    for k, r in sorted(ref.items()):
        if pilot and k not in {"NRK-success", "NN-failure", "NKKR-failure"}:
            continue
        seq = k.split("-")[0]
        for label, expected in r["expected"].items():
            if label[-1] == "1" and not set(seq) & set("RK"):
                continue
            trial = rows[k + "-" + label[:-1]]
            answers = trial["answers"][label[-1]]
            require(answers == expected, "unresolved CTL")
            args.append((k, label, answers, trial["sha"]))
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(3) as pool:
        out = dict(pool.map(lambda x: one(inputs, d, x, audit), args))
    p = d / "evidence.json"
    if not audit:
        save(p, out)
    require(read(p.read_bytes()) == out, "audit")
    missing = [(k, r["unknown"]) for k, r in out.items() if "unknown" in r]
    print(len(out), len(missing), missing[:3])


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
