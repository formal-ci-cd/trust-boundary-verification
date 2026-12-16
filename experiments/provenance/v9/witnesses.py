"""Uniformly specialize a schedule for structural reachability, never for absence."""

import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from cohorts import SETS, check, convert, objects, read, sha
from long_order import pack
from order_effect import audit, reduce_model, specialized
from records import data, first_receipt, lines
from swap import pcs

# isort: split
from fold import commands, validate, verify


def choose(m, text, kind, rank=0):
    jobs = m["ir"]["jobs"]
    links = {}
    for j, job in enumerate(jobs):
        links.setdefault((job["run"], job["id"]), []).append(j)
    deps = [tuple(k for dep in job["needs"] for k in links[(job["run"], dep)]) for job in jobs]

    def order(ends):
        sequence = []
        active = set()

        def visit(j):
            if j in sequence:
                return
            check(j not in active, "cycle")
            active.add(j)
            for dep in deps[j]:
                visit(dep)
            sequence.append(j)

        for j in ends:
            visit(j)
        return sequence

    origins = {o["id"]: o for o in m["objects"]}
    if kind == "object":
        pairs = set()
        for r in m.get("object_receipts", []):
            o = origins[r["object"]]
            if o["job"] == r["job"] and (o["post"] or o["step"] >= r["step"]):
                continue
            pairs.add((o["job"], r["job"]))
    else:
        pairs = {(o["job"],) for o in origins.values()}
    costs = {j: len(v) for j, v in pcs(text).items()}
    schedules = set()
    for pair in pairs:
        path = order(pair)
        if len(pair) == 2 and path.index(pair[0]) > path.index(pair[1]):
            continue
        schedules.add((sum(costs[j] for j in path), tuple(path)))
    if len(schedules) <= rank:
        return None
    cost, path = sorted(schedules)[rank]
    return {"order": path, "cost": cost, "k": min(cost, 160), "schedules": len(schedules)}


def prepare(binary, root, out, group):
    source = root / "bench" / group
    pins = read(source / "inputs.json")
    check(
        pins["compiler"] == sha(binary) and pins["rows"] == sha(source / "reports.jsonl"), "version"
    )
    src = Path(SETS[group][1]) if group == "dev" else root / SETS[group][1]
    out.mkdir(parents=True)
    for kind in ["save", "object"]:
        (out / kind).mkdir()
    batch = {"save": {}, "object": {}}
    rows = lines(source / "reports.jsonl")
    for row in rows:
        i = str(row["id"])
        if "save" not in row["solver"]:
            continue
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            f = src / (row["input"] + ".yml")
            check(sha(f) == row["input"], "input")
            shutil.copyfile(f, work / "input.yml")
            obs = "object" in row["solver"]
            _, m = convert(binary, work, ["./input.yml"], obs)
            raw = (work / ("observed.smv" if obs else "model.smv")).read_text()
            if obs:
                check(
                    objects.questions(m, raw)[0] == (source / "object" / (i + ".smv")).read_text(),
                    "observations",
                )
            else:
                check(sha(work / "model.smv") == row["scan"]["sha"], "original")
        for kind, group_rows in batch.items():
            if kind not in row["solver"]:
                continue
            f = source / kind / (i + ".smv")
            check(sha(f) == row["solver"][kind], "translation")
            text = f.read_text()
            pick = choose(m, text, kind)
            if pick is None:
                group_rows[i] = {"status": "no-candidate", "base": sha(f)}
                continue
            dest = out / kind
            model, _, info = reduce_model(text, pick["order"])
            check(audit(specialized(text, pick["order"]), model) == info, "verification")
            target = dest / (i + ".smv")
            target.write_text(model)
            (dest / (i + ".in")).write_bytes(commands(kind, pick["k"]))
            group_rows[i] = dict(**pick, status="test", base=sha(f), model=sha(target), stats=info)
    for kind, targets in batch.items():
        wd = out / kind
        (wd / "records.json").write_text(json.dumps(targets, sort_keys=True, indent=2))
        ids = sorted(
            [i for i, r in targets.items() if r["status"] == "test"],
            key=lambda i: -(wd / (i + ".smv")).stat().st_size,
        )
        (wd / "order").write_text("".join(i + "\n" for i in ids))
        pack(wd, [wd / "order", *[wd / (i + ext) for i in ids for ext in (".smv", ".in")]])
        print(kind, len(targets), len(ids), max(targets[i]["cost"] for i in ids))


