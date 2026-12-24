"""Reconcile the documented sample without opening or executing workflow files."""

import csv
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

P = Path(__file__).resolve().parent
V = P.parent


def require(ok, label):
    if not ok:
        raise ValueError(label)


def load(path, expected):
    src = path.read_bytes()
    require(sha256(src).hexdigest() == expected, str(path))
    return json.loads(src)


def material():
    root = V.parent / "public-cases"
    registry = load(
        root / "registry/cases.json",
        "d0530420e197904c79ffd1c60ead259b54703541c3dc8f27917bf8f415f7ff38",
    )["cases"]
    manifest = load(
        root / "tanstack/manifest.json",
        "5ec7703b1755a93fa6e6b3dc20e25a79c0ba1e633136aa7a9120a93bb190f125",
    )
    pins = load(
        V / "v29/source-pins.json",
        "23343f484fb35d58c0f58650d9fbda8ada6171c473990506afffb8cb356d8b6b",
    )
    observations = load(
        V / "v153/results.json",
        "cb9a200d31f94d5a1407b7fcdf538b122dd1e7e1517d81e2f5bc1163f9b5abcb",
    )["public"]
    known = {c["id"]: c for c in registry}
    pairs = observations["pairs"]
    require(set(known) == set(pairs) | set(observations["report_only"]), "cases")
    structural = set()
    for key, pair in pairs.items():
        require(pair["p2_label"] is None, "earlier unresolved question")
        names = (
            ["pre-incident", "mitigation"]
            if key == "tanstack"
            else [key + "-before", key + "-after"]
        )
        rows = pair["versions"]
        require([v["version"] for v in rows] == names, key)
        for stage, name in zip(("before", "after"), names, strict=True):
            if key == "tanstack":
                expected = [
                    entry["sha256"]
                    for entry in manifest["files"]
                    if entry["variant"] == name
                    and entry["upstreamPath"].endswith(".yml")
                ]
                expected.append(manifest["externalAction"]["files"][0]["sha256"])
            else:
                expected = [f[stage] for f in known[key]["files"]]
            require(sorted(expected) == sorted(pins[name].values()), name)
        # The old table reports unions of names over an input, not source-to-job bindings.
        if all(
            x["official_upload"]
            and x["official_download"]
            and {"pull_request", "workflow_run"} <= set(x["events"])
            for x in rows
        ):
            structural.add(key)
    return known, set(pairs), structural


def check(rows):
    known, pairs, structural = material()
    extras = {"arduino-esp32": "external_receiver", "docker-mailserver": "no_pair"}
    by_id = {r["id"]: r for r in rows}
    require(
        len(rows) == len(by_id) and set(by_id) == set(known) | set(extras), "inventory"
    )
    totals = Counter()
    description = (P / "README.md").read_text(encoding="utf-8")
    for key, row in by_id.items():
        require(row["source"] in description, key)
        if key in known:
            case = known[key]
            require(
                row["source"] in case["sources"] and row["medium"] == case["channel"],
                key,
            )
            require(row["cohort"] == "registry", key)
        else:
            require(row["reason"] == extras[key] and row["cohort"] == "supplement", key)
            require(
                row["medium"] == "Artifact" and row["source"].startswith("https://"),
                key,
            )
        require(row["before"] and row["after"] and row["review"] == "unreviewed", key)
        require((row["reason"] == "cache") == (row["medium"] == "Cache"), key)
        if row["reason"] in {"producer_scenario", "no_pair"}:
            require((row["reason"] == "producer_scenario") == (key in structural), key)
            require((key in pairs) == (key in structural), key)
            status, label = "pending", "unknown"
        else:
            require(
                row["reason"]
                in {"cache", "external_receiver", "cross_repository", "review_event"},
                key,
            )
            require(key not in structural, key)
            status, label = "outside", "na"
        require(
            row["scope"] == status and row["p2w_before"] == row["p2w_after"] == label,
            key,
        )
        totals[(row["cohort"], status)] += 1
    require(len(pairs) == 6 and structural == {"attest"}, "historical comparison")
    require(
        totals
        == {
            ("registry", "outside"): 7,
            ("registry", "pending"): 2,
            ("supplement", "outside"): 1,
            ("supplement", "pending"): 1,
        },
        "totals",
    )
    return totals


if __name__ == "__main__":
    with (P / "cases.csv").open(encoding="utf-8", newline="") as file:
        print(check(list(csv.DictReader(file))))
    print("6 historical pairs, 1 passes the coarse screen, 0 adjudicated P2w pairs")
