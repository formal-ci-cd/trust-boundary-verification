"""Record answers for existing generation-receipt pairs only. Empty lists denote missing atoms."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cases344 import cases, encode, registry, sha

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v187"))
from evaluate import dump, need, parse, read, run

PIN = "9e7843da6a7b0d1e49555401630a8f4cfe501936864f2f7eee7e3a12b49fdbbc"
KNOWN = "490a1491b484718862da4b82ee1d3188f654c393591c9418fcc573a0376a0997"
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"


def trial(root, b, k, files, audit):
    d = root / k
    if not audit:
        d.mkdir()
        for n, v in files.items():
            (d / n).write_bytes(v)
    need(all((d / n).read_bytes() == v for n, v in files.items()), k)

    def invoke(cmd, stem):
        p = d / (stem + ".json")
        if not audit:
            dump(p, run(cmd, d, stem))
        obs = read(p.read_bytes())
        need(obs["cmd"] == cmd and type(obs["code"]) is int, stem)
        return obs["code"], (d / (stem + ".log")).read_bytes()

    args = ["--composite-sources", "actions.json"] if "actions.json" in files else []
    code, log = invoke(
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            *args,
            "--output",
            "pair.smv",
        ],
        "compile",
    )
    if code:
        need(
            not (d / "pair.smv").exists() and code > 0 and b"panicked" not in log,
            "failed conversion",
        )
        reason = log.decode().strip()
        need("/home/" not in reason and len(reason) < 520, "nonlocal")
        return {"rejection": reason}
    raw = (d / "pair.smv").read_bytes()
    mapping = (d / "pair.smv.map.json").read_bytes()
    m = read(mapping)
    result = {
        "model": sha(raw),
        "map": sha(mapping),
        "diagnostics": [e["code"] for e in m["ir"]["diagnostics"]],
        "jobs": len(m["ir"]["jobs"]),
        "objects": len(m["objects"]),
    }
    objects = {o["id"]: o for o in m["objects"]}
    links = sorted(
        (objects[t["object"]]["step"], t["received"] + "_pr_restored")
        for t in m.get("object_receipts", [])
    )
    result["sites"] = [i for i, _ in links]
    if not links:
        return result
    props = {"s" + str(i): "AG !" + name for i, name in links}
    need(len(props) == len(links), "binding")
    core, sep, _ = raw.partition(b"CTLSPEC NAME ")
    need(sep and all(name in m["variables"] for _, name in links), "status")
    probe = (
        core
        + b"CTLSPEC FALSE;\n"
        + "".join("CTLSPEC " + v + ";\n" for v in props.values()).encode()
    )
    path = d / "observe.smv"
    if not audit:
        path.write_bytes(probe)
    need(path.read_bytes() == probe, k)
    code, out = invoke(["NuSMV", "-ctt", "-dcx", "observe.smv"], "check")
    need(code == 0, k)
    vals, _ = parse(out.decode(), {"properties": props})
    result.update(
        probe=sha(probe), log=sha(out), receipt=[vals["s" + str(i)] for i, _ in links]
    )
    return result


def check(out, mode):
    ref = registry()
    need(
        sha(encode(ref)) == out["pin"] == PIN
        and out["solver"] == SOLVER
        and out["rows"].keys() == ref.keys(),
        "inventory",
    )
    if mode == "before":
        need(out["binary"] == KNOWN, "initial")
    if mode == "after":
        need(out["binary"] != KNOWN, "revised")
    for k, r in out["rows"].items():
        if k == "sync-composite":
            need("呼出しid" in r.get("rejection", ""), k)
        elif ref[k]["sequential"]:
            need(r.get("receipt") == [True, False], k)
        elif mode == "after":
            need("unsupported-step-scheduling" in r.get("rejection", ""), k)
    print(mode, "reject", sum("rejection" in v for v in out["rows"].values()))
    if mode == "before":
        for k, r in out["rows"].items():
            print(k, r.get("rejection", r.get("receipt")), r.get("diagnostics"))


def main(d, b, mode, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def stamps():
        return [sha(v.read_bytes()) for v in [b, Path(shutil.which("NuSMV"))]]

    tools = stamps()
    need(
        sha(encode(registry())) == PIN
        and tools[1] == SOLVER
        and mode in ("before", "after"),
        "registered",
    )
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(2) as pool:
        jobs = {k: pool.submit(trial, d, b, k, y, audit) for k, y, _ in cases()}
        rows = {k: t.result() for k, t in jobs.items()}
    out = {"pin": PIN, "binary": tools[0], "solver": tools[1], "rows": rows}
    need(stamps() == tools, "versions")
    if not audit:
        dump(d / "results.json", out)
    need(read((d / "results.json").read_bytes()) == out, "replay")
    check(out, mode)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        a, b = [
            read(Path(__file__).with_name(x + ".json").read_bytes())
            for x in ("before", "after")
        ]
        check(a, "before")
        check(b, "after")
        old = read(Path(__file__).with_name("initial18.json").read_bytes())
        subset = {k: r for k, r in registry().items() if "bare-composite" not in k}
        need(
            len(subset) == 18
            and sha(encode(subset)) == old["pin"]
            and {k: a["rows"][k] for k in subset} == old["rows"],
            "initial controls",
        )
        for k, r in registry().items():
            if k == "off":
                prior = a["rows"][k].copy()
                prior.pop("map")
                prior["diagnostics"].remove("step-key")
                updated = b["rows"][k].copy()
                updated.pop("map")
                need(prior == updated, k)
            elif r["sequential"]:
                need(a["rows"][k] == b["rows"][k], k)
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3],
            "--audit" in sys.argv,
        )
