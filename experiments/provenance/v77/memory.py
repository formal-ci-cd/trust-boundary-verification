"""Recheck the identical neutral query after a process address-space limit."""

import resource, shutil, sys
from pathlib import Path
from receipt77 import read, digest, V, require, emit, named
from reads import terms
import prefix


def main(d, audit):
    require(
        digest(Path(shutil.which("NuSMV"))) == read(V / "v76/summary.json")["solver"],
        "solver",
    )
    resource.setrlimit(resource.RLIMIT_AS, (24 * 1024**3, 24 * 1024**3))
    rows = []
    for k, series in read(d / "read-short.json").items():
        for i, r in enumerate(series):
            if not r["exit"] or r["timeout"]:
                continue
            src = d / "read-short" / k / str(i)
            log = src / "result.log"
            require(digest(log) == r["log"], "log")
            if b"Out of memory" not in log.read_bytes():
                continue
            prior = read(src / "row.json")
            base = d / "sites" / k / "out.smv"
            require(digest(base) == prior["base"], "base")
            q = terms(read(base.with_name("out.smv.map.json")))
            asked = {key: q[key] for key in r["depths"]}
            req = src / "commands"
            require(
                digest(req) == prior["commands"]
                and digest(src / "prefix.smv") == prior["model"],
                "commands",
            )
            dest = d / "memory" / k / str(i)
            if not audit:
                dest.mkdir(parents=True)
                shutil.copyfile(src / "prefix.smv", dest / "prefix.smv")
                run = named.run_process(
                    ["NuSMV", "-int"], dest, dest / "result.log", req, 150
                )
                emit(dest / "row.json", run)
            run = read(dest / "row.json")
            result = dest / "result.log"
            require(
                digest(result) == run["log"]
                and digest(dest / "prefix.smv") == prior["model"],
                "retry",
            )
            ans = prefix.decode(
                result.read_text(errors="replace"),
                asked,
                r["k"],
                not run["exit"] and not run["timeout"],
            )
            rows.append(dict(previous=r["log"], depths=ans, **run))
    emit(d / "memory.json", rows)
    print(rows)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:] == ["--audit"])
