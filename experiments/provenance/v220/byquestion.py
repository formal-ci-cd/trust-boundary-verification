"""One isolated property per NuSMV process with the original initial probe."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v219"))
from receipt import larger, parse_results, read, record, require, selected, sha, trial


def probe(raw, i):
    head, sep, body = raw.partition("CTLSPEC FALSE;")
    statements = body.strip().splitlines()
    require(
        sep
        and len(statements) == 8
        and all(s.startswith("CTLSPEC ") and s.endswith(";") for s in statements),
        "statements",
    )
    row = statements[i - 1]
    return head + sep + "\n" + row + "\n", ["FALSE", row[8:-1]]


def trial_one(d, base, old, i, audit, end):
    raw = (base / "queries.smv").read_bytes()
    require(
        sha(raw) == old["probes"]["queries"] and old["support"]["status"] == "ok",
        "binding",
    )
    text, tags = probe(raw.decode(), i)
    p = d / "probe.smv"
    if not audit:
        d.mkdir()
        p.write_text(text)
    require(p.read_bytes() == text.encode(), "probe")
    cmd = ["NuSMV", "-dynamic", "-df", "-dcx", "-coi", "probe.smv"]
    r = trial(d, cmd, "run", 900, audit, end)
    obs = parse_results(r, (d / "run.log").read_text(errors="replace"), tags)
    obs.update(
        timeout=r["timeout"],
        exit=r["exit"],
        original=sha(raw),
        single=sha(text.encode()),
        formula=tags[-1],
    )
    return obs


def main(src, d, end, audit):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    old = read(src / "rows.json")
    require(
        sha(Path(shutil.which("NuSMV")).read_bytes())
        == read(src / "metadata.json")["solver"],
        "solver",
    )
    if not audit:
        d.mkdir()
    ref = {k: r for k, r in larger().items() if r["args"][0] == 31}
    work = {}
    for k in ref:
        _, labels = selected(src / k, old[k])
        for i in [1, 3, 4, 5, 6, 7, 8]:
            require(
                probe((src / k / "queries.smv").read_text(), i)[1][-1] == labels[i],
                "question",
            )
            work[k + "-" + str(i)] = (k, i)
    require(len(work) == 14, "size")
    with ThreadPoolExecutor(14) as pool:
        tasks = {
            pool.submit(trial_one, d / key, src / k, old[k], i, audit, end): key
            for key, (k, i) in work.items()
        }
        out = {}
        for f in as_completed(tasks):
            key = tasks[f]
            obs = f.result()
            out[key] = obs
            if not audit:
                print(key, obs["status"], obs["answers"], obs["ms"], flush=True)
    record(d / "results.json", out, audit)
    print(
        "matched",
        sum(
            out[key]["answers"] == [ref[k]["expected"][i - 1]]
            for key, (k, i) in work.items()
        ),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), "--audit" in sys.argv)
