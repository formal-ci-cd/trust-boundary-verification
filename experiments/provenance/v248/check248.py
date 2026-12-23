"""Check denial bindings and three public CLI paths on an offline registry."""

import re
import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v247"))
from recount247 import bits, data
from routes247 import (
    COLS,
    PIN,
    PUBLIC,
    bind,
    build_cmd,
    dump,
    encode,
    material,
    parse,
    read,
    registry,
    require,
    run,
    sha,
)
from trace165 import witness

DENIED = [
    name.replace("pr_object_", "denied_artifact_").replace(
        "pr_outcome_", "denied_outcome_"
    )
    for name in PUBLIC
]


def checks(b):
    base = [str(b), "verify", "pair.smv", "--timeout", "100"]
    return {
        "compile": build_cmd(b),
        "normal": base + ["--dynamic-reordering", "--log", "normal.txt"],
        "safety": base + ["--safety-only", "bdd-stages", "--log", "safety.txt"],
        "focus": base
        + ["--ctl-decision", DENIED[6], "--ctl-forward", "--log", "focus.txt"],
    }


def examine(z, q, old, idx):
    raw = z.read("pair.smv")
    meta = z.read("pair.smv.map.json")
    m = read(meta)
    require(
        m["primary_property"] == DENIED[1]
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "primary or diagnostics",
    )
    original = b"".join(
        s
        for s in raw.splitlines(keepends=True)
        if not s.startswith((b"  denied_", b"CTLSPEC NAME no_denied_"))
    )
    require(sha(original) == old[0], "changed transitions")
    binding = m["run_pair"]["denied_artifact_route"]
    o, r, h, w = bind(m, q)
    require(
        binding
        == {
            "rule": q,
            "object": o,
            "received": r,
            "history": h,
            "source": f"source.yml:jobs.{q['from_job']}.steps[{q['from_step']}]",
            "receiver": f"reader.yml:jobs.{q['to_job']}.steps[{q['to_step']}]",
        },
        "route",
    )
    report = read(z.read("normal.log"))
    require(
        report["status"] == "completed-with-unknown-coverage"
        and report["initial_states_nonempty"]
        and report["ctl_initial_states_nonempty"]
        and report["exit_code"] == 0,
        "domain",
    )
    full = z.read("normal.txt").decode()
    require(
        re.findall(r"^-- invariant (.+?)\s+is (true|false)\s*$", full, re.MULTILINE)
        == [("FALSE", "false")],
        "initial",
    )
    answers, blocks = parse(full, m)
    values = {v["expression"]: v["value"] for v in report["properties"]}
    require(
        len(values) == len(report["properties"]) == len(answers)
        and all(
            values[m["properties"][name]] is (not v) for name, v in answers.items()
        ),
        "report",
    )
    require([answers[name] for name in PUBLIC] == list(old[1].values()), "unscoped")
    a = [answers[name] for name in DENIED]
    require(a[2] == (a[1] and w), "write")
    hit = None
    if a[1]:
        [hit] = witness(
            blocks[DENIED[1]], m, "path_" + q["to_job"] + "_" + q["from_job"]
        )
        require(hit[1] == o, "witness")
    fast = read(z.read("safety.log"))
    require(
        fast["status"] == "completed-safety-only"
        and fast["property"] == DENIED[1]
        and fast["property_value"] is (not a[1])
        and fast["initial_states_nonempty"]
        and not fast["totality_checked"],
        "staged",
    )
    symbols = ["pr_placement_context", *[s.removeprefix("no_") for s in DENIED[:3]]]
    require(
        fast["pr_stages"]
        == {
            n: "reachable" if v else "unreachable"
            for n, v in zip(symbols, [True, *a[:3]], strict=True)
        },
        "stage values",
    )
    stage_log = z.read("safety.txt").decode()
    results = re.findall(
        r"-- invariant (.+?)\s+is (true|false)\s*$", stage_log, re.MULTILINE
    )
    require(
        results
        == [
            ("!" + n, str(not v).lower())
            for n, v in zip(
                ["tbv_initial_probe", *symbols], [True, True, *a[:3]], strict=True
            )
        ],
        "raw bdd",
    )
    one = read(z.read("focus.log"))
    want = m["properties"][DENIED[6]]
    require(
        one["property"] == DENIED[6]
        and one["formula_value"] is (not a[6])
        and one["ctl_forward"]
        and one["status"] == "completed-with-unknown-coverage"
        and one["initial_states_nonempty"]
        and one["ctl_initial_states_nonempty"]
        and one["total"]
        and one["model_sha256"] == sha(raw)
        and one["map_sha256"] == sha(meta)
        and one["expression"] == want,
        "single",
    )
    log = z.read("focus.txt").decode()
    require(
        sorted(
            re.findall(
                r"^-- specification (.+?)\s+is (true|false)\s*$", log, re.MULTILINE
            )
        )
        == sorted([("FALSE", "false")] * 2 + [(want, str(not a[6]).lower())]),
        "raw single",
    )
    return {
        "answer": bits(a),
        "witness": hit,
        "different": sorted(
            n for n, x, y in zip(COLS, a, old[2][idx].values(), strict=True) if x != y
        ),
    }


