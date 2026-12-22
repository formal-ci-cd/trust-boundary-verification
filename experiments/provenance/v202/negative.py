"""Ensure both verifier modes fail closed on a stale property map."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from cli202 import need, panel


def main(b):
    _, f, *_ = next(panel())
    with tempfile.TemporaryDirectory() as t:
        wd = Path(t)
        for n, value in f.items():
            (wd / n).write_bytes(value)
        subprocess.run(
            [
                b,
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
            ],
            cwd=wd,
            stdout=subprocess.DEVNULL,
            check=True,
        )
        p = wd / "pair.smv.map.json"
        m = json.loads(p.read_bytes())
        prop = m["properties"]
        name = "no_pr_object_restored"
        need(prop[name] == "AG !pr_object_restored", "expected model")
        prop[name] = "AG !pr_placement_context"
        p.write_text(json.dumps(m))
        for mode in [[], ["--no-forward"]]:
            log = wd / ("df.log" if mode else "baseline.log")
            r = subprocess.run(
                [b, "verify", "pair.smv", "--dynamic-reordering", "--log", log, *mode],
                capture_output=True,
                cwd=wd,
                timeout=30,
                check=False,
            )
            need(
                r.returncode != 0
                and json.loads(r.stdout)["status"] == "verification-failed"
                and "query mismatch" in log.read_text(),
                "accepted stale metadata",
            )
    print("2 mismatched maps rejected")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
