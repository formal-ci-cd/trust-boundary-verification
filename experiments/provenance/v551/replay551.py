"""Reassemble and translate only the incomplete rows of the exploratory v549 arm."""

import re
import sys
from collections import Counter
from pathlib import Path

from audit551 import DOWN, TABLE, UP, V, load, need

sys.path.insert(0, str(V / "v541"))
from measure541 import FLAGS, load_units, pairs, roles, save


def outcome(m):
    result = []
    for side, prefix in enumerate([UP + "@", DOWN + "@"]):
        key = ("sender", "receiver")[side]
        if roles(m)[key]:
            result.append("ok")
            continue
        reasons = set()
        for job in m["ir"]["jobs"]:
            if job["run"] != side:
                continue
            for step in job["steps"]:
                for op in step["operations"]:
                    if op["kind"] != "Unsupported" or not op[
                        "action"
                    ].lower().startswith(prefix):
                        continue
                    codes = {
                        q["code"]
                        for q in m["ir"]["diagnostics"]
                        if q.get("source") == step["source"]
                    }
                    if "action-contract" not in codes:
                        reasons.update(
                            codes
                            & {
                                "workspace-path",
                                "artifact-name-expression-unresolved",
                                "artifact-repository",
                                "artifact-collection-ids",
                            }
                        )
                        continue
                    ref = op["action"].split("@")[1]
                    if re.fullmatch("v[1-3]([.][0-9]+)*", ref):
                        reasons.add("legacy")
                    elif ref == "v4.0.0":
                        reasons.add("early")
                    elif (
                        side == 1 and ref == "b4b15b8c7c6ac21ea08fcf65892d2ee8f75cf882"
                    ):
                        reasons.add("other-action")
                    elif any(
                        op["action"] in (d["reference"], prefix + d["revision"])
                        for d in load(TABLE)
                    ):
                        reasons.add("new")
                    else:
                        reasons.add("unverified")
        need(reasons, key)
        result.append("+".join(sorted(reasons)))
    return result


def run(w, b, out):
    units = load_units(w)
    locked = load(V / "v549/sensitivity.json")
    base = w / "assumed2"
    need(load(base / "sensitivity.json") == locked, "v549")
    doc = load(base / "private.json")
    need(len(doc) == len(units) == 402, "cohort")
    ext = load(w / "extra/private.json")
    counts = Counter()
    out.mkdir(mode=0o700)
    for i, r in enumerate(doc):
        if i < 100 or r["status"] != "flat" or (r["sender"] and r["receiver"]):
            continue
        p = base / f"{i:03d}"
        m = load(p / "model.smv.map.json")
        need(
            all(r[k] == v for k, v in roles(m).items())
            and pairs.sha(p / "model.smv") == r["model"],
            "frozen roles",
        )
        prior = outcome(m)
        u = units[i]
        support = dict(u["support"])
        if str(i) in ext:
            additional = ext[str(i)]["additional"]
            need(not set(additional).intersection(support), "extra collision")
            support.update(additional)
        inp = {name: (p / Path(name).name, h) for name, h in support.items()}
        new = out / f"{i:03d}"
        status = pairs.compile_pair(
            b,
            new,
            u["names"],
            inp,
            [*FLAGS, "--path-model", "producer", "--assume-upload-input"],
        )
        need(status["status"] == "flat" and status["runs"] == 2, "hierarchy")
        now = outcome(load(new / "model.smv.map.json"))
        counts["/".join(prior + now)] += 1
    save(
        out / "counts.json",
        {"compiler": pairs.sha(b), "inputs": locked["inputs"], "profiles": counts},
    )


if __name__ == "__main__":
    run(*(Path(s).resolve() for s in sys.argv[1:]))