def one(d, b, k, files, idx, q, old, audit):
    cfg = read(files["settings.json"])
    cfg["denied_artifact_route"] = q
    files = {**files, "settings.json": encode(cfg)}
    path = d / f"{k}-{idx}.zip"
    cmds = checks(b)
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            wd = Path(tmp)
            for name, v in files.items():
                (wd / name).write_bytes(v)
            runs = {}
            for tag, cmd in cmds.items():
                runs[tag] = run(cmd, wd, tag)
                if runs[tag]["code"] != 0:
                    break
            dump(wd / "runs.json", runs)
            with zipfile.ZipFile(
                path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for f in sorted(wd.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(path) as z:
        require(
            len(set(z.namelist())) == len(z.namelist())
            and not z.testzip()
            and all(z.read(n) == v for n, v in files.items()),
            "archive",
        )
        calls = read(z.read("runs.json"))
        result = {
            "archive": sha(path.read_bytes()),
            "ms": {t: r["ms"] for t, r in calls.items()},
        }
        try:
            require(
                {t: r["cmd"] for t, r in calls.items()} == cmds
                and all(r["code"] == 0 for r in calls.values()),
                "execution",
            )
            result.update(examine(z, q, old, idx))
        except (KeyError, ValueError) as e:
            result["unknown"] = str(e)
    return result


def main(d, b, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    meta, ref = data()
    require(sha(encode(registry())) == PIN, "design")
    tasks = [
        (k, f, i, q) for k, f, routes in material() for i, (q, a) in enumerate(routes)
    ]
    require(len(tasks) == 1646, "size")
    if pilot:
        tasks = [tasks[i] for i in [0, 1, 34, 88, 500, 769, 888, 900, 1011, 1310, 1645]]
    if not audit:
        d.mkdir()
    solver = Path(shutil.which("NuSMV"))

    def stamp():
        return {"solver": sha(solver.read_bytes()), "binary": sha(b.read_bytes())}

    sig = stamp()
    require(sig["solver"] == meta["solver"], "solver")

    def work(task):
        k, f, i, q = task
        return one(d, b.resolve(), k, f, i, q, ref[k], audit)

    rows = {}
    with ThreadPoolExecutor(12) as pool:
        for (k, _, i, _), v in zip(tasks, pool.map(work, tasks), strict=True):
            rows[f"{k}-{i}"] = v
            if len(rows) % 100 == 0:
                print(len(rows), flush=True)
    require(
        {p.stem for p in d.glob("*.zip")} == rows.keys() and sig == stamp(), "identity"
    )
    out = {"meta": sig, "rows": rows, "registry": PIN}
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "raw")
    missing = [(k, r["unknown"]) for k, r in rows.items() if "unknown" in r]
    mismatches = [k for k, r in rows.items() if r.get("different")]
    print(
        "routes",
        len(rows),
        "unknown",
        len(missing),
        missing[:2],
        "differences",
        len(mismatches),
        mismatches[:2],
        flush=True,
    )
    if pilot:
        require(not missing, "pilot")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
