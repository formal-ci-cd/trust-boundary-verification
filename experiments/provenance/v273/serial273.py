"""Ask the public rule questions on every labelled generation, then one joint CTL."""

import resource
import shutil
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from reference273 import V, design, frozen, inputs, require, sha

sys.path.insert(0, str(V / "v248"))
from check248 import DENIED, dump, parse, read, run

PIN = "d3478ebda613422785b164037b0fe462778c4aa91b01ebe3ca2321228b7ed536"
EXTRA = "!(EF (denied_outcome_saved & EF denied_outcome_yes) & EF (denied_outcome_saved & EF denied_outcome_no))"


def instrument(blob, m, rule):
    require(
        m["require_artifact_selection"]
        and m["disable_cancel_input"]
        and m["primary_property"] == DENIED[1],
        "contract",
    )
    require(
        [e["code"] for e in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "coverage",
    )
    bound = m["run_pair"]["denied_artifact_route"]
    [o] = [v for v in m["objects"] if v["id"] == bound["object"]]
    [r] = [v for v in m["object_receipts"] if v["received"] == bound["received"]]
    require(
        rule == bound["rule"]
        and (o["job"], o["step"], o["name"], r["job"], r["step"], r["object"])
        == (0, rule["from_step"], "sample", 1, 0, o["id"]),
        "binding",
    )
    head, sep, tail = blob.partition(b"CTLSPEC NAME ")
    require(sep and all(s.startswith(sep) for s in (sep + tail).splitlines()), "body")
    props = {name: m["properties"][name] for name in DENIED}
    props["same_initial"] = EXTRA
    probe = (
        head
        + b"CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {p};\n" for p in props.values()).encode()
    )
    core = b"".join(
        s for s in head.splitlines(keepends=True) if not s.startswith(b"  denied_")
    )
    return probe, props, sha(core)


def trial(d, b, key, record, i, audit):
    y = inputs(key, record)
    n = len(record["expected"])
    rule = {
        "name": "sample",
        "from_job": "build",
        "from_step": n + i,
        "to_job": "inspect",
        "to_step": 0,
    }
    cfg = read(y["settings.json"])
    cfg.update(
        trace_run_pair=[0, 1],
        trace_pr_placement="outcomes",
        disable_cancel_input=True,
        denied_artifact_route=rule,
    )
    y["settings.json"] = frozen(cfg)
    compile_cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    ctl = ["NuSMV", "-ctt", "-dynamic", "-dcx", "probe.smv"]
    archive = d / f"{key}-{i}.zip"
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            work = Path(tmp)
            for name, blob in y.items():
                (work / name).write_bytes(blob)
            a = run(compile_cmd, work, "build")
            require(a["code"] == 0, (key, i, (work / "build.log").read_text()[:150]))
            p, _, _ = instrument(
                (work / "pair.smv").read_bytes(),
                read((work / "pair.smv.map.json").read_bytes()),
                rule,
            )
            (work / "probe.smv").write_bytes(p)
            dump(work / "calls.json", [a, run(ctl, work, "raw")])
            with zipfile.ZipFile(
                archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as z:
                for f in sorted(work.iterdir()):
                    z.write(f, f.name)
    with zipfile.ZipFile(archive) as z:
        require(
            len(z.namelist()) == len(set(z.namelist()))
            and not z.testzip()
            and all(z.read(k) == v for k, v in y.items()),
            "files",
        )
        a, c = read(z.read("calls.json"))
        require(
            a["cmd"] == compile_cmd and a["code"] == 0 and c["cmd"] == ctl, "commands"
        )
        m = read(z.read("pair.smv.map.json"))
        model = z.read("pair.smv")
        p, props, core = instrument(model, m, rule)
        require(p == z.read("probe.smv"), "probe")
        raw = z.read("raw.log")
    result = {
        "model": sha(model),
        "probe": sha(p),
        "core": core,
        "log": sha(raw),
        "ms": c["ms"],
    }
    try:
        require(c["code"] == 0, "exit " + str(c["code"]))
        answers, _ = parse(raw.decode(), {"properties": props})
        result["observed"] = "".join(str(int(answers[t])) for t in props)
    except (KeyError, ValueError) as e:
        result["unknown"] = str(e)
    return result


def main(d, b, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = design()
    require(sha(frozen(ref)) == PIN, "plan")
    if pilot:
        ref = {
            k: ref[k]
            for k in [
                "SS-all-0",
                "KA-failure-1",
                "TAR-success-1",
                "ACK-all-0",
                "TKT-failure-0",
            ]
        }
    if not audit:
        d.mkdir()

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    meta = stamp()
    tasks = [(k, i) for k, r in ref.items() for i in range(len(r["expected"]))]
    rows = {k: [] for k in ref}

    def work(t):
        k, i = t
        return trial(d, b, k, ref[k], i, audit)

    with ThreadPoolExecutor(6) as pool:
        for idx, ((k, i), v) in enumerate(
            zip(tasks, pool.map(work, tasks), strict=True), 1
        ):
            require(len(rows[k]) == i, k)
            rows[k].append(v)
            if idx % 250 == 0:
                print(idx, flush=True)
    require(
        stamp() == meta
        and {p.stem for p in d.glob("*.zip")} == {f"{k}-{i}" for k, i in tasks},
        "inventory",
    )
    out = {"pin": PIN, "meta": meta, "rows": rows}
    if not audit:
        dump(d / "results.json", out)
    require(out == read((d / "results.json").read_bytes()), "measurements")
    unknown = []
    delta = []
    for k, rs in rows.items():
        require(len({r["core"] for r in rs}) == 1, k)
        for i, r in enumerate(rs):
            if "unknown" in r:
                unknown.append((k, i, r["unknown"]))
            elif r["observed"] != "".join(str(int(v)) for v in ref[k]["expected"][i]):
                delta.append((k, i, r["observed"]))
    print(
        len(tasks),
        "unknown",
        len(unknown),
        unknown[:3],
        "different",
        len(delta),
        delta[:3],
        flush=True,
    )
    if pilot:
        require(not unknown and not delta, "pilot")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
