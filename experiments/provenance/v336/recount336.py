"""Reconcile only aggregate tables. No per-project records or model execution."""

import json
from hashlib import sha256
from itertools import product
from pathlib import Path

P = Path(__file__).resolve().parent
GRADES = ("complete", "partial", "missing", "rejected")
FILES = (
    "v284/summary",
    "v299/summary",
    "v303/summary",
    "v321/composite",
    "v321/matrix",
    "v321/shell",
)


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs), "duplicate key")
    return d


def overlaps(reasons, n):
    # A=missing step, B=missing operation, C=missing candidate.
    a, b, c = [reasons[x] for x in ("no_step", "no_operation", "no_object")]
    need(a + b + c >= n >= max(a, b, c), "marginals")
    cells = []
    for ab, ac, bc, abc in product(range(a + b + c - n + 1), repeat=4):
        row = {
            "A": a - ab - ac - abc,
            "B": b - ab - bc - abc,
            "C": c - ac - bc - abc,
            "AB": ab,
            "AC": ac,
            "BC": bc,
            "ABC": abc,
        }
        if min(row.values()) >= 0 and sum(row.values()) == n:
            cells.append(row)
    need(bool(cells), "no feasible partition")
    multi = [sum(k for t, k in r.items() if len(t) > 1) for r in cells]
    return {
        "per_reason": reasons,
        "possible_partitions_by_marginals": cells,
        "at_least_two": [min(multi), max(multi)],
        "root_only_deficits": n - a,
    }


