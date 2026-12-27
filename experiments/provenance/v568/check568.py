"""Check every prefix and successor of the observed traces with NuSMV."""

import re
import shutil
import sys
from pathlib import Path

from chain568 import TAGS, D, V, chain, encode, logs, need, read_file, sites

sys.path[:0] = [str(V / "v554")]
from check554 import atom, sha, state_formula, verify

CASES = {"base": "late", "failure": "early", "overwrite": "retained", "read": "hidden"}


def spec(states, change=""):
    seq = [s.copy() for _, s in states]
    events = [event for event, s in states]
    extra = ""
    if change == "late":
        seq[events.index("Receive note success")]["pr_artifact_boundary"] = False
    elif change == "early":
        i = events.index("Receive post success")
        for key in seq[i]:
            if key.startswith("object_receipt_1"):
                seq[i - 1][key] = seq[i][key]
    elif change == "retained":
        deleted = seq[events.index("delete previous")]
        deleted["object_0"] = deleted["pr_object_available"] = True
    elif change == "hidden":
        extra = """
VAR hold : boolean;
ASSIGN
  init(hold) := FALSE;
  next(hold) := case pc_j0 = waiting & actor = 1 : {TRUE,FALSE}; TRUE : hold; esac;
TRANS hold & pc_j0 = s0 -> actor != 1
"""
    else:
        need(change in ("", "two_paths"), "control")
    n = len(seq)
    need(seq[0] == states[0][1] and seq[-1] == states[-1][1], "endpoints")
    edges = {i: [i + 1] if i + 1 < n else [] for i in range(n)}
    if change == "two_paths":
        i = events.index("delete previous") - 1
        kept = dict(seq[i], artifact_pending_j0_s3=True)
        failed = dict(
            seq[i],
            pc_j0="failed",
            had_failure_j0=True,
            outcome_j0_s3="failure",
            conclusion_j0_s3="failure",
        )
        seq.extend([kept, failed, dict(failed, pc_j1="skipped")])
        edges[i].append(n)
        edges.update({n: [n + 1], n + 1: [n + 2], n + 2: []})
    need(len({encode(s) for s in seq}) == len(seq), "projection")
    names = [f"pos{i}" for i in range(len(seq))]
    defs = {
        key: state_formula(
            [
                (k, atom(v) if k.startswith(("conclusion_", "outcome_")) else v)
                for k, v in state.items()
            ]
        )
        for key, state in zip(names, seq, strict=True)
    }
    defs["covered"] = " | ".join(names)
    defs["finished"] = (
        "(pc_j0 in {done,failed,skipped,cancelled} & pc_j1 in {done,failed,skipped,cancelled})"
    )
    q = {
        "nonempty": "FALSE",
        "initial": "pos0",
        "cover": "AG covered",
        "end": f"AG (finished -> {names[-1]})",
        "can_finish": "AG (EF finished)",
        "must_finish": "AF finished",
    }
    if change == "two_paths":
        q["end"] = f"AG (finished -> ({names[n - 1]} | {names[-1]}))"
    exact = names[n - 1]
    for key in reversed(names[: n - 1]):
        exact = f"({key} & EX {exact})"
    q["sequence"] = exact
    for i, key in enumerate(names):
        defs[f"next{i}"] = " | ".join([key] + [names[j] for j in edges[i]])
        q[f"seen{i}"] = f"EF {key}"
        q[f"allowed{i}"] = f"AG ({key} -> AX next{i})"
        q[f"idle{i}"] = f"AG ({key} -> EX {key})"
        for j in edges[i]:
            q[f"advance{i}_{j}"] = f"AG ({key} -> EX {names[j]})"
    text = (
        extra
        + "\nDEFINE\n"
        + "".join(f"  {k} := {v};\n" for k, v in defs.items())
        + "".join(f"CTLSPEC NAME check_{k} := {x};\n" for k, x in q.items())
    )
    return text.encode(), q


def cases(tag):
    yield "observed", ""
    if tag in CASES:
        yield "observed", CASES[tag]
    if tag == "overwrite":
        yield "delete_free", ""
        yield "delete_free", "two_paths"


