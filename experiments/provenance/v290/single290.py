"""Check selected CLI questions on previously timed-out, fully synthetic models."""

import resource
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v276"))
from run276 import PIN, design, dump, frozen, read, require, sha

LIMIT = 8400
TARGETS = {"no_denied_artifact_restored": 1, "no_denied_outcome_saved_branch": 5}


def one(root, base, b, k, r, name, audit, static_domain, limit=None):
    if limit is None:
        limit = 4920 if static_domain else LIMIT
    path = base / k
    d = root / (k + "-" + name)
    m = path / "pair.smv"
    mapping = path / "pair.smv.map.json"
    h = sha(m.read_bytes())
    raw = mapping.read_bytes()
    expected = read(raw)["properties"][name]
    require(h == r["model"] and len(r["grouped"]["answers"]) == 9, k)
    args = [
        str(b),
        "verify",
        str(m),
        "--ctl-decision",
        name,
        "--ctl-forward",
        *(["--ctl-static-domain"] if static_domain else []),
        "--timeout",
        str(limit),
        "--log",
        "solver.log",
    ]
    if not audit:
        d.mkdir()
        t = time.monotonic()
        p = subprocess.run(
            args,
            cwd=d,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=limit + 120,
        )
        (d / "response.json").write_bytes(p.stdout)
        (d / "err.log").write_bytes(p.stderr)
        dump(
            d / "call.json",
            {
                "args": args,
                "exit": p.returncode,
                "ms": round((time.monotonic() - t) * 1000, 2),
                "stdout": sha(p.stdout),
                "stderr": sha(p.stderr),
            },
        )
    call = read((d / "call.json").read_bytes())
    answer = (d / "response.json").read_bytes()
    require(
        call["args"] == args
        and call["stdout"] == sha(answer)
        and call["stderr"] == sha((d / "err.log").read_bytes())
        and sha(m.read_bytes()) == h,
        k,
    )
    out = {
        "model": h,
        "map": sha(raw),
        "ms": call["ms"],
        "response": call["stdout"],
        "exit": call["exit"],
    }
    if not answer:
        return {**out, "unknown": "no-response"}
    data = read(answer)
    require(
        data["property"] == name
        and data["expression"] == expected
        and data["model_sha256"] == h
        and data["map_sha256"] == sha(raw)
        and data["ctl_forward"] is True
        and data.get("ctl_static_domain", False) is static_domain,
        k,
    )
    out.update(
        domain=data["domain_seconds"],
        query=data["query_seconds"],
        log=sha((d / "solver.log").read_bytes()),
    )
    if not data["status"].startswith("completed-") or call["exit"] != 0:
        return {**out, "unknown": data["status"]}
    require(
        data["initial_states_nonempty"]
        and data["ctl_initial_states_nonempty"]
        and data["total"]
        and type(data["formula_value"]) is bool,
        k,
    )
    return {**out, "reachable": not data["formula_value"]}


def main(root, base, b, audit, pilot, static_domain=False):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    panel = design()
    prior = read((V / "v276/results.json").read_bytes())
    require(
        prior["pin"] == PIN == sha(frozen(panel))
        and prior["rows"].keys() == panel.keys(),
        "registry",
    )
    solver = Path(shutil.which("NuSMV"))
    meta = {"binary": sha(b.read_bytes()), "solver": sha(solver.read_bytes())}
    require(meta["solver"] == prior["meta"]["solver"], "solver")
    keys = [
        k for k, v in prior["rows"].items() if v["dynamic"].get("unknown") == "timeout"
    ]
    require(len(keys) == 8, "selection")
    if pilot:
        keys = ["01-wide-K", "01-wide-R"]
    if not audit:
        root.mkdir()
    rows = {k: {} for k in keys}
    with ThreadPoolExecutor(16) as pool:
        jobs = {
            pool.submit(
                one, root, base, b, k, prior["rows"][k], q, audit, static_domain
            ): (k, q)
            for k in keys
            for q in TARGETS
        }
        for job in as_completed(jobs):
            k, q = jobs[job]
            t = rows[k][q] = job.result()
            print(k, q, t.get("unknown", t.get("reachable")), t["ms"], flush=True)
    require(
        meta == {"binary": sha(b.read_bytes()), "solver": sha(solver.read_bytes())},
        "tools",
    )
    out = {"meta": meta, "rows": rows}
    p = root / "results.json"
    if not audit:
        dump(p, out)
    require(read(p.read_bytes()) == out, "archive")
    unknown = []
    for k in keys:
        for q, i in TARGETS.items():
            r = rows[k][q]
            if "unknown" in r:
                unknown.append((k, q, r["unknown"]))
            else:
                require(
                    r["reachable"]
                    == panel[k]["expected"][i]
                    == prior["rows"][k]["grouped"]["answers"][i],
                    (k, q),
                )
    print("unknown", unknown)
    if pilot:
        require(not unknown, "pilot")


if __name__ == "__main__":
    main(
        *(Path(x).resolve() for x in sys.argv[1:4]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
        "--static-domain" in sys.argv,
    )
