"""Count structural roles in the shared and original IR. No policy evaluation."""

import sys
from collections import Counter
from pathlib import Path

from archive538 import check, pairs, save

D = Path(__file__).resolve().parent


def normalized(doc, root):
    def clean(x):
        if isinstance(x, dict):
            return {
                k: (
                    v.replace(str(root.resolve()) + "/", "$ROOT/")
                    if k == "source" and isinstance(v, str)
                    else clean(v)
                )
                for k, v in x.items()
            }
        if isinstance(x, list):
            return [clean(t) for t in x]
        return x

    return clean(doc)


def project(default, shared):
    totals = Counter()
    for p in sorted(shared.glob("[0-9][0-9][0-9]")):
        a, b = (
            pairs.read(root / "model.smv.map.json")
            for root in [default / (p.name + "-coedit"), p]
        )
        check(
            normalized(a["ir"], default / (p.name + "-coedit"))
            == normalized(b["ir"], p)
            and a["objects"] == b["objects"],
            "correspondence",
        )
        totals["unchanged_ir"] += 1
        check(b"NuSMV > OK153" in (p / "load.log").read_bytes(), "hierarchy")
        roles = {
            (j["run"], o["kind"])
            for j in b["ir"]["jobs"]
            for step in j["steps"]
            for o in step["operations"]
        }
        if {(0, "Upload"), (1, "Download")} <= roles:
            totals["both"] += 1
            codes = {x["code"] for x in b["ir"]["diagnostics"]}
            if "artifact-region-unexpressed" in codes:
                totals["both_with_region_diagnostic"] += 1
            if "artifact-region-unexpressed" not in codes and not any(
                x.startswith("artifact-") for x in codes
            ):
                totals["both_without_artifact_prefix"] += 1
    return totals


if __name__ == "__main__":
    if len(sys.argv) > 1:
        docs = project(Path(sys.argv[1]), Path(sys.argv[2]))
        print(docs)
        if sys.argv[3:] == ["--record"]:
            save(D / "projection.json", docs)
        check(docs == pairs.read(D / "projection.json"), "counts")
    data = pairs.read(D / "projection.json")
    roles = pairs.read(D / "roles.json")["operations"]
    check(
        data["unchanged_ir"] == sum(roles.values()) == 88
        and data["both"]
        == sum(v for k, v in roles.items() if k.startswith("Upload/Download/"))
        == 65,
        "roles",
    )
    check(
        data["both_with_region_diagnostic"] == 51
        and 0 <= data["both_without_artifact_prefix"] <= 14,
        "regions",
    )
