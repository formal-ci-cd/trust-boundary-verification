"""Only the pre-registered stress panel. Reconstruct the exact bundle before reducing."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from panel338 import KEYS, V, encode, read, records, require, sha
from scale316 import dump
from scale316 import run as compile_cmd

sys.path[:0] = [str(V / "v337"), str(V / "v328")]
from barrier328 import BARRIER, FILE, _helpers, _slice, single
from bound337 import compile_check, load_inputs, load_outputs
from test328 import run

PIN = "4ea328e8b35081cfbd9a646eecd85c0bf93719b51c6bd01b5f00ef50fb9e74f6"
STAMP = [
    "490a1491b484718862da4b82ee1d3188f654c393591c9418fcc573a0376a0997",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]
FAULTS = {
    "cancel": "assumption",
    "unfixed": "assumption",
    "skip": "helper controls",
    "cross": "helper controls",
    "duplicate": "isolated helper",
    "shared": "core jobs",
    "missing": "helper file",
}
LABELS = [
    "no_pr_artifact_boundary",
    "no_pr_object_available",
    "no_pr_object_restored",
] + ["no_boundary_outcome_" + a + s for a in ("saved", "sent") for s in KEYS]


def boundary(m, cfg):
    require(
        cfg.get("operation_outcome") is True
        and cfg.get("disable_cancel_input") is True
        and cfg.get("require_artifact_selection") is True
        and cfg.get("cache_inventory_complete") is True,
        "assumption",
    )
    require(
        cfg["trace_pr_placement"] == "boundary"
        and cfg["classify_completions"]
        and cfg["trace_run_pair"] == [0, 1]
        and m["disable_cancel_input"]
        and m["require_artifact_selection"]
        and m["primary_property"] == "no_pr_artifact_boundary",
        "policy",
    )
    ir = m["ir"]
    require(
        [x["code"] for x in ir["diagnostics"]] == ["cache-inventory-closed"],
        "unsupported features",
    )
    source, target = ir["workflows"]
    jobs = ir["jobs"]
    require(
        not source["concurrency"]
        and not target["concurrency"]
        and len(target["jobs"]) == 2,
        "workflows",
    )
    names = set()
    for i in target["jobs"]:
        reader = jobs[i]
        require(len(reader["steps"]) == 1 and not reader["needs"], "reader")
        get = single(reader["steps"][0])
        require(
            get["kind"] == "Download"
            and get.get("authenticated")
            and get["upstream"]
            and "collection" not in get
            and FILE.fullmatch(get["name"]),
            "literal download",
        )
        names.add(get["name"])
    require(len(names) == 1, "one observed name")
    name = next(iter(names))
    core = {o["job"] for o in m["objects"] if o["name"] == name}
    require(len(core) == 2, "core jobs")
    helpers = _helpers(m, source, jobs, name)
    require(
        helpers.isdisjoint(core) and helpers | core == set(source["jobs"]), "partition"
    )
    observed = {o["id"] for o in m["objects"] if o["job"] in core}
    expected = {(o, j, 0) for o in observed for j in target["jobs"]}
    actual = {(t["object"], t["job"], t["step"]) for t in m["object_receipts"]}
    require(
        len(m["object_receipts"]) == len(expected) == 4 and actual == expected,
        "receipt scope",
    )
    return helpers


def original(path, b, y, audit):
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    if not audit:
        path.mkdir()
        for name, v in y.items():
            (path / name).write_bytes(v)
        dump(path / "build.json", compile_cmd(cmd, path, "compile"))
    record = read((path / "build.json").read_bytes())
    require(
        load_inputs(path) == y and record["cmd"] == cmd and record["code"] == 0,
        "direct compilation",
    )
    return load_outputs(path)


def one(root, b, tag, y, r, audit):
    d = root / tag
    if not audit:
        d.mkdir()
    bundle = original(d / "original", b, y, audit)
    model, raw = compile_check(d / "bound", b, STAMP[0], y, r["hashes"], bundle, audit)
    m = read(raw)
    row = {"model": sha(model), "map": sha(raw)}
    try:
        helpers = boundary(m, read(y["settings.json"]))
    except ValueError as e:
        if FAULTS.get(r["refuse"]) != str(e):
            raise
        return {**row, "refused": str(e)}
    require(not r["refuse"], "must refuse " + tag)
    props = {k: m["properties"][k] for k in LABELS}
    require(
        len(set(props.values())) == len(props) == 29
        and props.keys() == r["answers"].keys(),
        "questions",
    )
    full, compact, stats = _slice(m, model.decode(), props, helpers)
    row.update(stats)
    row["positions"] = sorted(helpers)
    row["properties"] = sha(encode(props))
    for mode, probe in [("compact", compact), ("full", full)]:
        m = read(raw)
        if mode == "compact":
            m["variables"][BARRIER] = {"kind": "VAR", "domain": "boolean"}
        obs = run(d / mode, probe, props, r["answers"], m, 43200, audit)
        row[mode] = obs
        if "unknown" in obs or obs["errors"]:
            print(tag, mode, obs.get("unknown", obs.get("errors")), flush=True)
    return row


def design():
    inputs = {}
    cases = {}
    pilot = set()
    seen = set()
    for tag, y, r in records():
        inputs[tag] = y
        cases[tag] = r
        if r["refuse"] or (r["shape"] == "one" and r["class"] not in seen):
            pilot.add(tag)
            seen.add(r["class"])
    require(sha(encode(cases)) == PIN and len(pilot) == 11, "registration")
    return inputs, cases, pilot


def check(out, group):
    _, cases, pilot = design()
    keys = (
        pilot
        if group == "pilot"
        else cases.keys() - pilot
        if group == "rest"
        else cases.keys()
    )
    require(
        out["registry"] == PIN and out["tools"] == STAMP and out["rows"].keys() == keys,
        "coverage",
    )
    different = []
    unknown = []
    n = 0
    for tag, row in out["rows"].items():
        r = cases[tag]
        if r["refuse"]:
            require(
                row["refused"] == FAULTS[r["refuse"]]
                and "compact" not in row
                and "full" not in row,
                "eligibility",
            )
            continue
        require(
            row["before"] > row["after"]
            and row["helpers"] == len(row["positions"]) > 0,
            "counts",
        )
        for m in ("full", "compact"):
            obs = row[m]
            if "unknown" in obs:
                unknown.append([tag, m, obs["unknown"]])
                continue
            require(
                obs["exit"] == 0
                and not obs["timeout"]
                and obs["answers"].keys() == r["answers"].keys(),
                "complete",
            )
            bad = [k for k in LABELS if obs["answers"][k] != r["answers"][k]]
            require(sorted(bad) == sorted(obs["errors"]), "labels")
            n += len(LABELS)
            if bad:
                different.append([tag, m, bad])
    print(
        group,
        len(keys),
        "answers",
        n,
        "different",
        len(different),
        "unknown",
        len(unknown),
        flush=True,
    )
    require(not different and not unknown, (different[:2], unknown[:2]))


def main(d, b, group, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def stamp():
        return [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

    require(stamp() == STAMP and group in ("pilot", "rest"), "tool")
    inputs, cases, pilot = design()
    if not audit:
        d.mkdir()
    if group == "rest":
        check(read((d.parent / "pilot/results.json").read_bytes()), "pilot")
    rows = {}
    with ThreadPoolExecutor(4) as pool:
        tasks = {
            pool.submit(one, d, b, k, inputs[k], r, audit): k
            for k, r in cases.items()
            if (k in pilot) == (group == "pilot")
        }
        for job in as_completed(tasks):
            k = tasks[job]
            rec = job.result()
            rows[k] = rec
            dest = d / k / "record.json"
            if not audit:
                dump(dest, rec)
            require(read(dest.read_bytes()) == rec, k)
            if len(rows) % 10 == 0:
                print(group, len(rows), flush=True)
    require(stamp() == STAMP, "tool changed")
    out = {"registry": PIN, "tools": STAMP, "rows": rows}
    if not audit:
        dump(d / "results.json", out)
    require(out == read((d / "results.json").read_bytes()), "recount")
    check(out, group)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(read(Path(__file__).with_name("results.json").read_bytes()), "combined")
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
