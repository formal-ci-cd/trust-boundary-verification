"""Use only the precommitted inert A/C examples. Do not run any workflows or actions."""

import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from policy import blocked
from study import PIN, check, read, sha


def files(src):
    return sorted((src / ".github/workflows").glob("*.yml"))


def prepare(d, out):
    check(sha(d / "relay/design.json") == PIN, "design")
    cases = read(d / "relay/design.json")
    out.mkdir()
    (out / "codeql").mkdir()
    (out / "zizmor").mkdir()
    groups = {}
    links = {}
    for key, r in cases.items():
        for side in "ab":
            names = sorted(f for f in r[side] if f.endswith(".yml"))
            wd = d / "first" / key / side
            for f in names:
                check((wd / f).read_text() == r[side][f], "YAML changed")
            obs = tuple((name, sha(wd / name)) for name in names)
            task = groups.setdefault(obs, hashlib.sha256(json.dumps(obs).encode()).hexdigest()[:16])
            links[key + "-" + side] = {
                "id": task,
                "sha": dict(obs),
                "blocked": blocked(key) is not None,
            }
    check(len(set(groups.values())) == len(groups), "collision")
    for n, (obs, task) in enumerate(sorted(groups.items(), key=lambda x: x[1])):
        dest = out / "inputs" / str(n % 2) / task / ".github/workflows"
        dest.mkdir(parents=True)
        [ref] = [s for s, v in links.items() if v["id"] == task][:1]
        key, side = ref.rsplit("-", 1)
        for name, h in obs:
            shutil.copyfile(d / "first" / key / side / name, dest / name)
            check(sha(dest / name) == h, "copy")
    (out / "index.json").write_text(json.dumps(links, sort_keys=True, indent=2))
    print(len(links), len(groups), sha(out / "index.json"))


def zizm(d):
    app = Path(".tools/bin/zizmor").resolve()
    records = {}
    for folder in sorted((d / "inputs").glob("*/*")):
        stem = d / "zizmor" / folder.name
        cmd = [
            app,
            "--offline",
            "--no-config",
            "--no-exit-codes",
            "--no-progress",
            "--persona",
            "regular",
            "--format",
            "sarif",
        ]
        t = time.monotonic()
        with (
            stem.with_suffix(".sarif").open("xb") as out,
            stem.with_suffix(".log").open("xb") as log,
        ):
            p = subprocess.run(
                [*cmd, *files(folder)], stdout=out, stderr=log, check=False, timeout=90
            )
        records[folder.name] = {"status": p.returncode, "seconds": round(time.monotonic() - t, 5)}
    (d / "zizmor.json").write_text(json.dumps({"binary": sha(app), "runs": records}))
    print(len(records), sum(r["status"] == 0 for r in records.values()))


if __name__ == "__main__":
    {"prepare": prepare, "zizmor": zizm}[sys.argv[1]](*map(Path, sys.argv[2:]))
