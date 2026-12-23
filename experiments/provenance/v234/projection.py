"""Bound all terminating projected words, then check joint reachability."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path

from timing234 import V, design, encode, files, require, sha

sys.path.insert(0, str(V / "v187"))
from evaluate import parse, read, run
from panel import dump

PIN = "3809d2bbaf95f1407824fbbe71433cb62bba781fad934769ac252530eed0674b"


def instrument(raw, m, w):
    head, sep, suffix = raw.partition("CTLSPEC NAME ")
    require(
        sep and all(l.startswith(sep) for l in (sep + suffix).splitlines()), "footer"
    )
    require(
        head.count("TRANS cancel_job = 0\n") == 1
        and "artifact_delete_" not in head
        and m["require_artifact_selection"],
        "scope",
    )
    require(
        [d["code"] for d in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    jobs = m["ir"]["jobs"]
    require(len(jobs) == 4, "jobs")
    [j] = [i for i, r in enumerate(jobs) if r["run"] == 1 and r["id"] == "receive"]
    [target] = [o for o in m["objects"] if o["name"] == "bundle"]
    [rec] = m["object_receipts"]
    require(
        rec["object"] == target["id"]
        and rec["job"] == j
        and rec["step"] == 0
        and jobs[target["job"]]["id"] == "author0",
        "site",
    )
    labels = [
        f"!pr_object_available & pc_j{j} = waiting & !pr_object_restored",
        "pr_outcome_saved & !pr_outcome_sent & !pr_object_restored",
        "pr_outcome_sent & !pr_object_restored",
        f"pc_j{j} = s0 & pr_object_available & !pr_object_restored",
        "pr_outcome_yes & pr_object_available",
        "pr_outcome_no & pr_object_available",
    ]
    props = {
        name: expr
        for name, expr in m["properties"].items()
        if name.startswith("no_pr_outcome_")
        or name in ("no_pr_object_restored", "no_pr_object_restored_contents_write")
    }
    require(len(props) == 12, "outcomes")
    defs = {f"obs{i}": v for i, v in enumerate(labels)}
    defs["uncovered"] = "!(" + " | ".join(defs) + ")"
    defs["overlap"] = " | ".join(
        f"(obs{i} & obs{j})" for i, j in combinations(range(6), 2)
    )
    defs["rights_wrong"] = (
        "!(pr_object_restored_contents_write <-> "
        + ("pr_object_restored" if w else "FALSE")
        + ")"
    )
    # The initial property is positive, unlike the other (negative) probes.
    props["bad_initial"] = "obs0"
    for bad in ["uncovered", "overlap", "rights_wrong"]:
        props[bad] = "AG !" + bad
    for i, succ in enumerate([[1], [2], [3, 5], [4], [], []]):
        defs[f"outside{i}"] = "!(" + " | ".join(f"obs{j}" for j in [i, *succ]) + ")"
        props[f"bad_edge{i}"] = f"AG !(obs{i} & EX outside{i})"
        props[f"reach{i}"] = f"AG !obs{i}"
    core = head + "DEFINE\n" + "".join(f"  {k} := ({v});\n" for k, v in defs.items())
    return (
        core + "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {v};\n" for v in props.values())
    ).encode(), props


def interpretation(values):
    expected = {
        "bad_initial",
        "uncovered",
        "overlap",
        "rights_wrong",
        "no_pr_object_restored",
        "no_pr_object_restored_contents_write",
    }
    expected.update(
        f"{prefix}{i}" for i in range(6) for prefix in ("reach", "bad_edge")
    )
    expected.update(
        f"no_pr_outcome_{at}{suffix}"
        for at in ("saved", "sent")
        for suffix in ("", "_yes", "_no", "_branch", "_stuck")
    )
    require(
        values.keys() == expected and all(type(v) is bool for v in values.values()),
        "exact answer set",
    )
    bad = [
        k
        for k, v in values.items()
        if v and k.startswith(("bad_", "uncovered", "overlap", "rights_wrong"))
    ]
    require(not bad, ("not a projected subgraph", bad))
    reach = [values[f"reach{i}"] for i in range(6)]
    require(all(reach[:3]) and reach[3] == reach[4] and any(reach[4:]), "words")

    def on(suffix):
        return values["no_pr_outcome_" + suffix]

    for label in ["saved", "sent"]:
        require(
            on(label)
            and not on(label + "_stuck")
            and on(label + "_yes") == reach[4]
            and on(label + "_no") == reach[5],
            "checkpoints",
        )
    require(values["no_pr_object_restored"] == reach[4], "receipt")
    return {
        "yes": reach[4],
        "no": reach[5],
        "write": values["no_pr_object_restored_contents_write"],
        "branch": on("saved_branch"),
        "later": on("sent_branch"),
    }


def one(d, b, k, r, audit):
    y = files(r["args"], r["late"])
    require({n: sha(v) for n, v in y.items()} == r["sha"], "inputs")
    comp = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "outcomes",
        "--disable-cancel-input",
        "--output",
        "pair.smv",
    ]
    cmd = ["NuSMV", "-ctt", "-dynamic", "-dcx", "probe.smv"]
    dest = d / (k + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            for n, v in y.items():
                (wd / n).write_bytes(v)
            a = run(comp, wd, "compile")
            require(a["code"] == 0, "compile")
            probe, _ = instrument(
                (wd / "pair.smv").read_text(),
                read((wd / "pair.smv.map.json").read_bytes()),
                r["args"][-1],
            )
            (wd / "probe.smv").write_bytes(probe)
            dump(wd / "runs.json", [a, run(cmd, wd, "check")])
            with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(dest) as z:
        require(
            len(set(z.namelist())) == len(z.namelist())
            and all(z.read(n) == v for n, v in y.items()),
            "evidence",
        )
        a, call = read(z.read("runs.json"))
        require(a["cmd"] == comp and a["code"] == 0 and call["cmd"] == cmd, "commands")
        model = z.read("pair.smv")
        probe, spec = instrument(
            model.decode(), read(z.read("pair.smv.map.json")), r["args"][-1]
        )
        require(probe == z.read("probe.smv"), "transition probe")
        log = z.read("check.log")
    result = {"smv": sha(model), "probe": sha(probe), "log": sha(log), "ms": call["ms"]}
    try:
        require(call["code"] == 0, "solver")
        values, _ = parse(log.decode(), {"properties": spec})
        result["values"] = values
        result["observed"] = interpretation(values)
    except (ValueError, KeyError) as err:
        result["unconfirmed"] = str(err)
    return result


def main(d, b, audit):
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    table = design()
    require(sha(encode(table)) == PIN, "design")
    solver = Path(shutil.which("NuSMV"))
    versions = lambda: {
        "binary": sha(b.read_bytes()),
        "solver": sha(solver.read_bytes()),
    }
    meta = versions()
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(4) as pool:
        out = dict(
            zip(
                table,
                pool.map(lambda k: one(d, b.resolve(), k, table[k], audit), table),
                strict=True,
            )
        )
    require(
        versions() == meta and {p.stem for p in d.glob("*.zip")} == out.keys(),
        "population",
    )
    payload = {"meta": meta, "rows": out}
    if audit:
        require(payload == read((d / "results.json").read_bytes()), "replay")
    else:
        dump(d / "results.json", payload)
    print(
        "n",
        len(out),
        "unconfirmed",
        sum("unconfirmed" in r for r in out.values()),
        "matched",
        sum(r.get("observed") == table[k]["predicted"] for k, r in out.items()),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--audit" in sys.argv)
