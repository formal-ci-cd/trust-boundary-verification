"""Does one static row supply all composite inputs of the same generation?"""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v382"))
from panel382 import base, dump, encode, need, read, sha

PLAN = ("axis", "only", "omit")
DEPTHS = (0, 1, 2, 9)


def fixture(mode, rev, found, depth, missing=False):
    rows = [
        {"tag": "report", "folder": "out" if found else "empty"},
        {"tag": "other", "folder": "out"},
    ][:: (-1 if rev else 1)]
    matrix = {"include": [r.copy() for r in rows]}
    if mode != "only":
        matrix["tag"] = [r["tag"] for r in rows]
    if mode == "omit":
        matrix["tag"].append("absent")
        matrix["exclude"] = [{"tag": "absent"}]
    if missing:
        del matrix["include"][1]["folder"]
    _, common, _ = next(base.cases())
    files = {k: common[k] for k in ("reader.yml", "settings.json")}
    actions = {}

    def steps(i):
        ctx = "matrix" if not i else "inputs"
        args = {k: "${{ " + ctx + "." + k + " }}" for k in ("tag", "folder")}
        if i == depth:
            return [
                {
                    "shell": "bash",
                    "working-directory": args["folder"],
                    "run": "echo written > note.txt",
                },
                {
                    "uses": "actions/upload-artifact@v4",
                    "with": {"name": args["tag"], "path": "out/note.txt"},
                },
            ]
        return [{"uses": f"lab/note{i}@v1", "with": args}]

    for i in range(depth):
        n = f"action{i}.yml"
        files[n] = encode(
            {
                "name": "Example",
                "description": "simple",
                "inputs": {
                    k: {"description": "data", "required": True} for k in rows[0]
                },
                "runs": {"using": "composite", "steps": steps(i + 1)},
            }
        )
        actions[f"lab/note{i}@v1"] = {"path": n, "sha256": sha(files[n])}
    if actions:
        files["actions.json"] = encode(actions)
    files["source.yml"] = encode(
        {
            "name": "Notes",
            "on": "pull_request",
            "permissions": {"contents": "read"},
            "jobs": {
                "make": {
                    "strategy": {"matrix": matrix, "fail-fast": False},
                    "runs-on": "ubuntu-latest",
                    "steps": steps(0),
                }
            },
        }
    )
    target = int(rev)
    return files, None if missing else {
        "left": bool(found or target == 1),
        "right": bool(found or target == 0),
        "restored": bool(found),
        "write": bool(found),
    }


def cases():
    for mode, rev, found, depth in product(PLAN, (0, 1), (0, 1), DEPTHS):
        yield f"{mode}-{rev}{found}-{depth}", *fixture(mode, rev, found, depth)
    for depth in DEPTHS[1:]:
        yield f"missing-00-{depth}", *fixture("only", 0, 0, depth, True)


def signature():
    return sha(
        encode({k: [{n: sha(v) for n, v in y.items()}, want] for k, y, want in cases()})
    )


def one(d, b, k, y, audit):
    obs = base.trial(d, b, k, y, audit)
    if "rejection" in obs:
        return obs
    x = d / k
    m = read((x / "pair.smv.map.json").read_bytes())
    names = {o["job"]: o for o in m["objects"]}
    need(
        names.keys() == {0, 1}
        and len(m["objects"]) == 2
        and len(m.get("object_receipts", [])) == 1,
        (k, names.keys(), obs),
    )
    t = m["object_receipts"][0]
    target = int(k.split("-")[1][0])
    need(
        t["object"] == names[target]["id"]
        and names[target]["name"] == "report"
        and names[1 - target]["name"] == "other",
        "source",
    )
    expressions = {
        "left": names[0]["id"],
        "right": names[1]["id"],
        "restored": t["received"] + "_pr_restored",
        "write": "pr_artifact_boundary",
    }
    props = {n: f"AG !{v}" for n, v in expressions.items()}
    core = (x / "pair.smv").read_bytes().partition(b"CTLSPEC NAME ")[0]
    probe = (
        core
        + b"CTLSPEC FALSE;\n"
        + b"".join(f"CTLSPEC {v};\n".encode() for v in props.values())
    )
    args = ["NuSMV", "-ctt", "-dcx", "rows.smv"]
    if not audit:
        (x / "rows.smv").write_bytes(probe)
        dump(x / "trial.json", base.run(args, x, "trial"))
    r = read((x / "trial.json").read_bytes())
    need(
        (x / "rows.smv").read_bytes() == probe and r["cmd"] == args and r["code"] == 0,
        "trial",
    )
    log = (x / "trial.log").read_bytes()
    answers, _ = base.parse(log.decode(), {"properties": props})
    return {
        **obs,
        "target": target,
        "answers": answers,
        "trial_log": sha(log),
        "trial_model": sha(probe),
    }


def check(record, after):
    rows = record["rows"]
    need(
        record["solver"] == base.SOLVER
        and record["pin"] == signature()
        and rows.keys() == {k for k, _, _ in cases()},
        "scope",
    )
    ok = positive = 0
    for k, _, want in cases():
        v = rows[k]
        if want is None or (not after and not k.endswith("-0")):
            need(("matrix" if after else "動的・長大") in v["rejection"], (k, v))
            continue
        need(
            v["answers"] == want
            and v["receipt"] == [want["restored"]]
            and v["target"] == int(k.split("-")[1][0]),
            (k, v),
        )
        direct = rows[k[:-1] + "0"]
        need(
            all(
                v[f] == direct[f] for f in ("trial_model", "model", "probe", "answers")
            ),
            k,
        )
        ok += 1
        positive += int(want["restored"])
    print(ok, "accepted", len(rows) - ok, "rejected", positive, "restored", flush=True)


def main(d, b, after, audit):
    def version():
        return {
            "bin": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    if not audit:
        d.mkdir()
    out = version()
    with ThreadPoolExecutor(3) as pool:
        jobs = {k: pool.submit(one, d, b, k, y, audit) for k, y, _ in cases()}
        rows = {k: t.result() for k, t in jobs.items()}
    need(out == version(), "version")
    out.update(pin=signature(), rows=rows)
    if not audit:
        dump(d / "results.json", out)
    need(read((d / "results.json").read_bytes()) == out, "replay")
    check(out, after)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for name in ("before", "after"):
            check(read((D / (name + ".json")).read_bytes()), name == "after")
    else:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            sys.argv[3] == "after",
            "--audit" in sys.argv,
        )
