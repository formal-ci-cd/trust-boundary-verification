"""Relate two projected systems via checked finite reference relations, not matching final counts."""

import json
import sys
from collections import Counter
from pathlib import Path

sys.path[:0] = [
    str(Path(__file__).resolve().parent.parent / x) for x in ("v554", "v531")
]
from check554 import audit, fixture, signature, validate
from control562 import EXTRA, D, V, decode, encode, need, read_file
from observe531 import collect
from reference554 import cohort, graph


def erase(c, s):
    skip = {
        "fork_r0",
        "pr_placement_context",
        "pr_object_available",
        "pr_object_restored_contents_write",
        "pr_object_restored",
        "pr_artifact_boundary",
    }
    skip.update(f"object_receipt_{i}_pr_restored" for i in range(len(c.sites())))
    signature_all = dict(signature(c, s))
    need(skip <= signature_all.keys(), "observation")
    return tuple((k, v) for k, v in signature_all.items() if k not in skip)


def transport():
    records = audit()["rows"]
    reg = validate()
    total = Counter()
    for left in cohort():
        if left.fork:
            continue
        right = left._replace(fork=True)
        a, b = [fixture(c, reg) for c in (left, right)]
        ca, cb = [json.loads(x.pop("settings.json")) for x in (a, b)]
        need(ca["runs"][0]["fork"] is False and cb["runs"][0]["fork"] is True, "fork")
        ca["runs"][0]["fork"] = True
        need(encode(ca) == encode(cb) and a == b, "only one change")
        need(
            b"contents: read" in a["source.yml"]
            and b"contents: write" not in a["source.yml"]
            and (b"contents: write" in a["reader.yml"]) == left.write,
            "fixed permissions",
        )
        sa, ea = graph(left)
        sb, eb = graph(right)
        ma = {erase(left, s): i for i, s in enumerate(sa)}
        mb = {erase(right, s): i for i, s in enumerate(sb)}
        need(
            ma.keys() == mb.keys()
            and len(ma) == len(sa) == len(sb)
            and erase(left, sa[0]) == erase(right, sb[0]),
            "paired bijection",
        )
        any_gain = False
        for label, i in ma.items():
            j = mb[label]
            need(
                {erase(left, sa[t]) for t in ea[i]}
                == {erase(right, sb[t]) for t in eb[j]},
                "corresponding successors",
            )
            # c.write is fixed by the literal receiver. Every sending job is read only.
            g = left.write and any(
                dict(label)[f"object_receipt_{k}"] for k in range(len(left.sites()))
            )
            need(
                dict(signature(right, sb[j]))["pr_artifact_boundary"] is g
                and not dict(signature(left, sa[i]))["pr_artifact_boundary"],
                "transported observation",
            )
            any_gain |= g
            total["gain_states"] += int(g)
        for c in (left, right):
            r = records[c.name()]
            need(r["states"] == len(sa) and r["edges"] == sum(map(len, ea)), "bound")
        total.update(
            pairs=1, states=len(ma), edges=sum(map(len, ea)), gain_pairs=int(any_gain)
        )
    need((total["pairs"], total["states"], total["edges"]) == (220, 1776, 3388), "size")
    return dict(total)


def facts(item):
    # Compute from linked IDs and the two job permission records, never from case names.
    dst = item["jobs"]["collect"]
    hit = False
    for site in item["downloads"].values():
        src = item["jobs"][site.split("@")[0]]
        need(
            src["contents"] in ("write", "read")
            and dst["contents"] in ("write", "read")
            and item["linked_by_run_id"]
            and site in item["remaining"],
            "label",
        )
        hit |= src["contents"] == "read" and dst["contents"] == "write"
    return str(int(bool(item["downloads"]))) + str(int(hit))


def compare(archive):
    data = read_file(D / "controls.json")
    rows = data["rows"]
    need(set(rows) == set(archive) | set(EXTRA), "roster")
    old = read_file(V / "v531/records.json")["rows"]
    out = {}
    for tag, item in archive.items():
        actual = facts(item)
        same, external = map(decode, rows[tag])
        if same is None:
            need(external is None and tag == "absent", "candidate")
        else:
            for i, row in enumerate(rows[tag]):
                need(row["model"] == old[f"{tag}-0-{i}"]["smv"], "frozen model")
            need(
                same[2] == "0"
                and external[:2] == same[:2]
                and external[2] == same[1]
                and all(
                    x == y or y == "?" for x, y in zip(actual, same[:2], strict=True)
                ),
                "contrast",
            )
        out[tag] = [actual, same, external]
    negative = {k: list(map(decode, rows[k])) for k in EXTRA}
    need(
        negative
        == {
            "same_only": ["110", "000"],
            "external_only": ["000", "111"],
            "both_write": ["100", "111"],
        },
        "non-transferable cases",
    )
    counts = {}
    for i, key in enumerate(("receipt", "gain")):
        count = Counter()
        for actual, same, _ in out.values():
            code = (
                "not_modelled"
                if same is None
                else "ambiguous"
                if same[i] == "?"
                else "positive"
                if same[i] == "1"
                else "negative"
            )
            count[code] += 1
            count["observed_positive"] += int(actual[i])
        counts[key] = dict(count)
    return {
        "pairs": out,
        "counts": counts,
        "limits": negative,
        "reference": transport(),
    }


if __name__ == "__main__":
    archive = read_file(V / "v531/observed.json")
    if len(sys.argv) > 1:
        w = Path(sys.argv[1])
        need(
            encode(collect(w / "live", w / "hosted/.github/workflows"))
            == encode(archive),
            "raw",
        )
    result = compare(archive["pairs"])
    if (D / "score.json").exists():
        need(encode(result) == (D / "score.json").read_bytes(), "report")
    else:
        print(encode(result).decode())
    print(result["counts"], result["reference"])
