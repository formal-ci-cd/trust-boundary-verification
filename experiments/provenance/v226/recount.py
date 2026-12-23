"""Tie the correction to frozen inputs, explicit diagnostics and before/after answers."""

import sys
from pathlib import Path

from measure import V, plan, read, report, require

sys.path.insert(0, str(V / "v225"))
from observe import save

P = Path(__file__).parent


def normalize(summary):
    # NuSMV may print the formulas in any order. Preserve every changed label.
    return {**summary, "diff": {k: sorted(v) for k, v in summary["diff"].items()}}


def aggregate(blob):
    ref = plan()
    out = {}
    for tag in ["before", "after"]:
        d = blob[tag]
        out[tag] = normalize(report(ref, d))
        require(not out[tag]["not_scored"], "incomplete timing")
        for r in d.values():
            require(
                set(r["diagnostics"])
                == (
                    {"expression", "cache-inventory-closed"}
                    if tag == "before"
                    else {"cache-inventory-closed"}
                ),
                "scope",
            )
    require(
        blob["tools"]["before"]["solver"]
        == blob["tools"]["after"]["solver"]
        == blob["tools"]["held"]["solver"],
        "solver mismatch",
    )
    require(
        blob["tools"]["held"]["binary"]
        == blob["tools"]["after"]["binary"]
        != blob["tools"]["before"]["binary"],
        "binaries",
    )
    old = read((V / "v225/answers.json").read_bytes())
    changed = blob["changed"]
    require(set(changed) == {"v224-12", "v224-13"}, "unexpected model")
    for k, v in changed.items():
        require(
            v["answers"] == old[k]["answers"]
            and v["diagnostics"] == ["cache-inventory-closed"],
            "held",
        )
    require(
        len(old) == 164 and blob["same"] == sorted(old.keys() - changed.keys()),
        "coverage",
    )
    out["changed_queries"] = sum(
        obs["answers"] != blob["before"][k]["answers"]
        for k, obs in blob["after"].items()
    )
    out["same_models"] = len(blob["same"])
    out["changed_models"] = sorted(changed)
    return out


def collect(d):
    blob = {"tools": {}}
    for tag in ["before", "after", "held"]:
        root = d / tag
        blob["tools"][tag] = read((root / "tools.json").read_bytes())
        rows = read((root / "rows.json").read_bytes())
        if tag == "held":
            old = read((V / "v225/answers.json").read_bytes())
            require(rows.keys() == old.keys(), "population")
            same = []
            changed = {}
            for k, r in rows.items():
                require(
                    not r.get("unknown") and r["answers"] == old[k]["answers"],
                    "verdict",
                )
                if r["model"] == old[k]["model"]:
                    require(
                        r["probe"] == old[k]["probe"]
                        and r["diagnostics"] == old[k]["diagnostics"],
                        "same",
                    )
                    same.append(k)
                else:
                    changed[k] = {
                        x: r[x] for x in ("answers", "diagnostics", "probe", "model")
                    }
            blob.update(same=sorted(same), changed=changed)
        else:
            require(
                normalize(report(plan(), rows))
                == normalize(read((root / "summary.json").read_bytes())),
                "recount",
            )
            blob[tag] = rows
    return blob


if __name__ == "__main__":
    if len(sys.argv) > 1:
        data = collect(Path(sys.argv[1]))
        totals = aggregate(data)
        if "--record" in sys.argv:
            save(P / "observations.json", data)
            save(P / "results.json", totals)
        require(totals == read((P / "results.json").read_bytes()), "summary")
    totals = aggregate(read((P / "observations.json").read_bytes()))
    require(totals == read((P / "results.json").read_bytes()), "stored")
    for tag in ["before", "after"]:
        print(tag, totals[tag]["metrics"]["all"])
