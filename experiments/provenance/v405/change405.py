"""Audit compiler-side shape changes without exporting any repository-level data."""

import json
import re
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

D = Path(__file__).resolve().parent


def need(v):
    if not v:
        raise ValueError("structural check")


def load(d, n):
    return json.loads((d / (n + ".json")).read_bytes())


def mapped(d, k, arm, rec):
    root = d / k / arm
    raw = (root / "model.smv").read_bytes()
    m = (root / "model.smv.map.json").read_bytes()
    need(
        sha256(m).hexdigest() == rec["mapping"]
        and sha256(raw).hexdigest() == rec["model"]
    )
    return json.loads(m)


def scan(prev, next_dir, version):
    totals = load(D.parent / f"v{version}", "totals")
    for d, name in ((prev, "previous"), (next_dir, "current")):
        v = load(d, "summary")
        need(v["binary"] == totals[name] and v["solver"] == totals["solver"])
    a, b = load(prev, "results"), load(next_dir, "results")
    need(a.keys() == b.keys() and len(a) == 1000)
    cnt = Counter()
    changed = set()
    for k, group in a.items():
        need(b[k].keys() == group.keys())
        for arm, r in group.items():
            n = b[k][arm]
            need(arm in ("composite", "plain"))
            if r["status"] == "rejected" and n["status"] == "flat":
                cnt["additional " + arm] += 1
                m = mapped(next_dir, k, arm, n)
                codes = {x["code"] for x in m["ir"]["diagnostics"]}
                for title in ("ref-context", "composite-unobserved-id"):
                    cnt["additional " + title] += int(title in codes)
                continue
            need(r["status"] == n["status"])
            if r["status"] != "flat":
                continue
            if r["model"] == n["model"]:
                cnt["unchanged " + arm] += 1
                cnt["same model changed map"] += int(r["mapping"] != n["mapping"])
                if r["mapping"] != n["mapping"]:
                    u, v = [mapped(d, k, arm, t) for d, t in ((prev, r), (next_dir, n))]
                    norm = [
                        json.dumps(m, sort_keys=True).replace(
                            str(d.resolve()), "<root>"
                        )
                        for d, m in ((prev, u), (next_dir, v))
                    ]
                    cnt["map equal after root normalization"] += int(norm[0] == norm[1])
                    cnt["map properties unchanged"] += int(
                        u["properties"] == v["properties"]
                    )
                    cnt["map fields except IR unchanged"] += int(
                        {**u, "ir": v["ir"]} == v
                    )
                continue
            changed.add(k)
            cnt["changed " + arm] += 1
            u, v = [mapped(d, k, arm, t) for d, t in [(prev, r), (next_dir, n)]]
            cnt["same IR"] += int(u["ir"] == v["ir"])
            cnt["same property expressions"] += int(u["properties"] == v["properties"])
            cnt["same variable names"] += int(
                u["variables"].keys() == v["variables"].keys()
            )
            cnt["same object descriptors"] += int(u["objects"] == v["objects"])
            cnt["ref diagnostic"] += int(
                any(x["code"] == "ref-context" for x in v["ir"]["diagnostics"])
            )
            cnt["branch expression"] += int(
                any(
                    re.search(r"\bgithub\.ref\b", s.get("condition", ""))
                    for j in v["ir"]["jobs"]
                    for s in (j, *j["steps"])
                )
            )
            vars_changed = [
                name
                for name, val in v["variables"].items()
                if u["variables"].get(name) != val
            ]
            cnt["variable changes"] += bool(vars_changed)
            cnt["only branch domain or no variable changes"] += int(
                all(
                    re.fullmatch(
                        r"repository_default_branch|(?:base|default|head)_branch_r[0-9]+",
                        s,
                    )
                    for s in vars_changed
                )
            )
    cnt["distinct roots with changed models"] = len(changed)
    for arm in ("plain", "composite"):
        need(cnt["changed " + arm] == totals["delta"].get("model-changed-" + arm, 0))
        need(
            cnt["additional " + arm]
            == totals["details"]["arm-" + arm].get("rejected-flat", 0)
        )
    return {
        "version": version,
        "previous": totals["previous"],
        "current": totals["current"],
        "totals": cnt,
    }


if __name__ == "__main__":
    print(
        json.dumps(
            scan(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])),
            sort_keys=True,
            indent=2,
        )
    )
