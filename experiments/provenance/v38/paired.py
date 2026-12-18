"""Independent long-budget follow-up, paired with v31 at 6240s per sample."""

import argparse
import shutil
from pathlib import Path

from free import TERMS, V, assess, digest, named, read, recipes, require, window, write


def main(a):
    data = read(a.src / "results.json")
    keys = sorted(
        [
            k.split("/")[1]
            for k, r in data["records"].items()
            if k.startswith("retry/")
            and r["status"] == "timeout"
            and k.endswith("/free/backward")
        ],
        key=lambda k: int(k.split("-")[-1]),
    )
    require(
        keys == ["per-edge-8", "per-edge-16", "per-edge-32"], "recorded set changed"
    )
    if not a.audit:
        a.dst.mkdir()
    solver = digest(Path(shutil.which("NuSMV")))
    require(solver == data["solver"], "solver")
    rows = {}
    for k in keys:
        original = a.src / "retry" / k / "free/backward"
        base = a.src / "sources" / k / "free/model.smv"
        d = a.dst / k
        row = data["records"][f"retry/{k}/free/backward"]
        terms = read(original / "row.json")["terms"]
        require(
            assess.verify_direct(original, base, terms, True) == row["answers"],
            "old result",
        )
        if not a.audit:
            d.mkdir()
            for name in ["q.smv", "commands"]:
                shutil.copyfile(original / name, d / name)
        cmd = d / "commands"
        require(
            digest(d / "q.smv") == row["model"]
            and digest(cmd) == read(V / "v31/models.json")[k]["backward"],
            "pin",
        )
        recipes.parse(cmd.read_text(), TERMS, 0, False)
        log = d / "result.log"
        print("start", k, flush=True)
        if not a.audit:
            info = named.run_process(["NuSMV", "-int"], d, log, cmd, 6240)
            answers = named.decode(
                log.read_text(errors="replace"), TERMS, info["timeout"] or info["exit"]
            )
            info.update(
                model=digest(d / "q.smv"),
                base=digest(base),
                terms=terms,
                commands=digest(cmd),
                answers=answers,
            )
            write(d / "row.json", info)
        info = read(d / "row.json")
        ans = assess.verify_direct(d, base, terms, True)
        require(
            not info["timeout"]
            or (info["elapsed_ms"] >= 6239990 and set(ans.values()) == {"unknown"}),
            "timeout",
        )
        rows[k] = {**info, "stage": window(d)}
        print(k, info["elapsed_ms"], info["exit"], ans, flush=True)
    summary = {"solver": solver, "limit_seconds": 6240, "records": rows}
    if not a.audit:
        write(a.dst / "summary.json", summary)
    require(summary == read(a.dst / "summary.json"), "audit")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("src", type=Path)
    p.add_argument("dst", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
