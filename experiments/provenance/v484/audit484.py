"""Recompute state changes and match the fixed SAT trace from the archived values alone."""

import gzip
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from transfer484 import FAIL, SUCCESS, D, check, read, require, sha, xml


def compare(k, r, z):
    xs, us = z["original"]
    ys, vs = z["alternate"]
    save, t, nxt, take = r["steps"]
    require(len(xs) == len(us) + 1 == take + 1 and len(ys) == len(vs) + 1 == nxt + 1, k)
    require(
        xs[:t] == ys[:t]
        and us[:nxt] == vs
        and us[t - 1]["actor"] == "3"
        and us[t]["actor"] == "4",
        k,
    )
    require(
        all(len(s) == 86 and s.keys() == xs[0].keys() for s in xs + ys)
        and all(len(u) == 7 and u.keys() == us[0].keys() for u in us + vs),
        k,
    )
    diff = sorted(n for n in xs[t] if xs[t][n] != ys[t][n])
    require(
        diff == r["difference"] == ["conclusion_j2_s0", "had_failure_j2", "pc_j2"], k
    )
    for x, status in zip([xs, ys], r["conclusion"], strict=True):
        require(
            x[t]["pc_j2"] == status
            and x[t]["outcome_j2_s0"] == FAIL
            and x[t]["conclusion_j2_s0"] == (SUCCESS if status == "done" else FAIL)
            and x[t]["had_failure_j2"] == str(status == "failed").upper(),
            k,
        )
    require(
        xs[nxt]["pc_j3"] == "s0"
        and ys[nxt]["pc_j3"] == "skipped"
        and xs[take]["pc_j3"] == "done",
        k,
    )
    a = r["source"]
    require(
        us[save - 1]["actor"] == str(a + 1)
        and r["token"] == xs[0]["send_write_tokens"]
        and xs[0]["fork_r0"] == "TRUE",
        k,
    )
    require(
        k.split("-")[4] == "rw"
        and r["stored"] == f"object_{a}"
        and r["first_available"] == (xs[t - 1][f"object_{1 - a}"] == "TRUE"),
        k,
    )
    require(
        all(x[r["stored"]] == "FALSE" for x in xs[:save])
        and all(
            x[r["stored"]] == x[r["stored"] + "_untrusted"] == "TRUE" for x in xs[save:]
        ),
        k,
    )
    require(us[-1]["choice_j3_s0"] == str(a + 1) and us[-1]["actor"] == "4", k)
    flags = [n for n in xs[-1] if n.endswith("_pr_restored")]
    require(
        len(flags) == 2
        and all(x[n] == "FALSE" for n in flags for x in ys + xs[:-1])
        and sum(xs[-1][n] == "TRUE" for n in flags) == 1,
        k,
    )
    with TemporaryDirectory() as d:
        raw = Path(d) / "trace.xml"
        alt = Path(d) / "partial.xml"
        xml(raw, xs, us)
        xml(alt, xs[:t] + [{"outcome_j2_s0": FAIL}, {"pc_j3": "skipped"}], vs)
        require(
            sha(raw.read_bytes()) == r["fixed"][0]
            and sha(alt.read_bytes()) == r["partial"],
            k,
        )
    return (k[-1], r["first_available"])


def main():
    counts = Counter()
    for g in ["pilot", "rest"]:
        doc = read((D / f"{g}.json").read_bytes())
        check(g, doc)
        raw = gzip.decompress((D / f"{g}.json.gz").read_bytes())
        z = read(raw)
        require(sha(raw) == doc["traces"] and z.keys() == doc["rows"].keys(), g)
        counts.update(compare(k, r, z[k]) for k, r in doc["rows"].items())
    print(counts)
    require(counts == {("1", False): 6, ("0", False): 6, ("0", True): 18}, "groups")


if __name__ == "__main__":
    main()
