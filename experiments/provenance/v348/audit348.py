"""Read-only recount. The v347 input generator is shared; no order graph is imported."""

import json
import sys
from collections import Counter
from itertools import product
from pathlib import Path

from review348 import BIN, SOLVER, check, digest, encode, setup

HERE = Path(__file__).resolve().parent
PIN = "04da2d7db8fe666c20b67a972a32e89dbb204231356154b10d6a2ec9dd3e4020"


def predict(k):
    layout, soft, w = k.split("-")
    reports = {i for i, c in enumerate(layout) if c == "R"}
    hard = {i for i, c in enumerate(soft) if c == "0"}
    a, b = len(reports & hard), len(hard - reports)
    n = layout.count("H")
    # At most one non-tolerated upload per name can occupy that name.
    ok = a <= 1 and b <= 1
    bad = (a > 0 and len(reports) > 1) or (b > 0 and n > 1)
    yes = (ok and w[0] == "1") or (bad and w[1] == "1")
    no = (ok and w[0] == "0") or (bad and w[1] == "0")
    split = w[0] != w[1] and a <= 1 and b == 1 and n > 1
    q = {
        "no_pr_object_available": True,
        "no_pr_object_restored": True,
        "no_pr_artifact_boundary": yes,
        "to_success": ok,
        "to_failure": bad,
        "sender_failed": bad,
        "joint": False,
        "terminal_without_receipt": False,
    }
    for i in reports:
        # Fix this winner. All other reports lose, and the helper race remains free.
        r_lost = bool((reports & hard) - {i})
        q[f"child{i}_success"] = not r_lost and b <= 1
        q[f"child{i}_failure"] = r_lost or (b > 0 and n > 1)
    for stage in ("saved", "sent"):
        branch = split and stage == "saved"
        # Helpers may all precede the first report. Every reachable outcome
        # can therefore be fixed already at a checkpoint entry.
        flags = {
            "": True,
            "_yes": yes,
            "_no": no,
            "_branch": branch,
            "_stuck": False,
            "_only_yes": yes,
            "_only_no": no,
            "_entry_only_yes": yes,
            "_entry_only_no": no,
            "_entry_branch": branch,
            "_entry_stuck": False,
            "_may_block": False,
            "_may_diverge": True,
        }
        q.update({"no_boundary_outcome_" + stage + t: x for t, x in flags.items()})
    return q


def panel():
    sys.path.insert(0, str(HERE.parent / "v347"))
    from reference347 import inputs

    result = json.loads((HERE.parent / "v346/results.json").read_bytes())
    check(
        (result["binary"], result["solver"], result["pin"]) == (BIN, SOLVER, PIN),
        "v346 tools",
    )
    r = {}
    for layout in [
        "RR",
        "RH",
        "RRR",
        "RRH",
        "RHH",
        "HRH",
        "RRRR",
        "RRRH",
        "RRHH",
        "RHHH",
        "HRHR",
    ]:
        for bits in product("01", repeat=len(layout) + 2):
            k = layout + "-" + "".join(bits[:-2]) + "-" + "".join(bits[-2:])
            r[k] = {
                "inputs": {n: digest(x) for n, x in inputs(k).items()},
                "expected": predict(k),
            }
    check(
        len(r) == 480
        and r.keys() == result["rows"].keys()
        and digest(encode(r)) == PIN,
        "v347 registration",
    )
    counts = Counter()
    size = 0
    for k, (bits, *evidence) in result["rows"].items():
        q = r[k]["expected"]
        check(bits == "".join(str(int(q[n])) for n in sorted(q)), k)
        check(
            len(evidence) == 4 and all(len(bytes.fromhex(v)) == 32 for v in evidence), k
        )
        size += len(bits)
        y, z, b = [
            q["no_boundary_outcome_saved_entry_" + s]
            for s in ("only_yes", "only_no", "branch")
        ]
        counts["mixed" if b else "separate" if y and z else "Y" if y else "Z"] += 1
        check(not b or (y and z), k)
    check(
        size == 18400 and counts == {"mixed": 52, "separate": 46, "Y": 191, "Z": 191},
        counts,
    )
    print("v346/347", len(r), size, dict(counts))


def local():
    data = json.loads((HERE / "results.json").read_bytes())
    cases, rows = setup(), data["rows"]
    check(
        data["bin"] == BIN and data["solver"] == SOLVER and cases.keys() == rows.keys(),
        "v348 tools/keys",
    )
    check(len(rows) == len({row["input"] for row in rows.values()}) == 72, "inventory")
    for k, r in rows.items():
        check(r["input"] == digest(encode(cases[k])), k)
        if r["code"]:
            check("answers" not in r and "reason" in r, k)
            continue
        check(
            all(
                len(bytes.fromhex(r[n])) == 32 for n in ("map", "model", "log", "probe")
            ),
            k,
        )
        a = r["answers"]
        keys = {
            "writer",
            "saved",
            "restored",
            "done",
            "failed",
            "ended",
            "to_success",
            "to_failure",
        }
        check(a.keys() == keys | cases[k]["questions"].keys(), k)
        check(all(type(x) is int and x in (0, 1) for x in a.values()), k)
        check(
            a["saved"] and a["ended"] == a["restored"] == (a["done"] or a["failed"]), k
        )
        check(a["done"] == a["to_success"] and a["failed"] == a["to_failure"], k)
        check(a["writer"] == a["to_success" if k.endswith("-10") else "to_failure"], k)
    answered = {k: r["answers"] for k, r in rows.items() if not r["code"]}
    refused = rows.keys() - answered.keys()
    n = sum(map(len, answered.values()))
    check(len(answered) == 60 and len(refused) == 12 and n == 514, "totals")
    print(
        "v348",
        len(rows),
        "compiled",
        len(answered),
        "refused",
        len(refused),
        "checked",
        n,
    )
    contrasts(rows, answered, cases)
    controls(rows, answered, refused)


