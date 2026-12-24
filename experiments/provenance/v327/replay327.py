"""Verify the public JSON summaries against both the independent labels and prior CTL probes."""

import resource
import shutil
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v322"))
from both322 import LABELS, PHASES, PIN, data, encode, need, read, registry, sha
from check301 import dump, run

NAMES = ("only_yes", "only_no", "branch", "stuck")
ARMS = ("optional", "success")


def expected(s):
    anywhere = dict(zip(NAMES, s["any"], strict=True))
    eligible = s["seen"] and not anywhere["stuck"]
    return {
        "reachable": s["seen"],
        "anywhere": anywhere,
        "on_entry": dict(zip(NAMES, s["entry"], strict=True)),
        "yes_required_on_completion": s["all_y"] if eligible else None,
        "no_required_on_completion": not (anywhere["only_yes"] or anywhere["branch"])
        if eligible
        else None,
        "may_lose_completion": s["trap"],
        "may_run_forever": s["stall"],
    }


def one(d, b, prior, audit, task):
    arm, k, raw, r = task
    files = raw.copy()
    hashes = r["hashes"].copy()
    if arm == "success":
        cfg = read(raw["settings.json"])
        cfg["assume_overwrite_delete"] = True
        files["settings.json"] = encode(cfg)
        hashes["settings.json"] = r["success_config"]
    need({n: sha(body) for n, body in files.items()} == hashes, k)
    cm = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    chk = [
        str(b),
        "verify",
        "pair.smv",
        "--dynamic-reordering",
        "--timeout",
        "90",
        "--log",
        "check.log",
    ]
    path = d / (arm + "-" + k + ".zip")
    if not audit:
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            w = Path(tmp)
            for n, x in files.items():
                (w / n).write_bytes(x)
            c = run(cm, w, "compile")
            need(c["code"] == 0, k)
            dump(w / "commands.json", [c, run(chk, w, "verify")])
            with ZipFile(path, "x", ZIP_DEFLATED, compresslevel=1) as z:
                for p in w.iterdir():
                    z.write(p, p.name)
    with ZipFile(path) as z:
        need(
            not z.testzip()
            and len(z.namelist()) == len(set(z.namelist()))
            and all(z.read(n) == x for n, x in files.items()),
            k,
        )
        c, q = read(z.read("commands.json"))
        need(c["code"] == 0 and c["cmd"] == cm and q["cmd"] == chk, k)
        if q["code"]:
            return [arm, k, "unknown", q["code"]]
        m = read(z.read("pair.smv.map.json"))
        res = read(z.read("verify.log"))
        need(
            res["status"] == "completed-with-unknown-coverage"
            and res["initial_states_nonempty"]
            and res["ctl_initial_states_nonempty"]
            and [item["code"] for item in m["ir"]["diagnostics"]]
            == ["cache-inventory-closed"]
            and b"No deadlock state exists" in z.read("check.log"),
            k,
        )
        values = {p["expression"]: p["value"] for p in res["properties"]}
        phases = {
            f"boundary_outcome_{v}": expected(r[arm]["boundary"][phase])
            for phase, v in PHASES.items()
        }
        tag = (
            "ok"
            if encode(res.get("completions")) == encode(phases)
            else "summary-difference"
        )
        for (who, phase, suffix), bit in zip(
            LABELS, prior[k][ARMS.index(arm)][0], strict=True
        ):
            if who == "boundary":
                formula = m["properties"][
                    "no_boundary_outcome_" + PHASES[phase] + suffix
                ]
                if values[formula] is not (bit == "0"):
                    tag = "ctl-difference"
        return [
            arm,
            k,
            tag,
            sha(z.read("pair.smv")),
            sha(encode(res.get("completions"))),
            sha(z.read("check.log")),
        ]


def summary(rows, ref):
    need(
        sorted((a, k) for a, k, *_ in rows)
        == sorted((a, k) for a in ARMS for k in ref),
        "ids",
    )
    counts = Counter((a, tag) for a, k, tag, *_ in rows)
    print(counts)
    return counts == {(a, "ok"): len(ref) for a in ARMS}


def check(paths, d, b, pilot, audit):
    def stamp():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    tools = stamp()
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(8) as pool:
        rows = list(
            pool.map(
                partial(one, d, b, paths, audit),
                [(a, k, raw, r) for k, raw, r in data() if k in paths for a in ARMS],
            )
        )
    need(stamp() == tools and len(list(d.glob("*.zip"))) == len(rows), "tools")
    out = {"tools": tools, "pin": PIN, "rows": rows}
    if not audit:
        dump(d / "results.json", out)
    need(read((d / "results.json").read_bytes()) == out, "archive")
    if not summary(rows, paths):
        raise ValueError("incomplete or different")


if __name__ == "__main__":
    old = read((V / "v322/results.json").read_bytes())
    ref = registry()
    need(
        sha(encode(ref)) == old["pin"] == PIN
        and not old["score"]["unknown"]
        and not old["score"]["wrong"],
        "registered",
    )
    prior = {k: t for k, *t in old["rows"]}
    need(prior.keys() == ref.keys(), "IDs")
    if len(sys.argv) == 1:
        record = read(Path(__file__).with_name("summary.json").read_bytes())
        need(
            record["pin"] == PIN
            and record["tools"][1] == old["tools"][1]
            and record["total"] == len(prior) * 2,
            "metadata",
        )
        for a in ARMS:
            need(record["correct"][a] == len(prior), a)
            need(
                sha(
                    encode(
                        {
                            k: {
                                v: expected(r[a]["boundary"][phase])
                                for phase, v in PHASES.items()
                            }
                            for k, r in ref.items()
                        }
                    )
                )
                == record["expected"][a],
                "expected",
            )
        print(record["correct"])
    elif sys.argv[1] == "--pack":
        p = Path(sys.argv[2])
        r = read(p.read_bytes())
        need(r["pin"] == PIN and summary(r["rows"], prior), "source")
        codes = {}
        for arm in ARMS:
            sample = {
                k: {
                    f"boundary_outcome_{v}": expected(x[arm]["boundary"][phase])
                    for phase, v in PHASES.items()
                }
                for k, x in ref.items()
            }
            need(
                {k: h for a, k, t, m, h, l in r["rows"] if a == arm}
                == {k: sha(encode(x)) for k, x in sample.items()},
                arm,
            )
            codes[arm] = sha(
                encode(
                    {
                        k: {
                            v: expected(x[arm]["boundary"][phase])
                            for phase, v in PHASES.items()
                        }
                        for k, x in ref.items()
                    }
                )
            )
        result = {
            "pin": PIN,
            "tools": r["tools"],
            "total": len(r["rows"]),
            "raw": sha(p.read_bytes()),
            "correct": {a: len(prior) for a in ARMS},
            "expected": codes,
        }
        dest = Path(__file__).with_name("summary.json")
        if not dest.exists():
            dump(dest, result)
        need(read(dest.read_bytes()) == result, "archive")
    else:
        pilot = "--pilot" in sys.argv
        if pilot:
            prior = {k: prior[k] for k in sorted(prior)[::61]}
        check(
            prior,
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            pilot,
            "--audit" in sys.argv,
        )
