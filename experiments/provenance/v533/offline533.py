"""Offline analysis of the three inert receiver pairs. Adapted from v443's pinned runner."""

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
V = HERE.parent
ROOT = V.parents[1]
sys.path[:0] = [str(V / "v443"), str(ROOT / "examples/receipt-receiver")]
from compare443 import (
    IMAGE,
    NAMES,
    PACK,
    VERSION,
    ZIZMOR,
    need,
    read,
    save,
    scan_one,
    sha,
)
from run import MODES, fixture

OUT = ROOT / "outputs"


def inputs():
    rows = {}
    for mode in MODES:
        y, meta = fixture("free", mode)
        alt, other = fixture("always", mode)
        need(all(y[n] == alt[n] for n in NAMES), mode)
        hashes = {n: sha(y[n]) for n in NAMES}
        rows[mode] = {
            "hashes": hashes,
            "scanner": sha(b"".join(y[n] for n in NAMES))[:16],
            "models": {"free": meta["inputs"], "always": other["inputs"]},
        }
    need(len({r["scanner"] for r in rows.values()}) == 3, "duplicate pair")
    return rows


def materialize(d, rows, source, create):
    if create:
        d.mkdir(mode=0o700)
        for n in ("inputs", "codeql", "zizmor", "home"):
            (d / n).mkdir()
    root = d / "inputs"
    expected = set()
    for mode, row in rows.items():
        p = root / row["scanner"] / ".github/workflows"
        expected.update([p, p.parent, p.parent.parent])
        if create:
            p.mkdir(parents=True)
            for n in row["hashes"]:
                (p / n).write_bytes(source(mode, n))
        for n in row["hashes"]:
            f = p / n
            expected.add(f)
            need(sha(f.read_bytes()) == row["hashes"][n], (n, mode))
    need(
        not root.is_symlink()
        and set(root.rglob("*")) == expected
        and not any(p.is_symlink() for p in expected),
        "unexpected input",
    )
    return rows


def sources(d, create=False):
    rows = inputs()
    need(rows == read((HERE / "inputs.json").read_bytes()), "input registry changed")
    return materialize(d, rows, lambda m, n: fixture("free", m)[0][n], create)


def evidence(d, prepare=sources, scan=scan_one):
    rows = prepare(d)
    z = read((d / "zizmor.json").read_bytes())
    need(
        z["binary"] == ZIZMOR
        and z["runs"].keys() == {r["scanner"] for r in rows.values()},
        "zizmor identity",
    )
    need(
        (d / "codeql/version-0.txt").read_text().splitlines()[0] == VERSION,
        "CodeQL version",
    )
    rules = read((V / "v356/scanners.json").read_bytes())["rules"]
    records = {}
    for mode, row in rows.items():
        alerts, found, digests = scan(d, mode, row, z)
        need(found == rules, mode)
        records[mode] = {"alerts": alerts, "sarif": digests}
    return {
        "codeql": VERSION,
        "pack": PACK,
        "image": IMAGE,
        "zizmor": ZIZMOR,
        "rules": rules,
        "inputs": rows,
        "records": records,
    }


def run(d, prepare=sources):
    rows = prepare(d, True)
    tool = ROOT / ".tools"
    z = tool / "bin/zizmor"
    cli = tool / "codeql"
    home = tool / "codeql-home/.codeql"
    docker = shutil.which("docker")
    sandbox = Path("/usr/bin/sandbox-exec")
    need(
        docker
        and sandbox.is_file()
        and (cli / "codeql").is_file()
        and (home / "packages" / PACK).is_dir()
        and sha(z.read_bytes()) == ZIZMOR,
        "offline tools unavailable",
    )
    env = {"PATH": os.environ["PATH"], "HOME": str(Path.home())}
    socket = subprocess.check_output(
        [docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        text=True,
        env=env,
        timeout=10,
    ).strip()
    need(
        socket.startswith("unix:///") and Path(socket[7:]).is_socket(),
        "local Docker socket required",
    )
    command = [
        docker,
        "-H",
        socket,
        "run",
        "--rm",
        "--network=none",
        "--pull=never",
        "--memory=5g",
        "--cpus=2",
        "--platform",
        "linux/arm64",
        "-e",
        "PART=0",
    ]
    for path, target in [
        (cli, "/opt/tools/codeql"),
        (home, "/opt/tools/codeql-home/.codeql"),
        (d / "inputs", "/inputs"),
        (V / "v6/codeql.sh", "/codeql.sh"),
        (d / "codeql", "/results"),
    ]:
        need("," not in str(path), "comma in mount path")
        mode = "" if target == "/results" else ",readonly"
        command.extend(["--mount", f"type=bind,src={path},dst={target}{mode}"])
    # The host scanner sees an empty HOME, no credentials and no network.
    statuses = {}
    for row in rows.values():
        sid = row["scanner"]
        folder = d / "inputs" / sid / ".github/workflows"
        base = d / "zizmor" / sid
        with (
            base.with_suffix(".sarif").open("xb") as out,
            base.with_suffix(".log").open("xb") as log,
        ):
            result = subprocess.run(
                [
                    sandbox,
                    "-p",
                    "(version 1)(allow default)(deny network*)",
                    z,
                    "--offline",
                    "--no-config",
                    "--no-exit-codes",
                    "--no-progress",
                    "--persona",
                    "regular",
                    "--format",
                    "sarif",
                    *sorted(folder / n for n in row["hashes"]),
                ],
                cwd=d,
                env={**env, "HOME": str(d / "home")},
                check=False,
                timeout=90,
                stdout=out,
                stderr=log,
            )
        statuses[sid] = {"status": result.returncode}
        need(result.returncode == 0, (sid, "zizmor failed"))
    save(d / "zizmor.json", {"binary": sha(z.read_bytes()), "runs": statuses})
    prepare(d)
    command.extend(
        ["-e", f"FINISH_BY={int(time.time()) + 2400}", IMAGE, "bash", "/codeql.sh"]
    )
    with (d / "container.log").open("xb") as log:
        subprocess.run(
            command,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=2500,
            check=True,
        )
    prepare(d)


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        save(HERE / "inputs.json", inputs())
    else:
        op, label = sys.argv[1:]
        need(
            op in ("run", "check") and re.fullmatch("[A-Za-z0-9_-]+", label),
            "mode or label",
        )
        d = OUT / ("v533-tools-" + label)
        if op == "run":
            run(d)
            save(d / "records.json", evidence(d))
        result = evidence(d)
        need(result == read((d / "records.json").read_bytes()), "archive mismatch")
        print(
            {
                k: {name: len(v) for name, v in item["alerts"].items()}
                for k, item in result["records"].items()
            }
        )
