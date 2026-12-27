"""Recount anonymous pair profiles. Pass a private trial folder to verify its files too."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
ARMS = ("bare", "same_revision", "external")


def require(ok, label):
    if not ok:
        raise ValueError(label)


def check(doc):
    roots = doc["roots"]
    refs = doc["sample"]
    require(
        sum(roots["errors"].values()) + roots["flat"] == roots["sample"] == 1000,
        "roots",
    )
    require(
        sum(roots["artifact_roots"].values()) == sum(roots["roles"].values()) == 272
        and sum(roots["sites"].values()) == 825,
        "artifact",
    )
    for key in ("snapshot", "siblings", "with_same_revision_support"):
        row = refs[key]
        require(
            row["pairs"]
            + sum(row.get(n, 0) for n in ("ambiguous", "self", "not_in_bundle"))
            == row["references"],
            key,
        )
    require(
        refs["snapshot"]["references"] + refs["siblings"]["references"] == 36
        and refs["siblings"]["singleton_references"] == 2,
        "all references",
    )
    for label in ("sample", "report", "pooled_identity_only"):
        row = doc[label if label == "pooled_identity_only" else label + "_units"]
        require(
            row["ordered_pairs"] == row["distinct_contents"]
            and row["sender_files"] + row["receiver_files"]
            == row["main_files"]
            == row["bundle_files"] - row["support_only"]
            and row["independent_boundary_labels"] == 0,
            label,
        )
    require(
        doc["pooled_identity_only"]["ordered_pairs"]
        == doc["sample_units"]["ordered_pairs"] + doc["report_units"]["ordered_pairs"]
        == 29,
        "unique units",
    )
    require(
        sum(doc["reports"]["status"].values()) == 9
        and doc["reports"]["worksheet_rows_pending"] == 20,
        "reference labels",
    )
    totals = Counter()
    prior = Counter()
    for source, pr, art, cache, old, *values in doc["profiles"]:
        require(
            source in ("registry", "siblings", "snapshot")
            and all(type(x) is bool for x in (pr, art, cache)),
            "flags",
        )
        require(
            len(values) == 4 and type(values[-1]) is int and values[-1] > 0,
            "profile weight",
        )
        weight = values.pop()
        prior[source, old] += weight
        for arm, state in zip(ARMS, values, strict=True):
            require(
                state in ("flat", "matrix", "missing", "other", "job_failure_policy"),
                "state",
            )
            kind = "registry" if source == "registry" else "sample"
            current = "flat" if state == "flat" else "rejected"
            for enabled, scope in (
                (True, "all"),
                (pr, "pull_request"),
                (pr and art, "pr_artifact"),
                (pr and cache, "pr_cache"),
            ):
                if enabled:
                    stem = f"{kind}/{scope}/{arm}/"
                    totals[stem + "count"] += weight
                    totals[stem + current] += weight
                    if old and arm == "same_revision":
                        totals[stem + "changed"] += weight * (old != current)
    require(
        totals
        == Counter(
            {k: v for k, v in doc["trials"].items() if not k.endswith("/with_members")}
        ),
        "arm totals",
    )
    require(
        prior
        == Counter(
            {
                ("snapshot", "flat"): 18,
                ("siblings", "flat"): 3,
                ("siblings", "rejected"): 2,
                ("registry", None): 6,
            }
        ),
        "baseline",
    )
    require(
        totals["sample/pr_artifact/same_revision/count"]
        == totals["registry/pr_artifact/same_revision/count"]
        == 2,
        "eligibility",
    )
    return totals


def private(folder):
    doc = json.loads((folder / "summary.json").read_bytes())
    check(doc)
    data = json.loads((folder / "private-index.json").read_bytes())
    require(len(data) == 29, "private coverage")
    for uid, row in data.items():
        for arm in ARMS:
            base = folder / f"{uid}-{arm}"
            hashes = {
                Path(k).name: h
                for k, h in row["files"].items()
                if arm != "bare" or k in row["pair"]
            }
            hashes.update(row[arm]["evidence"])
            require(
                set(hashes) == {p.name for p in base.iterdir()}, "private file count"
            )
            for n, h in hashes.items():
                path = base / n
                require(
                    not path.is_symlink()
                    and hashlib.sha256(path.read_bytes()).hexdigest() == h,
                    "trial digest",
                )
            r = row[arm]
            if r["status"] == "flat":
                require(
                    r["runs"] == 2
                    and r["model"] == hashes["model.smv"]
                    and b"NuSMV > OK153" in (base / "load.log").read_bytes(),
                    "flattening",
                )
    return data


if __name__ == "__main__":
    fixed = json.loads((D / "summary.json").read_bytes())
    check(fixed)
    if len(sys.argv) > 1:
        first, second = map(private, map(Path, sys.argv[1:]))
        require(
            first.keys() == second.keys()
            and all(
                first[k][arm].get("model") == second[k][arm].get("model")
                for k in first
                for arm in ARMS
            ),
            "SMV replay",
        )
        require(
            (Path(sys.argv[1]) / "summary.json").read_bytes()
            == (Path(sys.argv[2]) / "summary.json").read_bytes(),
            "aggregate replay",
        )
    print(
        "D3 1000 roots, 23 ordered sample pairs, D4 3 cases / 6 ordered versions. No ground truth."
    )
