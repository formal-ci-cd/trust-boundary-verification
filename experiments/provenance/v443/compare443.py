"""Offline replication on exactly the two v439 contrasts. Never executes workflow steps."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
ROOT = V.parents[1]
sys.path[:0] = [str(V / "v439"), str(V / "v356")]
from panel439 import PAIRS, args, inputs, panel, sha
from compare356 import NAMES, PACK, TOOLS, ZIZMOR, differences, need, read, scan_one

PIN = "341a0b8583ab56a8c39b8c5f2c384c4c4c485cbd7ed6df92454cbbb2af43c38d"
IMAGE = "debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75"
VERSION = "CodeQL command-line toolchain release 2.27.6."


def save(path, value):
    with path.open("x") as stream:
        print(json.dumps(value, sort_keys=True, indent=2), file=stream)


def registered():
    raw = (V / "v439/panel.json").read_bytes()
    need(__debug__ and sha(raw) == PIN, "v439 panel or Python optimization")
    rows = panel()
    need(rows == read(raw) and len(rows) == 4, "changed input registry")
    return rows


def sources(d, create=False):
    rows = registered()
    base = d / "inputs"
    if create:
        for name in ("inputs", "codeql", "zizmor", "home"):
            (d / name).mkdir()
    expected = set()
    for key, row in rows.items():
        folder = base / row["scanner"] / ".github/workflows"
        expected.update([folder, folder.parent, folder.parent.parent])
        if create:
            folder.mkdir(parents=True)
        files = inputs(*args(key))
        for name in NAMES:
            path = folder / name
            expected.add(path)
            if create:
                with path.open("xb") as f:
                    f.write(files[name])
            need(path.is_file() and not path.is_symlink() and sha(path.read_bytes()) == row["hashes"][name],
                 (key, name, "changed input"))
    need(not base.is_symlink() and set(base.rglob("*")) == expected
         and not any(p.is_symlink() for p in expected), "unexpected input tree")
    return rows


def report(d):
    rows = sources(d)
    z = read((d / "zizmor.json").read_bytes())
    need(z["binary"] == ZIZMOR and z["runs"].keys() == {x["scanner"] for x in rows.values()}, "zizmor")
    need((d / "codeql/version-0.txt").read_text().splitlines()[0] == VERSION, "CodeQL")
    ref = read((V / "v356/scanners.json").read_bytes())["rules"]
    records = {}
    for key, row in rows.items():
        item = {**row, "hashes": {n: row["hashes"][n] for n in NAMES}}
        alerts, rules, hashes = scan_one(d, key, item, z)
        need(rules == ref, (key, "rule inventory"))
        files = inputs(*args(key))
        for suite, group in alerts.items():
            for rule, positions in group:
                need(positions and (rule.startswith("zizmor/") if suite == "zizmor" else rule in ref[suite]), rule)
                for file, start, end in positions:
                    need(file in NAMES and type(start) is type(end) is int
                         and 1 <= start <= end <= len(files[file].splitlines()), "location")
        records[key] = {"alerts": alerts, "sarif_sha256": hashes, "scanner": row["scanner"]}
    totals = {}
    for t in TOOLS:
        groups = [r["alerts"][t] for r in records.values()]
        totals[t] = {"complete": len(groups), "with_alert": sum(map(bool, groups)),
                     "alerts": sum(map(len, groups)), "rules": dict(Counter(a for g in groups for a, _ in g))}
    contrasts = []
    for a, b in PAIRS:
        delta = {t: differences(records[a]["alerts"][t], records[b]["alerts"][t]) for t in TOOLS}
        contrasts.append({"pair": [a, b], "changed": delta,
                          "changed_model_queries": sorted(set(rows[a]["positive"]) ^ set(rows[b]["positive"]))})
    return {"status": "complete", "panel": PIN, "codeql": VERSION, "pack": PACK, "rules": ref,
            "zizmor": ZIZMOR, "records": records, "totals": totals, "contrasts": contrasts,
            "changed_order": ["count", "rule_and_file", "rule_file_and_line_span"]}


def run(d):
    rows = sources(d, True)
    tool = ROOT / ".tools"
    z = tool / "bin/zizmor"
    cli = tool / "codeql"
    home = tool / "codeql-home/.codeql"
    docker = shutil.which("docker")
    sandbox = Path("/usr/bin/sandbox-exec")
    need(docker and sandbox.is_file() and (cli / "codeql").is_file()
         and (home / "packages" / PACK).is_dir() and sha(z.read_bytes()) == ZIZMOR, "offline tools unavailable")
    env = {"PATH": os.environ["PATH"], "HOME": str(Path.home())}
    socket = subprocess.check_output([docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                                     text=True, env=env, timeout=10).strip()
    need(socket.startswith("unix:///") and Path(socket[7:]).is_socket(), "local Docker socket required")
    command = [docker, "-H", socket, "run", "--rm", "--network=none", "--pull=never", "--memory=5g",
               "--cpus=2", "--platform", "linux/arm64", "-e", "PART=0"]
    for path, target in [(cli, "/opt/tools/codeql"), (home, "/opt/tools/codeql-home/.codeql"),
                         (d / "inputs", "/inputs"), (V / "v6/codeql.sh", "/codeql.sh"),
                         (d / "codeql", "/results")]:
        need("," not in str(path), "comma in mount path")
        mode = "" if target == "/results" else ",readonly"
        command.extend(["--mount", f"type=bind,src={path},dst={target}{mode}"])
    # The host scanner sees an empty HOME, no credentials and no network.
    statuses = {}
    for row in rows.values():
        sid = row["scanner"]
        folder = d / "inputs" / sid / ".github/workflows"
        base = d / "zizmor" / sid
        with base.with_suffix(".sarif").open("xb") as out, base.with_suffix(".log").open("xb") as log:
            result = subprocess.run([sandbox, "-p", "(version 1)(allow default)(deny network*)", z,
                                     "--offline", "--no-config", "--no-exit-codes", "--no-progress",
                                     "--persona", "regular", "--format", "sarif", *sorted(folder / n for n in NAMES)],
                                    cwd=d, env={**env, "HOME": str(d / "home")}, timeout=90, stdout=out, stderr=log)
        statuses[sid] = {"status": result.returncode}
        need(result.returncode == 0, (sid, "zizmor failed"))
    save(d / "zizmor.json", {"binary": sha(z.read_bytes()), "runs": statuses})
    sources(d)
    command.extend(["-e", f"FINISH_BY={int(time.time()) + 2400}", IMAGE, "bash", "/codeql.sh"])
    with (d / "container.log").open("xb") as log:
        subprocess.run(command, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=2500, check=True)
    return report(d)


def main(mode, label, *reason):
    need(re.fullmatch("[A-Za-z0-9_-]+", label) and mode in ("run", "check", "unavailable"), "mode or label")
    d = D / ("local-" + label)
    output = d / "result.json"
    if mode == "check":
        result = report(d)
        need(result == read(output.read_bytes()), "archive mismatch")
    else:
        need((mode == "unavailable") == bool(reason), "unavailable requires a reason")
        d.mkdir(mode=0o700)
        result = {"status": "unavailable", "panel": PIN, "reason": " ".join(reason)}
        if mode == "run":
            try:
                result = run(d)
            except (AssertionError, OSError, ValueError, IndexError, TypeError, KeyError, subprocess.SubprocessError) as e:
                result = {"status": "unconfirmed", "panel": PIN, "reason": str(e)}
        save(output, result)
    print(output, result.get("totals", result.get("reason")), flush=True)
    if result["status"] != "complete":
        raise SystemExit(2)
    print(json.dumps(result["contrasts"], indent=2))


if __name__ == "__main__":
    main(*sys.argv[1:])