def bindings(tag, doc):
    _, _, put, _, routes = sites(tag)
    slots = {i: f"object_{k}" for k, i in enumerate(put)}
    need(
        [(o["id"], o["name"], o["job"], o["step"]) for o in doc["objects"]]
        == [(slots[i], name, 0, i) for i, name in put.items()],
        tag + " slots",
    )
    need(
        [
            (o["object"], o["received"], o["untrusted"], o["job"], o["step"])
            for o in doc["object_receipts"]
        ]
        == [
            (slots[i], f"object_receipt_{k}", f"object_receipt_{k}_untrusted", 1, j)
            for k, (i, j) in enumerate(routes)
        ],
        tag + " receipts",
    )


def audit(result, hosted):
    observed = read_file(V / "v564/observed.json")["rows"]
    pins = read_file(V / "v564" / ("records.json" if hosted else "portable.json"))
    need(re.fullmatch("[0-9a-f]{64}", result["solver"]), "solver digest")
    names = set()
    counts = [0, 0, 0]
    for tag in TAGS:
        states = chain(tag, observed[tag])
        counts[0] += len(states)
        for mode, change in cases(tag):
            name = tag + "-" + (change or mode)
            names.add(name)
            row = result["cases"][name]
            extra, q = spec(states, change)
            counts[1 if not change and mode == "observed" else 2] += len(q)
            failed = {"nonempty", "must_finish"}
            if change in ("late", "retained", "early"):
                i = 8 if change == "early" else 4
                failed.update(
                    {
                        "cover",
                        "sequence",
                        f"seen{i + 1}",
                        f"advance{i}_{i + 1}",
                        f"allowed{i}",
                    }
                )
            elif change == "hidden":
                failed.update({"advance1_2", "can_finish"})
            elif mode == "delete_free" and not change:
                failed.update({"cover", "end", "allowed4"})
            need(
                failed <= q.keys()
                and encode(row["answers"]) == encode({k: k not in failed for k in q}),
                name,
            )
            need(
                sha(extra) == row["formulas"]
                and row["model"] == pins["rows"][mode][tag]["model"],
                name + " hash",
            )
            need(re.fullmatch("[0-9a-f]{64}", row["probe"]), name + " probe")
    need(
        names == result["cases"].keys() and counts == [90, 432, 272],
        "cohort or query count",
    )
    return {n: r["answers"] for n, r in result["cases"].items()}


def run(base, out, original=None):
    obs = read_file(V / "v564/observed.json")
    if original:
        logs(original, obs)
    ref = read_file(V / "v564" / ("records.json" if original else "portable.json"))
    out.mkdir()
    solver = Path(shutil.which("NuSMV"))
    result = {"solver": sha(solver.read_bytes()), "cases": {}}
    for tag in TAGS:
        states = chain(tag, obs["rows"][tag])
        for mode, change in cases(tag):
            src = base / (tag + "-" + mode)
            name = tag + "-" + (change or mode)
            raw = (src / "pair.smv").read_bytes()
            bindings(tag, read_file(src / "pair.smv.map.json"))
            pin = ref["rows"][mode][tag]
            need(
                sha(raw) == pin["model"]
                and all(
                    sha((src / n).read_bytes()) == h for n, h in pin["inputs"].items()
                ),
                "pinned inputs",
            )
            folder = out / name
            folder.mkdir()
            extra, q = spec(states, change)
            probe, answers = verify(solver, folder, raw, extra, "trajectory")
            need(
                set(q.values()) == set(answers) and len(q) == len(answers),
                "one answer per formula",
            )
            values = {k: answers[v] for k, v in q.items()}
            result["cases"][name] = {
                "model": sha(raw),
                "probe": probe,
                "formulas": sha(extra),
                "answers": values,
            }
    audit(result, bool(original))
    (out / "result.json").write_bytes(encode(result))
    path = D / ("result.json" if original else "portable.json")
    if path.exists():
        need(encode(read_file(path)["cases"]) == encode(result["cases"]), "replay")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        need(
            audit(read_file(D / "result.json"), True)
            == audit(read_file(D / "portable.json"), False),
            "paired answers",
        )
    else:
        need(len(sys.argv) in (3, 4), "MODELS NEW_DIR [RAW_RECORDS_DIR]")
        run(*(Path(x).resolve() for x in sys.argv[1:]))
    print("v568: 12 trajectories, 90 positions, 432 CTL answers + 272 controls")