def contrasts(rows, a, cases):
    direction = Counter()
    for shape, w in product(("parallel", "sequential", "plain", "tail"), ("01", "10")):
        keys = [f"{shape}-{level}-{w}" for level in ("absent", "false", "true")]
        check(all(a[k]["failed"] and not a[k]["done"] for k in keys), keys)
        check(len({rows[k]["model"] for k in keys}) == 1, keys)
        check(
            all(
                ("job-key" in rows[k]["diagnostics"]) == (i != 0)
                for i, k in enumerate(keys)
            ),
            keys,
        )
        check(rows[keys[1]]["map"] == rows[keys[2]]["map"], keys)
        # A model taking job tolerance into account would choose the success reader.
        direction[(a[keys[-1]]["writer"], int(w[0]))] += 1
    check(direction == {(0, 1): 4, (1, 0): 4}, direction)
    print("job true: old -> alternate", dict(direction))

    flips = Counter()
    for shape, attr in product(
        ("parallel", "sequential"), ("failure", "success", "guard", "cache", "selector")
    ):
        status = attr in ("failure", "success")
        prefix = "alias" if status else "out"
        x, y = [f"{prefix}-{shape}-{name}-{attr}" for name in ("marker", "index2")]
        check(
            {
                **cases[x],
                "source.yml": cases[x]["source.yml"].replace("marker", "index2"),
            }
            == cases[y],
            x,
        )
        check(a[x]["writer"] == int(attr in ("success", "guard")), x)
        if status:
            for key, step in ((x, "s3"), (y, "s2")):
                check(rows[key]["s4_guard_sources"] == ["outcome_j0_" + step], key)
                check(
                    a[key]["same_prefix"]
                    and rows[key]["diagnostics"] == ["cache-inventory-closed"],
                    key,
                )
            flips[(a[x]["writer"], a[y]["writer"])] += 1
        elif attr == "selector":
            check("no-object-candidate" in rows[y]["reason"], y)
        else:
            check(
                a[y]["to_failure"]
                and a[y]["to_success"]
                and "expression" in rows[y]["diagnostics"],
                y,
            )
    check(flips == {(1, 0): 2, (0, 1): 2}, flips)
    print("status: marker -> index2", dict(flips))


def controls(rows, a, refused):
    unsupported = {
        k for k in refused if "unsupported-step-scheduling" in rows[k]["reason"]
    }
    check(len(unsupported) == 9 and "before-id" in unsupported, "rejections")
    check("assume_upload_input_at" in rows["assume-wrong"]["reason"], "bad site")
    check(not a["two-groups"]["out_of_order"] and a["two-groups"]["all_saved"], "join")
    check(
        not a["two-groups-skipped"]["late"] and a["two-groups-skipped"]["failed"],
        "skip",
    )
    check(
        a["sequential-prefix"]["joined"] and not a["sequential-prefix"]["wrong_winner"],
        "prefix",
    )
    check(a["cache-post"]["cache_saved"] and a["cache-post"]["at_post"], "cache")
    check(
        a["redeploy"]["new"] and not (a["redeploy"]["both"] or a["redeploy"]["old"]),
        "overwrite",
    )
    for k in ("step-true", "single-child", "after-conclusion", "no-conflict"):
        check(a[k]["done"] and not a[k]["failed"], k)
    check(
        a["after-outcome"]["lost_and_failed"]
        and not a["after-outcome"]["won_and_failed"],
        "outcome",
    )
    check("artifact-collection-ids" in rows["after-id"]["diagnostics"], "v4 exclusion")
    for k in ("after-id-v8", "after-id-v8-warn"):
        check(
            a[k]["issued_winner"]
            and a[k]["unissued_loser"]
            and not a[k]["wrong_issue"],
            k,
        )
        check(a[k]["failed"] == int(k == "after-id-v8"), k)
    for k in ("assume-present", "assume-none", "assume-child"):
        check(
            a[k]["half"]
            and not a[k]["other_saved"]
            and a[k]["ended"] == int(k == "assume-none"),
            k,
        )
    check(a["duplicate-read"]["failed"] and a["duplicate-read"]["done"], "duplicate id")
    print("ordering, output, missing child and rejections checked")


if __name__ == "__main__":
    panel()
    local()