def finish(root, out, group, kind):
    source = root / "bench" / group
    rows = lines(source / "reports.jsonl")
    wd = out / kind
    targets = read(wd / "records.json")
    ids = (wd / "order").read_text().split()
    check(targets.keys() == {str(x["id"]) for x in rows if kind in x["solver"]}, "targets")
    check(
        len(ids) == len(set(ids))
        and set(ids) == {i for i, r in targets.items() if r["status"] == "test"},
        "order",
    )
    files = [wd / "order", *[wd / (i + ext) for i in ids for ext in (".smv", ".in")]]
    check(
        (wd / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "manifest",
    )
    result = {i: {"status": "no-candidate"} for i in targets if i not in ids}
    for i, log, meta in data(wd, ids):
        pick = targets[i]
        base = source / kind / (i + ".smv")
        target = wd / (i + ".smv")
        check(pick["base"] == sha(base) == rows[int(i)]["solver"][kind], "old model")
        text = base.read_text()
        model, excluded, info = reduce_model(text, pick["order"])
        check(audit(specialized(text, pick["order"]), model) == pick["stats"] == info, "fold")
        k = pick["k"]
        check(
            target.read_text() == model
            and sha(target) == pick["model"]
            and (wd / (i + ".in")).read_bytes() == commands(kind, k),
            "new model",
        )
        status, cut = validate(log, meta["exit"], k, kind, target)
        if status == "present":
            start = verify(log, k, kind, pick["order"], excluded)
            if kind == "object":
                witness = first_receipt(model, log, rows[int(i)]["graph"]["entries"], k)
                check(witness["depth"] == cut, "receipt")
                meta.update(witness)
            else:
                meta["depth"] = start
        result[i] = dict(status=status, **meta)
    print(group, kind, Counter(x["status"] for x in result.values()))
    (wd / "answers.json").write_text(json.dumps(result, indent=2) + "\n")


def controls(d):
    d.mkdir()
    base = Path("outputs/provenance-v5/clean-v4/controls")
    for kind in ["save", "object"]:
        for label, expected in [("normal", "present"), ("skip", "unconfirmed")]:
            wd = d / (kind + label)
            wd.mkdir()
            path = base / ("save" if kind == "save" else "") / label
            m = read(path / ("objects.smv.map.json" if kind == "object" else "plain.smv.map.json"))
            text = (path / (kind + ".smv")).read_text()
            pick = choose(m, text, kind)
            k = pick["k"]
            model, exclude, info = reduce_model(text, pick["order"])
            check(audit(specialized(text, pick["order"]), model) == info, "verification")
            f = wd / "model.smv"
            f.write_text(model)
            p = subprocess.run(
                ["NuSMV", "-int"],
                cwd=wd,
                input=commands(kind, k),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=60,
                check=False,
            )
            (wd / "solver.log").write_bytes(p.stdout)
            status, _ = validate(p.stdout, p.returncode, k, kind, f)
            print(label, kind, k, status)
            check(status == expected, "controls")
            if status == "present":
                verify(p.stdout, k, kind, pick["order"], exclude)


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "controls":
        controls(Path(sys.argv[2]))
    elif mode == "prepare":
        prepare(
            Path(sys.argv[2]).resolve(),
            Path(sys.argv[3]),
            Path(sys.argv[4]) / sys.argv[5],
            sys.argv[5],
        )
    elif mode == "finish":
        finish(Path(sys.argv[2]), Path(sys.argv[3]) / sys.argv[4], sys.argv[4], sys.argv[5])
    else:
        raise ValueError("unknown operation")
