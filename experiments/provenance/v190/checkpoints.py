"""Differentiate two existential searches, choices at a shared state and exclusive ends."""

import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v184"), str(V / "v161"), str(V / "v187")]
from cases import cases
from evaluate import parse
from paths import vector
from run184 import digest, dump, inputs, need, probe, read, registry, run
from trace165 import decode, witness


def population():
    rows = registry()
    for k, v in rows.items():
        if v["mode"] == "schedule" and v["lock"] != "ready":
            continue
        files = inputs(v["mode"], v["args"])
        yield k, v, files
    for k, files, expected in cases():
        if not (k.endswith("a") and expected["both"]):
            continue
        for required in [True, False]:
            settings = read(files["settings.json"])
            settings["require_artifact_selection"] = required
            yield (
                f"dual-{k}-{int(required)}",
                {"mode": "dual", "lock": required},
                {
                    **files,
                    "settings.json": json.dumps(settings, sort_keys=True).encode(),
                },
            )


def formulas(text, m, r):
    if r["mode"] == "dual":
        js = m["ir"]["jobs"]
        need([j["id"] for j in js] == ["send", "report", "review"], "jobs")
        [obj] = m["objects"]
        defs = {}
        for i, which in [(1, "a"), (2, "b")]:
            [rec] = [
                v
                for v in m["object_receipts"]
                if v["job"] == i and v["object"] == obj["id"] and v["step"] == 0
            ]
            defs[which] = m["run_pair"]["object_restorations"][rec["received"]]
        defs["ready"] = (
            f"(pc_j0 in {{done,failed}} & pc_j1 = waiting & pc_j2 = waiting & {obj['id']} & {obj['id']}_untrusted)"
        )
        core = text.partition("CTLSPEC NAME ")[0] + "TRANS cancel_job = 0\n"
    else:
        raw, ids, defs = probe(text, m, r)
        core = "".join(l for l in raw.splitlines(True) if not l.startswith("CTLSPEC "))
        if r["mode"] == "delete":
            expr = (
                f"(req165_ready & (!{ids['a']} | !{ids['a']}_untrusted | {ids['b']}))"
            )
            return core + "DEFINE\n  weak_only := " + expr + ";\n", {
                "weak": "AG !req165_ready",
                "gap": "AG !weak_only",
            }
        defs = {k: "req165_" + k for k in ["a", "b", "ready", "later"]}
    done = " & ".join(
        f"(pc_j{i} in {{done, failed, skipped, cancelled}})" for i in range(3)
    )
    defs.update(
        both="(h_a & h_b)",
        only_a=f"({done} & h_a & !h_b)",
        only_b=f"({done} & h_b & !h_a)",
    )
    core += "DEFINE\n" + "".join(f"  h_{k} := {v};\n" for k, v in defs.items())
    specs = {k: "AG !h_" + k for k in ("a", "b", "both")}
    for k in ("ready", "later") if "later" in defs else ("ready",):
        specs[k] = "AG !h_" + k
        for v in ["a", "b", "both"]:
            specs[k + "_" + v] = f"AG !(h_{k} & EF h_{v})"
        for name, a, b in [("shared", "a", "b"), ("exclusive", "only_a", "only_b")]:
            specs[k + "_" + name] = f"AG !((h_{k} & EF h_{a}) & EF h_{b})"
    return core, specs


def record(path, obj, audit):
    if not audit:
        dump(path, obj)
    need(read(path.read_bytes()) == obj, str(path))


def runcheck(d, args, stem, audit):
    p = d / (stem + ".json")
    if not audit:
        dump(p, run(args, d, stem))
    r = read(p.read_bytes())
    need(r["code"] == 0 and r["cmd"] == list(map(str, args)), stem)


def paths(m, model, blocks):
    names = sorted(vector(model, m))
    vec = {}
    order = {}
    for key in ("a", "b"):
        [hit] = witness(blocks[key], m, key)
        [obj] = [o for o in m["objects"] if o["id"] == hit[1]]
        need(m["ir"]["jobs"][obj["job"]]["id"] == key, "winner")
        states, _ = decode(blocks[key])
        c = next(i for i, s in enumerate(states) if s["h_ready"] == "TRUE")
        late = next(i for i, s in enumerate(states) if s["h_later"] == "TRUE")
        need(late > c and hit[2] == late + 1, "time")
        points = [{n: s[n] for n in names} for s in states[: late + 1]]
        vec[key] = points
        order[key] = {
            "c": c + 1,
            "d": late + 1,
            "receipt": hit[3],
            "trace": digest(json.dumps(points, sort_keys=True).encode()),
        }
    return {
        "width": len(names),
        "initial": vec["a"][0] == vec["b"][0],
        "prefix": vec["a"][:-1] == vec["b"][:-1],
        "different": [n for n in names if vec["a"][-1][n] != vec["b"][-1][n]],
        "indices": order,
    }


def one(d, b, row, audit):
    k, r, files = row
    wd = d / k
    if not audit:
        wd.mkdir()
        for n, blob in files.items():
            (wd / n).write_bytes(blob)
    need(all((wd / n).read_bytes() == blob for n, blob in files.items()), k)
    try:
        runcheck(
            wd,
            [
                b,
                "compile",
                "source.yml",
                "reader.yml",
                "--scenario",
                "settings.json",
                "--trace-run-pair",
                "0:1",
                "--trace-pr-placement",
                "objects",
                "--output",
                "pair.smv",
            ],
            "build",
            audit,
        )
        m = read((wd / "pair.smv.map.json").read_bytes())
        core, spec = formulas((wd / "pair.smv").read_text(), m, r)
        text = (
            core
            + "CTLSPEC FALSE;\n"
            + "".join(f"CTLSPEC {s};\n" for s in spec.values())
        )
        if not audit:
            (wd / "queries.smv").write_text(text)
        need((wd / "queries.smv").read_text() == text, k)
        runcheck(wd, ["NuSMV", "-ctt", "-dynamic", "queries.smv"], "ctl", audit)
        body = (wd / "ctl.log").read_bytes()
        a, blocks = parse(body.decode(), {"properties": spec})
        o = {"answers": a, "model": digest(text.encode()), "log": digest(body)}
        if r["mode"] == "schedule" and a["a"] and a["b"]:
            o["paths"] = paths(m, text, blocks)
        return o
    except (ValueError, KeyError, StopIteration) as e:
        return {"unknown": repr(e)}


def main(d, b, audit):
    if not audit:
        d.mkdir()
    pending = list(population())
    need(len(pending) == len({k for k, *_ in pending}) == 120, "population")
    with ThreadPoolExecutor(4) as pool:
        rows = dict(
            zip(
                [k for k, *_ in pending],
                pool.map(lambda row: one(d, b, row, audit), pending),
                strict=True,
            )
        )
    count = {}
    for k, r, files in pending:
        row = rows[k]
        mode = r["mode"] + ("-" + str(int(r["lock"])) if r["mode"] == "dual" else "")
        c = count.setdefault(mode, Counter())
        c["n"] += 1
        if "unknown" in row:
            c["unknown"] += 1
            continue
        a = row["answers"]
        for name, val in a.items():
            c[name] += val
        for stage in ("ready", "later"):
            if stage in a:
                c[stage + "_separate"] += a[stage + "_a"] and a[stage + "_b"]
        if "paths" in row:
            c["prefix"] += row["paths"]["prefix"]
            c["different"] += bool(row["paths"]["different"])
    record(d / "rows.json", rows, audit)
    record(d / "results.json", count, audit)
    print(count)
    print(Counter(v["unknown"] for v in rows.values() if "unknown" in v))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
