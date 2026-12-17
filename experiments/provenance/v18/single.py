"""One neutral observation on the full model. Never interpret an exhausted bound as absence."""

import argparse
import shutil
from pathlib import Path

import availability
import named
from cohort import digest, read, require, write


def main(a):
    rows = {mode + "/" + r["key"]: r for mode, r in availability.tasks(a.root)}
    r = rows[a.key]
    src = a.root / a.key
    require(
        digest(src / "model.smv") == r["model"]
        and digest(src / "model.smv.map.json") == r["mapping"],
        "model",
    )
    m = read(src / "model.smv.map.json")
    terms = {
        "initial": "TRUE",
        a.probe: availability.questions(m, a.key.split("/")[0])[a.probe],
    }
    a.out.mkdir()
    q = a.out / a.key
    q.mkdir(parents=True)
    write(
        a.out / "settings.json",
        {
            "solver": digest(Path(shutil.which("NuSMV"))),
            "mode": a.mode,
            "bound": a.bound,
            "timeout": a.timeout,
            "key": a.key,
            "probe": a.probe,
        },
    )
    result = named.check(q, src / "model.smv", terms, a.mode, a.bound, a.timeout, True)
    result.update(
        key=a.key,
        status="timeout" if result["timeout"] else result["exit"],
        single=True,
    )
    write(q / "final.json", result)
    print(result["answers"], result["elapsed_ms"], result["rss_bytes"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("key")
    p.add_argument("probe", choices=["explicit", "choice", "decline", "receipt"])
    p.add_argument("--mode", choices=["backward", "sat"], default="backward")
    p.add_argument("--bound", type=int, default=12)
    p.add_argument("--timeout", type=int, default=240)
    main(p.parse_args())