def reconcile(old, changes, residual, *snapshots):
    # The old role and location margins are valid only if no previous complete root was lost.
    prior = old["strata"]["artifact"]
    base = changes["counts"]["artifact"]
    n = base["n"]
    need(changes["previous"] == old["versions"][0] and n == prior["n"] == 272, "cohort")
    transitions = changes["by_root"]["artifact"]
    need(
        sum(transitions.values()) == n
        and transitions["complete-complete"] == prior["complete"],
        "lost root",
    )
    need(
        set(transitions)
        <= {g + "-" + g for g in GRADES} | {"partial-complete", "missing-complete"},
        "changed scope",
    )
    for grade in GRADES:
        need(
            sum(v for k, v in transitions.items() if k.startswith(grade + "-"))
            == prior[grade]
            and sum(v for k, v in transitions.items() if k.endswith("-" + grade))
            == base[grade],
            "grade margins",
        )
    gaps = prior["gaps"] - base["gap"]
    need(prior["complete_with_gaps"] == base["gap"], "unknown identity of gaps")
    spots = residual["artifact_positions"]
    counts = residual["missing"]
    before = changes["now"]
    for item in snapshots:
        need(
            item["previous"] == before and item["solver"] == changes["solver"],
            "lineage",
        )
        detail = item["details"]
        current = detail["after-artifact"]
        need(
            detail["before-artifact"] == current
            and current["total"] == n
            and all(current[g] == base[g] for g in GRADES)
            and detail["before-roles"] == detail["after-roles"]
            and current["all_refs"] == base["complete"] - base["gap"],
            "snapshot",
        )
        need(
            detail["change"] == {g + "-" + g: base[g] for g in GRADES}, "changed grade"
        )
        need(
            detail["sites-artifact"]
            == {
                name + "-" + name: spots[key]
                for key, name in (
                    ("mapped", "all"),
                    ("missing", "missing"),
                    ("rejected", "rejected"),
                )
            },
            "changed site",
        )
        need(
            item["missing"] == counts and item["delta"] == {"changed_arm": 0},
            "missing evidence",
        )
        before = item["current"]
    roles = {}
    for old_key, key in [
        ("save", "save"),
        ("download", "receive"),
        ("download+save", "receive+save"),
    ]:
        was = old["strata"]["roles/" + old_key]
        by_grade = {g: detail["after-roles"].get(key + "/" + g, 0) for g in GRADES}
        need(sum(by_grade.values()) == was["n"], "role")
        roles[key] = {
            **by_grade,
            "incomplete": was["n"] - by_grade["complete"],
            "gaps_in_incomplete": was["gaps"] - was["complete_with_gaps"],
        }
    layers = {}
    for k in ["root", "reference", "reference+root"]:
        h = old["strata"]["artifact/" + k]
        layers[k] = h["gaps"] - h["complete_with_gaps"]
    mixed = old["strata"]["usage/mixed"]
    need(mixed["gaps"] == mixed["complete_with_gaps"], "mixed gaps")
    need(
        sum(layers.values())
        == sum(r["gaps_in_incomplete"] for r in roles.values())
        == gaps,
        "gap tally",
    )
    incomplete = n - base["complete"]
    expanded = base["partial"] + base["missing"]
    need(
        sum(r["incomplete"] for r in roles.values())
        == expanded + base["rejected"]
        == incomplete,
        "root tally",
    )
    need(
        all(sum(r[g] for r in roles.values()) == base[g] for g in GRADES),
        "role margins",
    )
    need(
        sum(residual["rejected_inputs"]["artifact"].values()) == base["rejected"],
        "v303 refusals",
    )
    stages = {"no_step": "action", "no_operation": "root", "no_object": "root"}
    need(set(counts["inputs_per_reason"]) == set(stages), "stages")
    for location in counts["reasons"]:
        layer, _, reason = location.split("/")
        need(stages.get(reason) == layer, "unexpected layer")
    ven = overlaps(counts["inputs_per_reason"], expanded)
    calls = counts["no_step_alternative"]
    a = counts["inputs_per_reason"]["no_step"]
    possible = [
        i
        for i in range(1, a)
        if i <= calls["rejected"] and a - i <= calls["not_supplied"]
    ]
    need(
        bool(possible) and sum(calls.values()) == counts["layers"]["action"],
        "trial count",
    )
    cause = counts["diagnostics"]
    diag = {
        "contract": sum(v for k, v in cause.items() if k.endswith("/action-contract")),
        "format": cause["root/Upload/artifact-format"],
        "path": sum(v for k, v in cause.items() if k.endswith("workspace-path")),
        "name": cause[
            "root/Upload/artifact-name-expression-unresolved+dynamic-selector"
        ],
        "no_candidate": cause[
            "root/Upload/artifact-upload-selector-domain+upload-presence-unresolved"
        ],
    }
    legacy = sum(
        v
        for k, v in counts["versions"].items()
        if k.split("/")[1] in ("v1", "v2", "v3")
    )
    need(sum(counts["versions"].values()) == diag["contract"], "contract refs")
    need(
        sum(diag.values()) == sum(cause.values()) == counts["layers"]["root"],
        "root positions",
    )
    need(
        sum(spots.values()) == 825
        and sum(counts["layers"].values())
        == sum(counts["reasons"].values())
        == spots["missing"],
        "sites",
    )
    return {
        "inputs": {
            "total": n,
            **{k: base[k] for k in GRADES},
            "incomplete": incomplete,
            "expanded_incomplete": expanded,
        },
        "by_role": roles,
        "references": {
            "any_gap": prior["gaps"],
            "complete_gaps": base["gap"],
            "incomplete_gaps": gaps,
            "incomplete_gaps_by_layer": layers,
            "incomplete_gaps_also_cache": mixed["gaps"] - mixed["complete_with_gaps"],
            "incomplete_without_recorded_gap": incomplete - gaps,
            "expanded_incomplete_without_gap_at_least": expanded - gaps,
        },
        "rejection_first_reason_at_v303": residual["rejected_inputs"]["artifact"],
        "expanded_incomplete_overlaps": ven,
        "composite_inputs_with_rejected_extra_trial": [min(possible), max(possible)],
        "composite_inputs_without_extra_trial": [a - max(possible), a - min(possible)],
        "positions": spots,
        "missing_by_position": {**diag, "composite_step": sum(calls.values())},
        "contract_breakdown": {
            "v1_v2_v3": legacy,
            "remaining": diag["contract"] - legacy,
        },
        "composite_position_breakdown": calls,
    }


def calculate():
    raw = {n: (P.parent / (n + ".json")).read_bytes() for n in FILES}
    out = reconcile(*(json.loads(v, object_pairs_hook=unique) for v in raw.values()))
    return {"source_sha256": {k: sha256(v).hexdigest() for k, v in raw.items()}, **out}


if __name__ == "__main__":
    result = calculate()
    need(
        json.loads((P / "summary.json").read_bytes(), object_pairs_hook=unique)
        == result,
        "published tables",
    )
    print(result["inputs"], result["references"])
    print(
        "possible partitions",
        len(result["expanded_incomplete_overlaps"]["possible_partitions_by_marginals"]),
    )
