"""Only extend the time budget on the four original, timed-out CLI calls."""

from cli113 import read, require, digest, emit, check_solver, one
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import argparse


def main(a):
    check_solver()
    d = a.root
    s = a.source
    b = a.binary.resolve()
    require(
        digest(b) == "cd8538269eb299ba6f36e4cc26bf6f30ce420c96a9294fd21514ec647bf01119"
        and digest(d / "long/rows.json")
        == "41e9bd0d5df93b4535ba0be2afeceebe14f17db795b9c216e33e8e67eb6a20cc",
        "prior",
    )
    require(
        digest(s / "models/rows.json")
        == "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84"
        and digest(s / "coi/rows.json")
        == "3b1ce31f21937bcefdeca80a795ff2446662d26174e0f81764d38bb3cc2c3c03",
        "models",
    )
    models = read(s / "models/rows.json")
    previous = read(d / "long/rows.json")
    ref = read(s / "coi/rows.json")
    keys = [k for k, r in previous.items() if r["status"] == "timeout"]
    require(len(keys) == 4, "controls")
    out = d / "retry"
    if not a.audit:
        out.mkdir()

    def task(k):
        cmd = read(d / "long" / k / "record.json")["cmd"]
        require(cmd[-1] == "1200", "limit")
        row = one(b, s / "models" / k, out / k, models[k], 2220, a.audit)
        require(
            read(out / k / "record.json")["cmd"] == cmd[:-1] + ["2220"], "time only"
        )
        return dict(**row, match=row["answer"] == ref[k]["result"])

    with ThreadPoolExecutor(4) as pool:
        rows = dict(zip(keys, pool.map(task, keys), strict=True))
    emit(out / "rows.json", rows)
    print([(k, r["status"], r["match"], r["ms"]) for k, r in rows.items()])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "source", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
