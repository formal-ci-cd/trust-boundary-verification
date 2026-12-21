"""Pair the ordinary CTL and staged BDD answers for the complete old synthetic manifest."""

import json
import shutil
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v155"))
from reference155 import REFERENCE, check, corpus, record, sha
from replay155 import OBJECTS, build, verify, witness
from score155 import decode


def run(b, z, labels, prior, d):
    cases = corpus(z)
    b = b.resolve()
    check(sha(labels.read_bytes()) == REFERENCE, "labels")
    expected = json.loads(labels.read_bytes())
    old = dict(
        json.loads(line) for line in (prior / "rows.jsonl").read_bytes().splitlines()
    )
    check(old.keys() == cases.keys() == expected.keys(), "keys")
    d.mkdir()

    def one(k):
        raw, opts, *_ = cases[k]
        supplied = dict(
            zip(("source.yml", "reader.yml", "settings.json"), raw, strict=True)
        )
        with tempfile.TemporaryDirectory(dir=d) as work:
            wd = Path(work) / k
            m = build(
                b, wd, supplied, False, ["--trace-pr-placement", "objects", *opts]
            )
            check(isinstance(m, dict), k)
            before = old[k]
            ctl = verify(b, wd, OBJECTS, False)
            bdd = verify(b, wd, OBJECTS, True)
            r = {
                "model": sha((wd / "pair.smv").read_bytes()),
                "map": sha((wd / "pair.smv.map.json").read_bytes()),
                "bdd": bdd,
                "ctl": ctl,
            }
            r["same_smv"] = r["model"] == before["model"]
            r["same_map"] = r["map"] == before["evidence"]["pair.smv.map.json"]
            r["same_answers"] = (
                bdd
                == ctl
                == before["bdd"]
                == expected[k]["expected"]
                == decode((wd / "fast.log").read_text())
            )
            if ctl[2] == "1":
                r["trace"] = witness(wd, m)
            with zipfile.ZipFile(
                d / (k + ".zip"), "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
            ) as out:
                for p in sorted(wd.iterdir()):
                    out.write(p, p.name)
            r["archive"] = sha((d / (k + ".zip")).read_bytes())
            return r

    keys = sorted(cases)
    with ThreadPoolExecutor(5) as pool, (d / "trials.jsonl").open("x") as stream:
        for n, (k, r) in enumerate(zip(keys, pool.map(one, keys), strict=True), 1):
            stream.write(json.dumps([k, r]) + "\n")
            if n % 500 == 0:
                stream.flush()
                print(n, flush=True)
    rows = dict(
        json.loads(line) for line in (d / "trials.jsonl").read_bytes().splitlines()
    )
    summary = dict(
        binary=sha(b.read_bytes()),
        reference=REFERENCE,
        solver=sha(Path(shutil.which("NuSMV")).read_bytes()),
        n=len(rows),
        counts=Counter(r["ctl"] for r in rows.values()),
        traces=sum("trace" in r for r in rows.values()),
        **{
            k: sum(r[k] for r in rows.values())
            for k in ["same_smv", "same_map", "same_answers"]
        },
    )
    record(d / "summary.json", summary)
    print(summary)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
