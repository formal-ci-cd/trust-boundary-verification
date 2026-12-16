"""Audit the nested subject sets. Keep direct checks, exploratory runs and witnesses separate."""

import hashlib
import json
import re
import sys
import tarfile
from collections import Counter
from pathlib import Path

from check_models import digest, require

# isort: split
from cohort import lines, load


def compare_rounds(root):
    a, b = [lines(root / v / "rows.jsonl") for v in ("c4", "c5")]
    require(len(a) == len(b) == 500, "incomplete rounds")
    for x, y in zip(a, b, strict=True):
        for r in (x, y):
            r["after"].pop("seconds", None)
        require(
            all(x.get(k) == y.get(k) for k in ("id", "sha", "solver", "after")),
            "changed translation",
        )
    for name in ("initial.json", "decomposition.json"):
        require(load(root / "c4" / name) == load(root / "c5" / name), "changed checks")
    return len(a)


def report(root, guide, out):
    old = Path("outputs/provenance-v4")
    v = root / "c4"
    initial = load(v / "initial.json")
    previous = load(old / "xeon/final.json")
    limited = load(guide / "answers.json")
    total = {"unchanged_final_round": compare_rounds(root)}
    links = load(guide / "links.json")
    proofs = load(root / "strength/results.json")["claims"]
    focused = load(root / "focus/answers.json")
    folded = load(root / "fold/answers.json")
    narrow = load(root / "narrow/answers.json")
    require(set(narrow) == {"object", "small"}, "partial observations")
    audit = load(root / "fold/audit.json")
    require(set(folded) == set(audit) == {"save", "object", "small"}, "reduced cohort")
    consumed = set()
    used = set()
    require(
        initial["member"].keys() <= initial["object"].keys() <= initial["save"].keys(), "groups"
    )
    live = {}
    for kind, rows in initial.items():
        group = "save" if kind == "save" else "member"
        deeper = load(v / "retry" / group / "answers.json")
        prior = load(old / "extra" / group / "outcomes.json")
        guide_answers = limited[group]
        require(guide_answers.keys() == deeper.keys(), "different subjects")
        combinations = Counter()
        combined = Counter()
        baseline = Counter()
        trial = Counter()
        pairs = Counter()
        change = Counter()
        longer = load(root / "long" / group / "answers.json")
        extra = Counter()
        later = Counter()
        first = []
        missing = Counter()
        for i, r in rows.items():
            reason = None
            key = str(int(i) + 1000) if kind == "member" else i
            status = r["existence"]
            original = previous[kind].get(i, {}).get("existence", "new")
            if original == "unknown" and prior.get(key, {}).get("status") == "present":
                original = "present"
            if r["exit"] == 124:
                require(status == "unknown", "timeout as answer")
            if status == "unknown" and r["invariant"] == "proved":
                a = deeper[key]
                b = guide_answers[key]
                require(a["model"] == r["model"], "model change")
                trial[(a["status"], b["status"])] += 1
                pairs[(a["exit"], b["exit"])] += 1
                if a["status"] == "present":
                    status = "present"
                if b["status"] == "present" and status == "unknown":
                    status = "present"
                late_timeout = False
                if key in longer:
                    rec = longer[key]
                    require(
                        status == "unknown" and rec["model"] == links[group + "-" + key]["new"],
                        "wrong extension",
                    )
                    used.add((group, key))
                    extra[rec["status"]] += 1
                    late_timeout = rec["exit"] == 124
                    if rec["status"] == "present":
                        require(rec["exit"] == 0, "incomplete run")
                        status = "present"
                        if kind != "save":
                            first.append(rec["first"])
                if status == "unknown":
                    reason = (
                        "timed-out"
                        if late_timeout or a["exit"] == 124 or b["exit"] == 124
                        else "bounded"
                    )
            elif status == "unknown":
                reason = "initial-or-order-unanswered"
            if reason == "bounded":
                proof = proofs[kind]
                require(
                    proof["result"] == "true"
                    and proof["base"] == r["model"]
                    and status == "unknown",
                    "incorrect induction link",
                )
                require(kind not in consumed, "repeated proof")
                consumed.add(kind)
                later["proved_absent"] += 1
                status = "absent"
            elif reason:
                name = f"{kind}-{i}"
                execution = focused[name]
                require(execution["model"] == r["model"] and status == "unknown", "different input")
                consumed.add(name)
                later["specialized_" + execution["status"]] += 1
                label = "small" if name == "object-328" else kind
                last = folded[label]
                require(
                    last["base"] == r["model"]
                    and audit[label]["input"] == execution["reduced"]
                    and last["model"] == audit[label]["result"]
                    and last["stats"] == audit[label]["stats"],
                    "reduction drift",
                )
                later["folded_" + last["status"]] += 1
                if label in narrow:
                    obs = narrow[label]
                    require(
                        obs["base"] == last["model"] and obs["after"] == 2, "different projection"
                    )
                    later["narrow_" + obs["status"]] += 1
                if execution["status"] == "present":
                    require(execution["exit"] == 0, "interrupted witness")
                    status = "present"
                elif last["status"] == "present":
                    require(last["exit"] == 0, "interrupted reduced witness")
                    status = "present"
                elif label in narrow and narrow[label]["status"] == "present":
                    require(narrow[label]["exit"] == 0, "interrupted projection")
                    status = "present"
                else:
                    missing[reason] += 1
            baseline[original] += 1
            combined[status] += 1
            change[original + " to " + status] += 1
            combinations[r["invariant"] + " / " + status] += 1
        total[kind] = {
            "n": len(rows),
            "previous": baseline,
            "initial": Counter(r["existence"] for r in rows.values()),
            "invariant": Counter(r["invariant"] for r in rows.values()),
            "initial_exits": Counter(r["exit"] for r in rows.values()),
            "reuse": Counter(
                "prior" if r["archive"].startswith("provenance-v4") else "current"
                for r in rows.values()
            ),
            "extensions": {a + " / " + b: n for (a, b), n in trial.items()},
            "longer": extra,
            "additional_checks": later,
            "longer_receipt_depths": sorted(first),
            "extension_exit_pairs": {str(a) + " / " + str(b): n for (a, b), n in pairs.items()},
            "combined": combined,
            "joint": combinations,
            "changes": change,
            "unresolved": missing,
        }
        print(kind, dict(combined), dict(trial), dict(missing))
        require(
            sum(combined.values()) == len(rows) and combined["unknown"] == sum(missing.values()),
            "counts",
        )
    require(
        used == {(g, k) for g in limited for k in load(root / "long" / g / "answers.json")},
        "unmatched extension",
    )
    require(consumed == set(proofs) | set(focused), "missing final check")
    for i, r in initial["save"].items():
        oldrow = previous["save"][i]
        if oldrow["existence"] != "absent" or r["existence"] != "present":
            continue
        p = Path("outputs") / r["archive"] / "save.tgz"
        with tarfile.open(p) as t:
            raw = t.extractfile("./" + i + "/solver.log").read()
        require(hashlib.sha256(raw).hexdigest() == r["sha"], "log mismatch")
        states = raw.decode().split("LIVE")[-1].split("-> State: ")[1:]
        seen = {}
        for block in states[:-1]:
            seen.update(re.findall(r"^ +(\w+) = (\S+)\s*$", block, re.MULTILINE))
        live[len(live)] = {
            "transitions": len(states) - 1,
            "active_remainders": sum(
                v == "TRUE" and k.startswith("cache_other_j") for k, v in seen.items()
            ),
        }
    total["save_flips"] = list(live.values())
    total["extension_manifests"] = {
        p.name + "/" + g: digest(p / g / "SHA256SUMS")
        for p in [v / "retry", guide, root / "long"]
        for g in ["save", "member"]
    }
    total["decomposition"] = load(v / "decomposition.json")
    total["extension_manifests"].update(
        {"focus/" + g: digest(root / "focus" / g / "SHA256SUMS") for g in ["save", "object"]}
    )
    total["extension_manifests"].update(
        {"fold/" + g: digest(root / "fold" / g / "SHA256SUMS") for g in folded}
    )
    total["folded"] = {
        name: {
            **check,
            "status": folded[name]["status"],
            "first": folded[name]["first"],
            "exit": folded[name]["exit"],
        }
        for name, check in audit.items()
    }
    total["extension_manifests"].update(
        {"narrow/" + g: digest(root / "narrow" / g / "SHA256SUMS") for g in narrow}
    )
    total["observers"] = {
        name: {k: v for k, v in check.items() if k != "seconds"} for name, check in narrow.items()
    }
    out.write_text(json.dumps(total, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    report(*map(Path, sys.argv[1:]))
