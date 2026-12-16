"""Use a deeper activation query only for the unresolved save from the changed inputs."""

import json
import shutil
import sys
from pathlib import Path

from delta import check, pack, read, sha
from records import data

# isort: split
from activation import activation, request


def run(root, mode):
    base = root / "split-delta/confirm/save"
    d = root / "longer"
    target = 206
    previous = read(root / "results.json")["save"]
    check(
        sha(base / "SHA256SUMS") == previous["pin"] and previous["counts"]["unknown"] == 1,
        "base check",
    )
    f = d / f"{target}.smv"
    k = 128
    if mode == "prepare":
        d.mkdir()
        shutil.copyfile(base / f.name, f)
        (d / "order").write_text(str(target) + "\n")
        (d / "commands").write_bytes(request(k))
        pack(d, [d / "commands", d / "order", f])
    else:
        check(
            sha(f) == sha(base / f.name)
            and (d / "commands").read_bytes() == request(k)
            and (d / "order").read_text() == str(target) + "\n",
            "case",
        )
        [(_, log, rec)] = data(d, [target])
        status = activation(log, rec["exit"], k)
        result = {"status": status, "pin": sha(d / "SHA256SUMS"), "exit": rec["exit"], "bound": k}
        if status == "present":
            result["first"] = log.split(b"v3_created = TRUE")[0].count(b"-> State: ") - 1
            check(0 < result["first"] <= k, "init")
        print(result)
        (d / "result.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
