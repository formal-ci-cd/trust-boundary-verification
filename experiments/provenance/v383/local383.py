"""Compare isolated workspace assumptions with the corresponding pinned external calls."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v382"))
from panel382 import base, dump, encode, need, pair, read, sha


def inputs(pattern, active, match, bind):
    initial = pair(len(pattern), active, match, bind)
    refs = [f"lab/wrapper{i}@v1" for i in range(len(pattern))]
    current = [
        f"./.github/actions/note-{i}" if c == "L" else refs[i]
        for i, c in enumerate(pattern)
    ]
    files = {}
    for k, v in initial.items():
        if k == "actions.json":
            continue
        for old, new in zip(refs, current, strict=True):
            v = v.replace(old.encode(), new.encode())
        files[k] = v
    manifest = {}
    for i, name in enumerate(current):
        path = f"wrapper{i}.yml"
        manifest[name] = {"path": path, "sha256": sha(files[path])}
        if pattern[i] == "L":
            manifest[name]["assume_workspace_snapshot"] = True
    files["actions.json"] = encode(manifest)
    return files


def cases():
    for level in (1, 2, 3):
        for order in product("EL", repeat=level):
            pattern = "".join(order)
            for active, match, bind in product((0, 1), repeat=3):
                key = f"{pattern}-{active}{match}{bind}"
                yield key, inputs(pattern, active, match, bind), bool(active and match)


def signature():
    return sha(
        encode({k: [{n: sha(v) for n, v in y.items()}, ok] for k, y, ok in cases()})
    )


def one(root, b, k, y, audit):
    d = root / k
    info = base.trial(root, b, k, y, audit)
    need("rejection" not in info, (k, info.get("rejection")))
    meta = read((d / "pair.smv.map.json").read_bytes())
    flags = [
        v["source"]
        for v in meta["ir"]["diagnostics"]
        if v["code"] == "composite-workspace-snapshot"
    ]
    defs = read(y["actions.json"])
    for name, entry in defs.items():
        tag = " -> " + name + "#" + entry["sha256"]
        need(
            all(tag in v["source"] for v in meta["ir"]["jobs"][0]["steps"]), "location"
        )
        need(
            sum(x.endswith(tag) for x in flags) == int(name.startswith("./")),
            "assumption",
        )
    raw = (d / "pair.smv").read_bytes()
    core = raw.partition(b"CTLSPEC NAME ")[0]
    question = "AG !pr_artifact_boundary"
    need(
        (f"CTLSPEC NAME no_pr_artifact_boundary := {question};\n").encode() in raw,
        "policy",
    )
    test = core + f"CTLSPEC FALSE;\nCTLSPEC {question};\n".encode()
    call = ["NuSMV", "-ctt", "-dcx", "boundary.smv"]
    if not audit:
        (d / "boundary.smv").write_bytes(test)
        dump(d / "boundary.json", base.run(call, d, "boundary"))
    seen = read((d / "boundary.json").read_bytes())
    need(
        seen["cmd"] == call
        and seen["code"] == 0
        and (d / "boundary.smv").read_bytes() == test,
        "run",
    )
    log = (d / "boundary.log").read_bytes()
    a, _ = base.parse(log.decode(), {"properties": {"boundary": question}})
    return {
        **info,
        "assumptions": len(flags),
        "policy": a["boundary"],
        "policy_log": sha(log),
    }


def check(data):
    need(data["solver"] == base.SOLVER and data["pin"] == signature(), "inventory")
    targets = {k: ok for k, _, ok in cases()}
    rows = data["rows"]
    need(len(rows) == 112 and rows.keys() == targets.keys(), "size")
    for k, row in rows.items():
        shape, policy = k.split("-")
        sibling = "E" * len(shape) + "-" + policy
        assumptions = shape.count("L")
        need(
            row["diagnostics"].count("composite-workspace-snapshot")
            == assumptions
            == row["assumptions"],
            k,
        )
        need(
            sorted(d for d in row["diagnostics"] if d != "composite-workspace-snapshot")
            == ["cache-inventory-closed", "step-key"],
            "residual",
        )
        need(
            row["model"] == rows[sibling]["model"]
            and row["receipt"] == [targets[k]]
            and row["policy"] == targets[k]
            and len(row["policy_log"]) == 64,
            k,
        )
    print(
        len(rows),
        "pairs,",
        sum(targets.values()),
        "positive,",
        sum(bool(r["assumptions"]) for r in rows.values()),
        "assumed local inputs",
    )


def run(d, b, audit):
    if not audit:
        d.mkdir()

    def stamp():
        return {
            "bin": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    result = stamp()
    with ThreadPoolExecutor(3) as pool:
        jobs = {k: pool.submit(one, d, b, k, y, audit) for k, y, _ in cases()}
        rows = {k: j.result() for k, j in jobs.items()}
    need(stamp() == result, "versions")
    result.update(pin=signature(), rows=rows)
    if not audit:
        dump(d / "results.json", result)
    need(read((d / "results.json").read_bytes()) == result, "stored")
    check(result)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read((HERE / "results.json").read_bytes()))
    else:
        run(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
