"""Ask P2 alone plus the same nonempty-initial-state sentinel."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v216"), str(V / "v213")]
from order216 import selected
from timing import parse_results, read, record, require, sha, trial
from wider import larger


def single(text):
    base, sep, body = text.partition("CTLSPEC FALSE;")
    require(sep and body.count("CTLSPEC ") == 8, "eight")
    goal = "AG !pr_object_restored"
    statement = "CTLSPEC " + goal + ";"
    require(body.splitlines().count(statement) == 1, "P2")
    return base + sep + "\n" + statement + "\n", ["FALSE", goal]


def verify(old, d, mode, audit, end):
    text, tags = single((d / "original.smv").read_text())
    require(
        sha((d / "original.smv").read_bytes()) == old["probes"]["queries"]
        and (d / "p2.smv").read_bytes() == text.encode(),
        "probe",
    )
    cmd = (
        ["NuSMV", "-dynamic", "-df", "-dcx"]
        + (["-coi"] if mode == "coi" else [])
        + ["p2.smv"]
    )
    r = trial(d, cmd, mode, 900, audit, end)
    body = (d / (mode + ".log")).read_text(errors="replace")
    v = parse_results(r, body, tags)
    v.update(exit=r["exit"], timeout=r["timeout"])
    return v


def main(src, d, end, audit):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    require(
        read(src / "metadata.json")["solver"]
        == sha(Path(shutil.which("NuSMV")).read_bytes()),
        "solver",
    )
    prior = read(src / "rows.json")
    ref = {k: r for k, r in larger().items() if r["args"][0] >= 20}
    require(len(ref) == 8, "population")
    rows = {}
    if not audit:
        d.mkdir()
    for k in ref:
        wd = d / k
        _, labels = selected(src / k, prior[k])
        text, tags = single((src / k / "queries.smv").read_text())
        require(tags == [labels[0], labels[2]], "same question")
        if not audit:
            wd.mkdir()
            shutil.copyfile(src / k / "queries.smv", wd / "original.smv")
            (wd / "p2.smv").write_text(text)
        rows[k] = {
            "original": prior[k]["probes"]["queries"],
            "single": sha(text.encode()),
        }
    with ThreadPoolExecutor(16) as pool:
        calls = {
            pool.submit(verify, prior[k], d / k, m, audit, end): (k, m)
            for k in ref
            for m in ("all", "coi")
        }
        for f in as_completed(calls):
            k, m = calls[f]
            v = f.result()
            rows[k][m] = v
            if not audit:
                print(k, m, v["status"], v["answers"], v["ms"], flush=True)
    record(d / "results.json", rows, audit)
    print(
        "matched",
        sum(
            v[m]["answers"] == [ref[k]["expected"][1]]
            for k, v in rows.items()
            for m in ("all", "coi")
        ),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), "--audit" in sys.argv)
