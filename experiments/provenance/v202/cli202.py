"""End-to-end checks with both initial probes and all original CTL queries."""

import json
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v187"), str(V / "v189")]
from evaluate import digest, dump, evaluate, need, panel, read
from scaling189 import design, inputs, named, sha


def samples(long):
    if not long:
        yield from panel()
    else:
        for k, r in design([0, 12, 24, 48]).items():
            if "both" in k:
                yield k, inputs(*r["args"]), None, None, None


def trial(d, b, row, audit, limit):
    k, files, target, g, exp = row
    z = d / (k + ".zip")
    cli = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "generations",
        "--output",
        "pair.smv",
    ]

    def verify(name):
        return [
            str(b),
            "verify",
            "pair.smv",
            "--dynamic-reordering",
            "--timeout",
            str(limit),
            "--log",
            name + ".log",
        ] + (["--no-forward"] if name == "df" else [])

    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            w = Path(tmp)
            for n, data in files.items():
                (w / n).write_bytes(data)

            def call(cmd, stem):
                return {
                    "cmd": cmd,
                    **named.run_process(cmd, w, w / (stem + ".out"), limit=limit + 90),
                }

            rc = {"compile": call(cli, "compile")}
            if not rc["compile"]["exit"]:
                p = w / "pair.smv"
                p.rename(w / "raw.smv")
                p.write_bytes(
                    (w / "raw.smv").read_bytes() + b"\nTRANS cancel_job = 0\n"
                )
                for key in (
                    ["df", "original"] if int(sha(p)[0], 16) % 2 else ["original", "df"]
                ):
                    rc[key] = call(verify(key), key)
            dump(w / "rc.json", rc)
            with zipfile.ZipFile(
                z, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1
            ) as arc:
                for f in w.iterdir():
                    arc.write(f, f.name)
    out = {"hash": sha(z)}
    with zipfile.ZipFile(z) as arc:
        rc = read(arc.read("rc.json"))
        for name, data in files.items():
            need(arc.read(name) == data, "input")
        for name, r in rc.items():
            need(
                r["cmd"] == (cli if name == "compile" else verify(name))
                and r["log"] == digest(arc.read(name + ".out")),
                "command",
            )
        if rc["compile"]["exit"]:
            need("no-object-candidate" in arc.read("compile.out").decode(), "compiler")
            return {**out, "unknown": "unlinked"}
        m = read(arc.read("pair.smv.map.json"))
        need(
            arc.read("pair.smv") == arc.read("raw.smv") + b"\nTRANS cancel_job = 0\n",
            "premise",
        )
        answers = {}
        for mode in ["original", "df"]:
            info = rc[mode]
            raw = arc.read(mode + ".out").decode()
            body = arc.read(mode + ".log").decode()
            cmd, _, _ = body.partition("\n")
            need(("-df " in cmd) == (mode == "df") and "-ctt " in cmd, "options")
            obs = {"ms": info["elapsed_ms"], "cli_rss": info["rss_bytes"]}
            out[mode] = obs
            if info["timeout"]:
                obs["status"] = "outer-timeout"
                continue
            source = raw.split("\nエラー:")[0].lstrip()
            status, _ = json.JSONDecoder().raw_decode(source)
            obs["status"] = status["status"]
            if info["exit"] or not status["status"].startswith("completed-"):
                continue
            need(
                status["initial_states_nonempty"]
                and status["ctl_initial_states_nonempty"]
                and "No deadlock state exists" in body,
                "domain",
            )
            trace, _, saved = body.rpartition("--- verification summary ---")
            need(read(saved) == status, "json")
            values = {r["expression"]: r["value"] for r in status["properties"]}
            need(
                len(values) == len(status["properties"]) == len(m["properties"])
                and values.keys() == set(m["properties"].values()),
                "match",
            )
            answers[mode] = values
            obs.update(count=len(values), witnesses=len(status["witnesses"]))
            if target:
                a, e = evaluate(m, target, g, trace)
                obs["matched"] = a == exp
                obs["validated"] = len(e["evidence"])
        if len(answers) == 2:
            out["identical"] = answers["df"] == answers["original"]
        return out


def main(d, b, audit, long):
    limit = 300 if long else 60
    if not audit:
        d.mkdir()
    cases = list(samples(long))
    with ThreadPoolExecutor(2 if long else 4) as pool:
        rows = dict(
            zip(
                [k for k, *_ in cases],
                pool.map(lambda it: trial(d, b, it, audit, limit), cases),
                strict=True,
            )
        )
    summary = {
        "n": len(rows),
        "binary": sha(b),
        "limit": limit,
        "same": sum(v.get("identical", False) for v in rows.values()),
        "different": sum(
            v.get("identical") is False for v in rows.values() if "identical" in v
        ),
    }
    for mode in ["original", "df"]:
        seq = [v[mode] for v in rows.values() if mode in v]
        summary[mode] = {
            "status": Counter(v["status"] for v in seq),
            "count": sum(v.get("count", 0) for v in seq),
            "traces": sum(v.get("validated", 0) for v in seq),
            "matched": sum(v.get("matched", False) for v in seq),
        }
    for fn, x in [("rows", rows), ("summary", summary)]:
        p = d / (fn + ".json")
        if not audit:
            dump(p, x)
        need(read(p.read_bytes()) == x, "recount")
    print(summary)


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        "--audit" in sys.argv,
        "--lengths" in sys.argv,
    )
