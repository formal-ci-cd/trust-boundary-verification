"""Post-hoc schema audit only. Do not infer runtime reads or security outcomes."""

import argparse
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from paired import get, index
from scan import FLAGS, digest, require, write


def profile(m):
    items = m.get("member_receipts", [])
    require(items, "expected observable")

    def symbol(r):
        return f"file_j{r['job']}_v" + r["destination"].encode().hex()

    variables = m["variables"]
    keys = {symbol(r) for r in items}
    for r in items:
        if symbol(r) in variables:
            require(
                variables[symbol(r)]["source"] == r["destination"],
                "inconsistent address",
            )
    return {
        "receipts": len(items),
        "file_any": int(any(k in variables for k in keys)),
        "content_any": int(any(k + "_content" in variables for k in keys)),
        "paths": len(keys),
        "file_paths": len(keys & set(variables)),
    }


def identities(m):
    return {
        (r["object"], r["job"], r["step"], r["relative_path"], r["destination"])
        for r in m["member_receipts"]
    }


def main(args):
    args.out.mkdir()
    base = [k for k, r in index(args.root / "strict").items() if r.get("named")]
    more = [
        r["key"]
        for r in get(args.root / "equiv/all.json")
        if r["mode"] == "both" and r.get("named")
    ]
    require(len(set(base + more)) == 34, "denominator changed")
    report = {}
    for name, cases in [("original", base), ("typed", more)]:
        for mode in ["watch", "strict"]:
            src = (
                args.root / mode
                if name == "original"
                else args.root / "equiv" / ("layout" if mode == "watch" else "both")
            )
            group = []
            for key in cases:
                d = args.out / (name + "-" + mode + "-" + key)
                d.mkdir()
                p = src / key
                m = get(p / "model.smv.map.json")
                shutil.copyfile(p / "input.yml", d / "input.yml")
                cmd = [
                    args.binary.resolve(),
                    "compile",
                    "./input.yml",
                    *FLAGS,
                    "--trace-uses",
                    "--output",
                    "model.smv",
                ]
                if name == "original":
                    cmd.append(
                        "--assume-upload-present"
                        if mode == "strict"
                        else "--trace-upload-presence"
                    )
                else:
                    shutil.copyfile(p / "types.json", d / "types.json")
                    cmd += ["--scenario", "types.json"]
                with (d / "log").open("xb") as f:
                    subprocess.run(
                        cmd, cwd=d, check=True, stdout=f, stderr=subprocess.STDOUT
                    )
                after = get(d / "model.smv.map.json")
                require(
                    identities(m) == identities(after),
                    "member observation changed " + key,
                )
                group.append(
                    {
                        "base": profile(m),
                        "observe": profile(after),
                        "key": key,
                        "mapping": digest(d / "model.smv.map.json"),
                    }
                )
            write(args.out / (name + "-" + mode + ".json"), group)
            report[name + "-" + mode] = {"n": len(group)}
            for setting in ["base", "observe"]:
                counts = Counter()
                for r in group:
                    counts.update(r[setting])
                report[name + "-" + mode][setting] = dict(counts)
    print(report)
    write(args.out / "downstream.json", report)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    main(p.parse_args())
