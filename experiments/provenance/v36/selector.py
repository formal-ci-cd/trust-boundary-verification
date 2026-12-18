"""Validate a receipt selector as CLI and scenario input, including refusal paths."""

import json
import subprocess
import sys
from pathlib import Path

if not __debug__:
    raise RuntimeError("assertions must be enabled")
binary = Path(sys.argv[1]).resolve()
o = Path(sys.argv[2]).resolve()
tmp = o / "cli"
tmp.mkdir()


def run(k, extra, needle):
    dst = tmp / (k + ".smv")
    cmd = [binary, "compile", "same-pull_request-write-0.yml", "--output", dst, *extra]
    p = subprocess.run(cmd, cwd=o / "plan", text=True, capture_output=True, check=False)
    (tmp / (k + ".log")).write_text(p.stdout + p.stderr)
    if needle:
        assert p.returncode and needle in p.stderr and not dst.exists(), p
    else:
        assert not p.returncode, p
        info = json.loads(dst.with_suffix(".smv.map.json").read_bytes())["lineage"][
            "via_receipt"
        ]
        assert (
            info["job"] == 1
            and info["step"] == 0
            and info["destination"] == "/workspace/store/color.txt"
        )
        return dst.read_bytes()
    print(k, "ok")


key = ["--lineage-receipt", "1:0"]
src = ["--trace-lineage", "object_0:color.txt"]
tmp.joinpath("route.json").write_text(json.dumps({"lineage_receipt": [1, 0]}))
file = ["--scenario", tmp / "route.json"]
assert run("json", file + src, "") == run("arg", key + src, "")
run("missing", key, "trace-lineage")
run("step", src + ["--lineage-receipt", "1:7"], "lineage-receipt")
run("dup", src + key + key, "重複")
run("dup_file", src + file + key, "重複")
for i, bad in enumerate(["0", ":1", "1:", "1:0:0", "-1:0"]):
    run(f"malformed{i}", src + ["--lineage-receipt", bad], "lineage-receipt")
