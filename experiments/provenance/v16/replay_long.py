"""Retry an incomplete replay only. Use the identical full SMV and XML."""

import argparse
import shutil
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from paired import get
from recheck import replay, run
from scan import digest, require, write


def repeat(args, row):
    mode, key = row["mode"], row["key"]
    require(key == "dev-238", "unexpected model")
    folder = args.source / mode / key
    [old] = row["trials"]
    source = folder / "0"
    verify = source / "verify"
    require(
        old["exit"] == 0
        and old.get("proof")
        and digest(verify / "proof.xml") == old["proof"],
        "prefix",
    )
    require(
        digest(verify / "model.smv") == row["model"]
        and digest(source / "run.log") == old["trace"],
        "model",
    )
    dest = args.output / mode / key
    new = dest / "0"
    out = new / "verify"
    out.mkdir(parents=True)
    shutil.copyfile(source / "run.log", new / "run.log")
    for f in ["model.smv", "proof.xml"]:
        shutil.copyfile(verify / f, out / f)
    commands = replay.commands("proof.xml")
    require((verify / "commands").read_bytes() == commands, "changed solver commands")
    depth = len(ET.parse(out / "proof.xml").findall("./node")) - 1
    rc, log = run(out, commands, args.timeout)
    trial = dict(old)
    trial.update(
        verify=replay.answer(log, rc, depth) if rc == 0 else "unknown",
        log=digest(out / "run.log"),
    )
    result = {
        "key": key,
        "mode": mode,
        "model": row["model"],
        "trials": [trial],
        "steps": depth,
        "verdict": "reach" if trial["verify"] == "replayed" else "unknown",
    }
    write(dest / "row.json", result)
    print(mode, key, rc, depth, result["verdict"], flush=True)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--timeout", type=int, default=2400)
    args = p.parse_args()
    batch = get(args.source / "all.json")
    require(
        len(batch) == 2 and {r["mode"] for r in batch} == {"watch", "strict"}, "paired"
    )
    args.output.mkdir()
    with ThreadPoolExecutor(2) as pool:
        data = list(pool.map(lambda r: repeat(args, r), batch))
    write(args.output / "all.json", data)
