"""Join only synthetic, compiler-produced models. Exercise an accidental cross-trial join."""

import resource
import shutil
import sys
from hashlib import sha256
from pathlib import Path

P = Path(__file__).resolve().parent
V = P.parent
sys.path[:0] = [str(V / "v328"), str(V / "v187"), str(V / "v297")]
from barrier328 import project, queries
from evaluate import dump, need, parse, read, run
from panel297 import WRITE, encode, inputs, receiver, sender

TOOLS = [
    "2835fe0fde99ebcdc5dc2914b5829164c12be2fed383c47a1534a2490f8c8279",
    "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f",
]


def files(gate, fixed):
    base = inputs("A01")
    second = sender("helper", "publish", "{contents: read}", name="extra")
    base["source.yml"] += second.replace("        if: true\n", "").encode()
    source = base["reader.yml"].split(b"jobs:\n", 1)[0] + b"jobs:\n"
    base["reader.yml"] = (
        source
        + receiver(
            "review", WRITE, gate=f"github.event.workflow_run.conclusion == '{gate}'"
        ).encode()
    )
    cfg = read(base["settings.json"])
    del cfg["repository_default_write"]
    cfg.update(
        trace_pr_placement="outcomes",
        classify_completions=True,
        denied_artifact_route={
            "from_job": "build",
            "from_step": 1,
            "to_job": "review",
            "to_step": 0,
            "name": "notes",
        },
    )
    if not fixed:
        del cfg["operation_outcome"]
    base["settings.json"] = encode(cfg)
    return base


def digest(raw):
    return sha256(raw).hexdigest()


def control(d, b, gate, fixed, audit):
    if not audit:
        d.mkdir()
    exact = files(gate, fixed)
    given = files(gate, True)

    def bind(n, v):
        p = d / n
        if not audit:
            p.write_bytes(v)
        need(p.read_bytes() == v, n)

    def execute(cmd, tag):
        p = d / (tag + ".json")
        if not audit:
            dump(p, run(cmd, d, tag))
        rec = read(p.read_bytes())
        need(rec["cmd"] == cmd and rec["code"] == 0, tag)
        return (d / (tag + ".log")).read_bytes()

    for n, v in exact.items():
        bind(n, v)
    execute(
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        "compile",
    )
    model = (d / "pair.smv").read_bytes()
    mapping = (d / "pair.smv.map.json").read_bytes()
    m = read(mapping)
    props = queries(m)
    for name in (
        "no_denied_artifact_available",
        "no_denied_artifact_restored_contents_write",
    ):
        props[name] = m["properties"][name]
    need(len(props) == 29, "questions")
    if not fixed:
        try:
            project(m, read(exact["settings.json"]), model, props)
        except ValueError as ex:
            need(str(ex) == "flags", str(ex))
        else:
            raise ValueError("free operation was not rejected")
    full, reduced, stats = project(m, read(given["settings.json"]), model, props)
    need(
        full.partition(b"CTLSPEC ")[0] == model.partition(b"CTLSPEC ")[0],
        "original transition system",
    )
    out = {
        "exact": {k: digest(v) for k, v in exact.items()},
        "supplied_config": digest(given["settings.json"]),
        "model": digest(model),
        "map": digest(mapping),
        "statistics": stats,
    }
    for name, raw in (("full", full), ("reduced", reduced)):
        bind(name + ".smv", raw)
        log = execute(["NuSMV", "-ctt", "-dcx", "-dynamic", name + ".smv"], name)
        result, _ = parse(log.decode(), {"properties": props})
        out[name] = {"bits": result, "probe": digest(raw), "log": digest(log)}
    out["changed"] = [
        p for p in props if out["full"]["bits"][p] != out["reduced"]["bits"][p]
    ]
    print(gate, fixed, out["changed"])
    return out


def main(d, b, audit):
    def tools():
        return [digest(x.read_bytes()) for x in [b, Path(shutil.which("NuSMV"))]]

    need(tools() == TOOLS, "tools")
    if not audit:
        d.mkdir()
    rows = {
        f"{g}-{int(f)}": control(d / f"{g}-{int(f)}", b, g, f, audit)
        for g, f in (("success", True), ("failure", True), ("failure", False))
    }
    need(tools() == TOOLS, "tools")
    p = d / "results.json"
    report = {"tools": TOOLS, "rows": rows}
    if not audit:
        dump(p, report)
    need(read(p.read_bytes()) == report, "replay")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    main(
        Path(sys.argv[1]).resolve(),
        Path(sys.argv[2]).resolve(strict=True),
        "--audit" in sys.argv,
    )
