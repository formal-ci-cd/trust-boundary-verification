"""Run offline YAML controls via the public CLI; retain non-evaluable inputs separately."""

import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v165"), str(V / "v297")]
from panel import dump, inputs, load_index, need, read, sha
from panel297 import SYMBOLS, records

TARGET = "no_pr_artifact_boundary"


def panels(root, small):
    if small:
        for k, v in records().items():
            files = {n: (root / k / n).read_bytes() for n in v["sha"]}
            need({n: sha(data) for n, data in files.items()} == v["sha"], k)
            yield k, files, [], v["status"], v["expected"], "controls"
    else:
        idx = load_index(root)
        oracle = read((root / "author.json").read_bytes())
        need(
            sha(json.dumps(oracle, sort_keys=True, separators=(",", ":")).encode())
            == read((V / "v163/summary.json").read_bytes())["expectations"]
            and idx.keys() == oracle.keys(),
            "labels",
        )
        for k, v in idx.items():
            files = inputs(root, k, v)
            need(read(files["settings.json"])["send_write_tokens"] is False, k)
            flags = ["--trace-run-pair", "0:1", "--trace-pr-placement", "boundary"]
            if v["no_cancel"]:
                flags.append("--disable-cancel-input")
            if v["family"] == "cache":
                yield k, files, flags, "outside", None, "cache"
            else:
                e = oracle[k]["label"]
                yield (
                    k,
                    files,
                    flags,
                    "ok",
                    [e["p2"], e["write"], e["write"]],
                    "reorder" if v["control"] else "primary",
                )


def one(item, out, b, audit, small):
    k, files, flags, expected, answers, group = item
    commands = {
        "build": [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            *flags,
            "--output",
            "pair.smv",
        ]
    }
    for mode, opts in [
        ("all", ["--dynamic-reordering"]),
        ("stages", ["--safety-only", "bdd-stages"]),
        ("single", ["--ctl-decision", TARGET, "--ctl-static-domain", "--ctl-forward"]),
    ]:
        if small or mode != "single":
            commands[mode] = [
                str(b),
                "verify",
                "pair.smv",
                "--log",
                mode + ".log",
                "--timeout",
                "120",
                *opts,
            ]
    p = out / (k + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            d = Path(tmp)
            for n, v in files.items():
                (d / n).write_bytes(v)
            calls = {}
            for tag, cmd in commands.items():
                call = subprocess.run(
                    cmd,
                    cwd=d,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=155,
                    check=False,
                )
                (d / (tag + ".out")).write_bytes(call.stdout)
                (d / (tag + ".err")).write_bytes(call.stderr)
                calls[tag] = [cmd, call.returncode]
                if tag == "build" and call.returncode:
                    break
            dump(d / "calls.json", calls)
            with zipfile.ZipFile(
                p, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1
            ) as z:
                for x in d.iterdir():
                    z.write(x, x.name)
    with zipfile.ZipFile(p) as z:
        need(
            not z.testzip()
            and len(z.namelist()) == len(set(z.namelist()))
            and all(z.read(n) == v for n, v in files.items()),
            k,
        )
        calls = read(z.read("calls.json"))
        need(all(c[0] == commands[t] for t, c in calls.items()), k)
        result = {"group": group, "expected": expected, "sha": sha(p.read_bytes())}
        if calls["build"][1]:
            err = z.read("build.err").decode()
            status = (
                "unresolved"
                if "artifact-repository" in err
                else "no-candidate"
                if "no-object-candidate" in err
                else "rejected"
            )
            if status == "no-candidate" and group == "cache":
                status = "outside"
            if (
                status == "no-candidate"
                and small
                and b"actions/cache" in files["source.yml"]
                and b"upload-artifact" not in files["source.yml"]
            ):
                status = "outside"
            return {
                **result,
                "status": status,
                "matches": status == expected,
                "err": err[:160],
            }
        need(calls.keys() == commands.keys(), k)
        m = read(z.read("pair.smv.map.json"))
        need(
            m["primary_property"] == TARGET
            and m["properties"][TARGET] == "AG !pr_artifact_boundary",
            k,
        )
        statuses = {t: read(z.read(t + ".out")) for t in commands if t != "build"}
        allctl = statuses["all"]
        diag = sorted({x["code"] for x in m["ir"]["diagnostics"]})
        result.update(model=sha(z.read("pair.smv")), diagnostics=diag)
        if not allctl["status"].startswith("completed-"):
            state = "empty" if allctl["status"] == "empty-initial-domain" else "unknown"
            return {
                **result,
                "status": state,
                "matches": state == expected,
                "verdict": allctl["status"],
            }
        need(
            allctl["initial_states_nonempty"]
            and allctl["ctl_initial_states_nonempty"]
            and b"No deadlock state exists" in z.read("all.log"),
            k,
        )
        vals = []
        for name in SYMBOLS:
            [v] = [
                r["value"]
                for r in allctl["properties"]
                if r["expression"] == m["properties"]["no_" + name]
            ]
            need(type(v) is bool, k)
            vals.append(not v)
        stage = statuses["stages"]
        need(
            stage["status"] == "completed-safety-only"
            and stage["property"] == TARGET
            and stage["property_value"] is (not vals[-1])
            and stage["pr_stages"]
            == {
                t: "reachable" if x else "unreachable"
                for t, x in zip(SYMBOLS, vals, strict=True)
            },
            (k, stage),
        )
        if small:
            q = statuses["single"]
            need(
                q["status"].startswith("completed-")
                and q["formula_value"] is not vals[-1]
                and type(q["formula_value"]) is bool
                and q["property"] == TARGET
                and q["total"]
                and q["initial_states_nonempty"]
                and q["ctl_initial_states_nonempty"],
                k,
            )
        status = "partial" if "artifact-repository" in diag else "ok"
        return {
            **result,
            "status": status,
            "values": vals,
            "matches": status == expected
            and (answers is None or (vals if small else vals[2:]) == answers),
        }


def main(root, out, b, small, audit):
    data = list(panels(root, small))
    if not audit:
        out.mkdir()

    def tools():
        return [sha(t.read_bytes()) for t in [b, Path(shutil.which("NuSMV"))]]

    stamp = tools()
    with ThreadPoolExecutor(10) as pool:
        rows = {
            item[0]: v
            for item, v in zip(
                data,
                pool.map(lambda p: one(p, out, b, audit, small), data),
                strict=True,
            )
        }
    need(
        tools() == stamp
        and rows.keys() == {p.stem for p in out.glob("*.zip")}
        and len(rows) == (31 if small else 1000),
        "inventory",
    )
    rec = {"tools": stamp, "rows": rows}
    if not audit:
        dump(out / "results.json", rec)
    need(read((out / "results.json").read_bytes()) == rec, "repeat")
    print(Counter((v["group"], v["status"], v["matches"]) for v in rows.values()))
    print([k for k, r in rows.items() if not r["matches"]][:6])


if __name__ == "__main__":
    main(
        *(Path(v).resolve() for v in sys.argv[1:4]),
        "--small" in sys.argv,
        "--audit" in sys.argv,
    )
