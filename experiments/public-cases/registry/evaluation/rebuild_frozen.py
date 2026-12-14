"""Regenerate locally from the frozen 71 YAML inputs. Require byte identity with XEON."""
import csv
from pathlib import Path
import shutil
import subprocess
import sys
import time

from check import packet
from xeon import read, save, sha


def rebuild(binary, inputs, original, out):
    with Path(__file__).with_name("xeon-results.csv").open() as f:
        pins = {r["id"]: r["model_sha256"] for r in csv.DictReader(f)}
    plans = {p.parent.name: read(p) for p in original.glob("slot?/work/*/run.json")}
    cases = packet(inputs)
    if len(cases) != 20 or plans.keys() != cases.keys() or pins.keys() != cases.keys():
        raise ValueError("different input set")
    out.mkdir()
    rows = {}
    for key, files in cases.items():
        d = out / key
        d.mkdir()
        flags = ["--repository-visibility", "public", "--send-write-tokens", "false",
                 "--no-job-limit", "--trace-uses"]
        if key.startswith("cilium-"):
            flags += ["--cache-policy", "github-historical-2025"]
        ids = [sha(p) for p in files]
        if plans[key]["inputs"] != ids or plans[key]["options"] != flags:
            raise ValueError(key)
        paths = []
        for p in files:
            if (d / p.stem).exists():
                raise ValueError("duplicate name")
            shutil.copyfile(p, d / p.stem)
            paths.append("./" + p.stem)
        cmd = [binary, "compile", *paths, *flags, "--output", "model.smv"]
        start = time.monotonic()
        with (d / "build.log").open("xb") as log:
            subprocess.run(cmd, cwd=d, stdout=log, stderr=subprocess.STDOUT, check=True)
        elapsed = time.monotonic() - start
        m = read(d / "model.smv.map.json")
        if len(m["ir"]["workflows"]) != len(files) or sha(d / "model.smv") != pins[key]:
            raise ValueError("model or workflow count changed for " + key)
        rows[key] = dict(model=pins[key], binary=sha(binary), inputs=ids, options=flags,
                         seconds=round(elapsed, 3), coverage=m["verdict"], objects=len(m["objects"]))
    save(out / "summary.json", rows)


if __name__ == "__main__":
    rebuild(*(Path(x).resolve() for x in sys.argv[1:]))
