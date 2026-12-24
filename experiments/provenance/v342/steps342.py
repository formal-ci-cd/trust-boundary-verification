"""Check the complete projected alphabet, transitions and stalling on the original SMV."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v340"))
from trial340 import (
    FIRST,
    STAMP,
    check,
    digest,
    dump,
    inputs,
    probe,
    read,
    registry,
    require,
    run,
)

# A, C, D, success-receipt history, failure-receipt history, E. B depends on the permissions.
LABELS = (
    "000000",
    "110000",
    "111000",
    "100000",
    "100100",
    "100010",
    "100101",
    "100011",
)
NEXT = [[1], [2], [3], [4, 5, 6, 7], [6], [7], [], []]
SUFFIX = ["boundary_outcome_saved", "boundary_outcome_sent"]


def labels(k, obs):
    require(k[-2:] in ("01", "10"), "privileges")
    s, f = obs
    names = [
        "pr_object_available",
        *SUFFIX,
        s,
        f,
        "boundary_outcome_end",
        "pr_artifact_boundary",
    ]
    form = {}
    for i, t in enumerate(LABELS):
        b = t[3 if k[-2:] == "10" else 4]
        form[f"v342_p{i}"] = " & ".join(
            ("" if val == "1" else "!") + n for val, n in zip(t + b, names, strict=True)
        )
    form["v342_outside"] = "!(" + " | ".join(form) + ")"
    props = {"start_label": "v342_p0", "outside": "AG !v342_outside"}
    for i, adj in enumerate(NEXT):
        a = f"v342_p{i}"
        form[f"v342_d{i}"] = "!" + a
        form[f"v342_o{i}"] = "!(" + " | ".join(f"v342_p{j}" for j in [i, *adj]) + ")"
        props[f"blocked{i}"] = f"AG !({a} & AX v342_d{i})"
        props[f"unlisted{i}"] = f"AG !({a} & EX v342_o{i})"
        for j in adj:
            props[f"edge{i}_{j}"] = f"AG !({a} & EX v342_p{j})"
    suffix = (
        "DEFINE\n"
        + "".join(f"  {k} := {v};\n" for k, v in form.items())
        + "CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {v};\n" for v in props.values())
    )
    return suffix.encode(), props, {t: t.startswith("edge") for t in props}


def references():
    reg = registry()
    prior = read((V / "v340/results.json").read_bytes())
    check(prior, reg)
    selected = {
        k: v
        for k, v in prior["rows"].items()
        if all(
            v["observation"]["answers"]["no_boundary_outcome_saved_" + t]
            for t in ("yes", "no")
        )
    }
    require(len(selected) == 16 and FIRST <= selected.keys(), "population")
    return selected


def test(base, d, k, record, audit):
    src = base / ("first" if k in FIRST else "remaining") / k / "source"
    y = inputs(tuple(map(int, k)))
    require(all((src / n).read_bytes() == b for n, b in y.items()), "input")
    raw = (src / "pair.smv").read_bytes()
    data = (src / "pair.smv.map.json").read_bytes()
    require(digest(raw) == record["model"] and digest(data) == record["map"], k)
    m = read(data)
    original, _ = probe(m, raw, registry()[k]["expected"])
    require(digest(original) == record["observation"]["model"], k)
    recv = {
        m["ir"]["jobs"][r["job"]]["id"]: r["received"] + "_pr_restored"
        for r in m["object_receipts"]
    }
    suffix, props, want = labels(k, (recv["onsuccess"], recv["onfailure"]))
    require(b"v342_" not in raw, "label scope")
    model = raw.partition(b"CTLSPEC NAME ")[0] + suffix
    return {
        "original": digest(raw),
        "suffix": digest(suffix),
        "history": recv,
        "obs": run(d / k, model, props, want, m, 43200, audit),
    }


def verify(out, refs):
    require(
        out["solver"] == STAMP[1] and out["rows"].keys() == refs.keys(), "population"
    )
    branches = {}
    for k, r in out["rows"].items():
        h = r["history"]
        suffix, _, want = labels(k, (h["onsuccess"], h["onfailure"]))
        v = r["obs"]
        require(
            r["original"] == refs[k]["model"] and r["suffix"] == digest(suffix),
            "identity",
        )
        require(
            len(want) == 27
            and "unknown" not in v
            and not v["errors"]
            and v["exit"] == 0
            and not v["timeout"]
            and v["answers"] == {n: int(x) for n, x in want.items()}
            and all(type(x) is int for x in v["answers"].values()),
            k,
        )
        branch = refs[k]["observation"]["answers"][
            "no_boundary_outcome_saved_entry_branch"
        ]
        branches.setdefault(k[-2:], []).append(branch)
    for key in ("01", "10"):
        require(sorted(branches[key]) == [0] * 2 + [1] * 6, "classes")
    print("projected tests", 27 * len(refs), "all matched")


def main(base, d, audit, unpacked):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = references()
    solver = Path(shutil.which("NuSMV"))
    require(digest(solver.read_bytes()) == STAMP[1], "solver")
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(3) as pool:
        work = {k: pool.submit(test, base, d, k, r, audit) for k, r in ref.items()}
        out = {"solver": STAMP[1], "rows": {k: j.result() for k, j in work.items()}}
    require(digest(solver.read_bytes()) == STAMP[1], "solver")
    if unpacked:
        require(audit, "read only")
        verify(out, ref)
        return
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "archive")
    verify(out, ref)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        verify(
            read(Path(__file__).with_name("results.json").read_bytes()), references()
        )
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
            "--unpacked" in sys.argv,
        )
