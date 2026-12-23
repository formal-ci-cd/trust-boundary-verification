"""Check the 13 predeclared properties on a model with one distinguished rule."""

import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from threshold import design, encode, files, require, sha

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v248"), str(V / "v6")]
from check248 import DENIED, dump, parse, read, run
from study import run_process

PIN = "562c12e6fb7cbab7ab25d8640ffa73b3b0b4d775004cdeb3dd37eeb259044f8b"
LIMIT = 3000


def prepare(path, b, spec, audit):
    y = files(*spec["args"])
    require({n: sha(v) for n, v in y.items()} == spec["sha"], "design")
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
        for name, data in y.items():
            (path / name).write_bytes(data)
        dump(path / "compile.json", run(cmd, path, "compile"))
    status = read((path / "compile.json").read_bytes())
    require(
        all((path / n).read_bytes() == v for n, v in y.items())
        and status["cmd"] == cmd
        and status["code"] == 0,
        "compile",
    )
    raw = (path / "pair.smv").read_text()
    m = read((path / "pair.smv.map.json").read_bytes())
    n, k, split = spec["args"]
    require(
        m.get("split_artifact_overwrite", False) is split
        and m["require_artifact_selection"]
        and m["disable_cancel_input"]
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "premises",
    )
    q = m["run_pair"]["denied_artifact_route"]
    [o] = [obj for obj in m["objects"] if obj["id"] == q["object"]]
    [rc] = [r for r in m["object_receipts"] if r["received"] == q["received"]]
    require(
        q["rule"] == read(y["settings.json"])["denied_artifact_route"]
        and len(m["objects"]) == len(m["object_receipts"]) == n + k
        and (o["step"], rc["step"], rc["object"]) == (1, 0, o["id"])
        and m["ir"]["jobs"][o["job"]]["run"] == 0
        and m["ir"]["jobs"][o["job"]]["id"] == "n0"
        and m["ir"]["jobs"][rc["job"]]["run"] == 1
        and m["ir"]["jobs"][rc["job"]]["id"] == "report",
        "rule",
    )
    require(
        sum(s.startswith("artifact_pending_j") for s in m["variables"])
        == (k if split else 0),
        "pending",
    )
    head, sep, tail = raw.partition("CTLSPEC NAME ")
    require(sep and all(s.startswith(sep) for s in (sep + tail).splitlines()), "specs")
    props = {name: m["properties"][name] for name in DENIED}
    require(
        all(f"CTLSPEC NAME {t} := {p};" in raw for t, p in props.items()), "formulas"
    )
    probe = (
        head + "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {v};\n" for v in props.values())
    )
    loc = path / "probe.smv"
    if not audit:
        loc.write_text(probe)
    require(loc.read_text() == probe, "probe")
    return {"model": sha(raw.encode()), "probe": sha(probe.encode())}, m, props


def case(
    path, b, spec, end, audit, no_forward=False, setup_order=None, limit_seconds=LIMIT
):
    identity, m, props = prepare(path, b, spec, audit)
    loc = path / "probe.smv"
    args = ["NuSMV", "-ctt", "-dynamic", "-dcx", loc.name]
    cap = limit_seconds
    if no_forward:
        args.insert(-1, "-df")
        cap = 420
    log = path / "answer.log"
    info = path / "run.json"
    if setup_order:
        flags, cap = setup_order(path, m, audit)
        args = ["NuSMV", "-ctt", "-dcx", *flags, loc.name]
    if not audit:
        limit = min(cap, int(end - time.time() - 60))
        if limit <= 0:
            dump(info, {"args": args, "limit": 0, "reason": "deadline"})
        else:
            dump(
                info,
                {
                    "args": args,
                    "limit": limit,
                    **run_process(args, path, log, limit=limit),
                },
            )
    r = read(info.read_bytes())
    require(sha(loc.read_bytes()) == identity["probe"], "changed probe")
    if r == {"args": args, "limit": 0, "reason": "deadline"}:
        require(not log.exists(), "unexpected answer for unstarted query")
        return {**identity, "unknown": "not-started"}
    require(
        r["args"] == args
        and 0 < r["limit"] <= cap
        and r["log"] == sha(log.read_bytes()),
        "provenance",
    )
    obs = {
        **identity,
        "log": r["log"],
        "ms": r["elapsed_ms"],
        "limit": r["limit"],
        "rss": r["rss_bytes"],
    }
    if r["timeout"] or r["exit"]:
        obs["unknown"] = "timeout" if r["timeout"] else "execution"
        return obs
    try:
        answers, _ = parse(log.read_text(), {"properties": props})
        obs["answers"] = {
            name: answers[t] for name, t in zip(spec["expected"], DENIED, strict=True)
        }
    except (ValueError, KeyError) as e:
        obs["unknown"] = str(e)
    return obs


def score(d, ref):
    require(d["pin"] == PIN and ref.keys() == d["rows"].keys(), "inventory")
    unknown = [k for k, r in d["rows"].items() if "unknown" in r]
    delta = [
        k
        for k, r in d["rows"].items()
        if "answers" in r and r["answers"] != ref[k]["expected"]
    ]
    print("models", len(ref), "unknown", unknown, "different", delta)
    for tag in ("atomic", "split"):
        complete = [
            r["answers"]
            for k, r in d["rows"].items()
            if k.endswith(tag) and "answers" in r
        ]
        print(
            tag,
            len(complete),
            {
                key: sum(x[key] for x in complete)
                for key in ("restore", "c_branch", "d_branch")
            },
        )
    return not delta and not unknown


def main(out, b, end, pilot, audit, no_forward, small_first=False):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = design()
    require(sha(encode(ref)) == PIN, "pin")
    if pilot:
        ref = design(4)
    if not audit:
        out.mkdir()

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    meta = stamp()
    rows = {}
    with ThreadPoolExecutor(16) as pool:
        pending = {
            pool.submit(case, out / k, b, ref[k], end, audit, no_forward): k
            for k in (ref if no_forward or small_first else reversed(ref))
        }
        for task in as_completed(pending):
            k = pending[task]
            r = rows[k] = task.result()
            if not audit:
                print(k, r.get("ms"), r.get("unknown", "ok"), flush=True)
    d = {"meta": meta, "pin": PIN, "rows": rows}
    if no_forward:
        d["no_forward"] = True
    if not audit:
        dump(out / "results.json", d)
    require(
        meta == stamp() and read((out / "results.json").read_bytes()) == d, "repeat"
    )
    ok = score(d, ref)
    if pilot:
        require(ok, "pilot")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        score(read(Path(__file__).with_name("results.json").read_bytes()), design())
    else:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]).resolve(),
            int(sys.argv[3]),
            "--pilot" in sys.argv,
            "--audit" in sys.argv,
            "--no-forward" in sys.argv,
            "--small-first" in sys.argv,
        )
