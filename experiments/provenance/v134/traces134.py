"""Read a concrete CTL counterexample for a specific object and receiver; never join two traces."""

import sys
from pathlib import Path
from collections import Counter
from copy import deepcopy

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v98"))
from inspect98 import read, emit, require, digest, atom, window

TARGET = "pr_placement"
WRITE = "pr_placement_contents_write"


def evidence(m, plan, states, goal):
    pair = m["run_pair"]
    choices = pair["placements"]
    if "selected" in pair:
        choices = [p for p in choices if p["placed"] == pair["selected"]]
    [placement] = choices
    key = placement["receipt"]
    loc = key["object"]
    [obj] = [o for o in m["objects"] if o["id"] == loc]
    [member] = [
        x
        for x in m["members"]
        if x["object"] == loc and x["relative_path"] == key["relative_path"]
    ]
    [r] = [
        x for x in m["member_receipts"] if x["received"] == placement["member_receipt"]
    ]
    require(all(r[k] == v for k, v in key.items()), "binding")
    a, b = obj["job"], r["job"]
    require(
        m["ir"]["jobs"][a]["run"] == 0
        and m["ir"]["jobs"][b]["run"] == 1
        and not obj["cache"],
        "roles",
    )
    require(
        r["relative_path"] == "sample.txt"
        and r["destination"] == "/workspace/inbox/sample.txt",
        "member",
    )
    if "--trace-lineage" in plan["opts"]:
        args = plan["opts"]
        require(
            args[args.index("--trace-lineage") + 1] == loc + ":sample.txt", "object"
        )
        require(
            args[args.index("--lineage-receipt") + 1] == str(b) + ":" + str(r["step"]),
            "site",
        )
    require(
        all(
            s["event_r0"] == atom("pull_request")
            and s["fork_r0"] == "TRUE"
            and s["event_r1"] == atom("workflow_run")
            and s["pr_placement_context"] == "TRUE"
            for s in states
        ),
        "context",
    )
    last = states[-1]
    before = states[-2]
    store = next(i for i, s in enumerate(states) if s[loc] == "TRUE")
    require(0 < store < len(states) - 1, "order")
    pc = "pc_j" + str(a)
    t = obj["step"]
    require(
        states[store - 1][pc] == "s" + str(t)
        and states[store][f"outcome_j{a}_s{t}"] == atom("success"),
        "save step",
    )
    held = [loc, member["presence"], member["origin"]]
    require(all(s[v] == "TRUE" for s in states[store:-1] for v in held), "held")
    if member.get("source_file"):
        require(states[store - 1][member["source_file"]] == "TRUE", "source file")
    require(
        before["pc_j" + str(b)] == "s" + str(r["step"])
        and last["outcome_j" + str(b) + "_s" + str(r["step"])] == atom("success"),
        "restore step",
    )
    f = placement["file"]
    rising = [
        placement["placed"],
        placement["pr_placed"],
        r["received"],
        r["untrusted"],
        goal,
        TARGET,
    ]
    require(all(s[q] == "FALSE" for s in states[:-1] for q in rising), "first")
    require(
        all(last[q] == "TRUE" for q in rising + [f, f + "_shared", f + "_untrusted"]),
        "delivery",
    )
    auth = last[r["scoped_write"]["contents"]]
    require(auth in ("TRUE", "FALSE") and last[WRITE] == auth, "permission")
    return dict(
        saved=store,
        received=len(states) - 1,
        prior_file=before[f] == "TRUE",
        exit=before[pc],
        permission=auth == "TRUE",
        source=a,
        job=b,
        step=r["step"],
        object=loc,
        other_at_save=any(
            states[store][o["id"]] == "TRUE" for o in m["objects"] if o["id"] != loc
        ),
        opaque=plan["opaque"],
        section=plan["section"],
    )


def tamper(m, plan, states, goal):
    pair = m["run_pair"]
    [p] = [
        p
        for p in pair["placements"]
        if p["placed"] == pair.get("selected", p["placed"])
    ]
    x = p["receipt"]
    [member] = [
        t
        for t in m["members"]
        if t["object"] == x["object"] and t["relative_path"] == x["relative_path"]
    ]
    checks = [
        (0, "fork_r0"),
        (-2, member["presence"]),
        (-2, member["origin"]),
        (-1, p["file"]),
        (-1, p["member_receipt"]),
        (-1, p["pr_placed"]),
        (-1, p["placed"]),
        (-1, WRITE),
    ]
    for i, k in checks:
        mutated = deepcopy(states)
        mutated[i][k] = "FALSE" if mutated[i][k] == "TRUE" else "TRUE"
        try:
            evidence(m, plan, mutated, goal)
        except (ValueError, RuntimeError, AssertionError):
            continue
        raise ValueError("tamper undetected: " + k)
    return len(checks)


def main(root, out, preview):
    src = root / "stage131"
    plan = read(src / "present.json")
    rows = {} if preview else read(src / "present/rows.json")
    if not preview:
        record = read(src / "summary.json")["present"]
        require(
            record["plan"] == digest(src / "present.json")
            and record["rows"] == digest(src / "present/rows.json")
            and plan.keys() == rows.keys(),
            "archive",
        )
    ans = {}
    tampered = Counter()
    for k, r in plan.items():
        if r["setting"] == "off":
            continue
        d = src / "present" / k
        if preview:
            if not (d / "ctl/verify.log").exists() or r["expected"][2] != "reach":
                continue
            levels = r["expected"]
        else:
            row = rows[k]
            require(
                row["status"] in ("match", "difference")
                and row["full"] == row["fast"]["answer"],
                "status",
            )
            levels = row["full"]
            if levels[2] != "reach":
                continue
            require(
                digest(d / "pair.smv") == row["model"]
                and digest(d / "pair.smv.map.json") == row["mapping"]
                and digest(d / "ctl/verify.log") == row["ctl"]["log"],
                "archive",
            )
        m = read(d / "pair.smv.map.json")
        log = (d / "ctl/verify.log").read_text()
        for n, goal in [(2, TARGET), (3, WRITE)]:
            if levels[n] != "reach":
                continue
            st = window(log, goal)
            try:
                result = evidence(m, r, st, goal)
            except Exception:
                print("failed", k, goal, flush=True)
                raise
            ans[k + ":" + goal] = result
            if goal == WRITE and not tampered[r["section"]]:
                tampered[r["section"]] = tamper(m, r, st, goal)
    totals = {}
    for goal in [TARGET, WRITE]:
        subset = [r for k, r in ans.items() if k.endswith(":" + goal)]
        totals[goal] = dict(
            n=len(subset),
            opaque=sum(r["opaque"] for r in subset),
            writer=sum(r["permission"] for r in subset),
            others=sum(r["other_at_save"] for r in subset),
            prior_file=sum(r["prior_file"] for r in subset),
            termination=Counter(r["exit"] for r in subset),
            groups=Counter(r["section"] for r in subset),
        )
    print(totals, tampered)
    if not preview:
        require(
            all(totals[goal]["n"] > 0 for goal in (TARGET, WRITE))
            and sum(tampered.values()) == 24,
            "non-vacuous",
        )
        emit(out / "rows.json", ans)
        emit(
            out / "summary.json",
            dict(total=totals, tampering=tampered, rows=digest(out / "rows.json")),
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), "--preview" in sys.argv)
