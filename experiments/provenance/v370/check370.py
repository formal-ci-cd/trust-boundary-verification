"""Post-hoc comparison to explicit ordered launches, using saved results only."""

import json
from collections import Counter
from pathlib import Path

from names370 import names
from review370 import BIN, SOLVER, cases, check, digest, encode

HERE = Path(__file__).resolve().parent
PIN = "9c36be5967c6a966c7eea71efa5d69e6b3b05f534d18cf3df8d14ba54ec47b07"
NAME_PIN = "40ab469ebac81bf3cd34ed297612353292884731725cf9159782ab63162b6786"


def dispatch(race, soft, absent, blocked):
    """Index 1 is foreground. U unstarted, R running, S saved, H/T hard/soft
    failure, W empty success, K skipped. Only a failed foreground stops launch.
    """
    count = 3 if race else 4
    initial = "U" * count
    seen = {initial}
    todo = [initial]
    while todo:
        s = todo.pop()

        def put(i, x, current=s):
            new = current[:i] + x + current[i + 1 :]
            if new not in seen:
                seen.add(new)
                todo.append(new)

        if "U" in s and s[1] != "R":
            put(s.index("U"), "K" if s[1] == "H" else "R")
        for i, x in enumerate(s):
            if x != "R" or i == blocked:
                continue
            collision = race and i < 2 and s[1 - i] == "S"
            if collision or (not race and i == 1):
                put(i, "T" if soft[i] else "H")
            elif i == absent:
                put(i, "W")
            else:
                put(i, "S")
    return seen


def oracle(key):
    group, label, mode = key.split("-")
    race = group == "race"
    soft = [c == "1" for c in label] if race else [False, label == "soft"]
    absent = 2 if group == "assume" else None
    blocked = {"front": 1, "late": 2}.get(mode)
    reached = set()
    states = dispatch(race, soft, absent, blocked)
    for s in states:
        waiting = "U" in s or "R" in s
        report = s[2 if race else 0] == "S"
        raw = s[1] in "HT"
        yes = {
            "saved": report,
            "ended": not waiting,
            "done": not waiting and "H" not in s,
            "failed": not waiting and "H" in s,
            "restored": not waiting and report,
            "no_restore": not waiting and not report,
            "to_success": not waiting and report and "H" not in s,
            "to_failure": not waiting and report and "H" in s,
        }
        yes["writer"] = yes["to_failure"]
        if race:
            yes.update(
                old_then_skip=not waiting
                and s[0] == "S"
                and s[2] == "K"
                and not report,
                old_then_save=not waiting and s[0] == "S" and report,
                front_then_save=not waiting and s[1] == "S" and report,
                early_effect=s[1] in "UR" and s[2] in "RS",
                raw_failure_before_late=raw and s[2] in "UR" and waiting,
                writer_without_report=yes["writer"] and not report,
                sender_failure_without_report=yes["failed"] and not report,
                both_helpers=s[:2] == "SS",
            )
        elif group == "ids":
            # All executed ID-issuing uploads have a known nonempty file.
            # The post-join download uses the nonempty first ID and digest warning.
            yes.update(
                issued_before_join=waiting and report,
                not_issued_after_join=not waiting and not report,
                late_id=s[2] == "S",
                wrong_late_id=False,
                read_after_wait=not waiting and report,
                skipped_seen=not waiting and s[2] == "K",
                skipped_not_seen=not waiting and s[2] != "K",
            )
        else:
            yes.update(
                pending_first=s[0] == "R" and raw,
                unpropagated_failure=raw and waiting,
                preempt=s[1] in "UR" and any(v in "RS" for v in s[2:]),
                late_ready=s[3] == "R",
                late_attempted=any(v in "SHTW" for v in s[2:]),
                late_saved="S" in s[2:],
                both_skipped=not waiting and report and s[2:] == "KK",
                reverse_skip=s[2] in "UR" and s[3] == "K",
                forward_skip=s[3] in "UR" and s[2] == "K",
            )
            if group == "assume":
                yes.update(
                    late_empty=s[2] == "R",
                    missing_late_attempted=s[2] == "W",
                    last_saved=s[3] == "S",
                )
        reached.update(n for n, ok in yes.items() if ok)
        check(not (raw and s[0] == "U"), "foreground overtook launch")
    return reached, set(yes)


def read(path, inputs, pin):
    data = json.loads((HERE / path).read_bytes())
    rows = data["rows"]
    check(digest(encode(inputs)) == pin and rows.keys() == inputs.keys(), "cohort")
    check(data["bin"] == BIN and data["solver"] == SOLVER, "binary")
    for k, r in rows.items():
        check(r["input"] == digest(encode(inputs[k])), k)
        if r["code"]:
            check("answers" not in r and r["code"] == 1, k)
            continue
        check(
            all(
                len(bytes.fromhex(r[n])) == 32 for n in ("log", "map", "probe", "model")
            ),
            k,
        )
        check(all(type(v) is int and v in (0, 1) for v in r["answers"].values()), k)
    return rows


def check_group(k, r):
    race = k.startswith("race-")
    n = 3 if race else 4
    group = r["group"]
    tail = 2 if k.startswith("ids-") else int(k.startswith("tail-"))
    positions = list(range(n + 1)) + list(range(n + 2, n + 2 + tail))
    check(r["origin"] == [f"[{i}]" for i in positions], k)
    join = (
        {"kind": "implicit"}
        if k.endswith("-implicit")
        else {"kind": "wait" if k.endswith("-reverse") else "wait-all", "step": n + 1}
    )
    check(group == {"count": n, "first": 1, "foreground_mask": 2, "join": join}, k)


def audit():
    rows = read("results.json", cases(), PIN)
    mismatches = []
    counts = Counter()
    hashes = set()
    for k, r in rows.items():
        if k.startswith("reject-") or k == "tail-compressed":
            reason = (
                "assume_upload_input_at"
                if k == "tail-compressed"
                else "unsupported-step-scheduling"
            )
            check(r["code"] == 1 and reason in r["reason"], k)
            continue
        check_group(k, r)
        a = r["answers"]
        hashes.add(r["model"])
        counts[k.split("-")[0]] += len(a)
        if k.startswith("tail-"):
            expected = {"saved", "at_tail"}
            if k == "tail-free":
                expected.update(("ended", "done", "restored", "to_success"))
            check(len(a) == 10 and {t for t, v in a.items() if v} == expected, k)
            continue
        expected, labels = oracle(k)
        check(labels == a.keys(), k)
        mismatches.extend((k, n, a[n]) for n in labels if a[n] != int(n in expected))
        if k.endswith(("-implicit", "-reverse")):
            prior = rows[k.rsplit("-", 1)[0] + "-all"]
            check(all(r[t] == prior[t] for t in ("answers", "model", "probe")), k)
    witness = {
        "late-hard-all",
        "late-hard-reverse",
        "late-hard-implicit",
        "assume-hard-free",
        "assume-hard-late",
    }
    check(set(mismatches) == {(k, "reverse_skip", 1) for k in witness}, mismatches)
    check(sum(counts.values()) == 522 and len(hashes) == 16, "inventory")
    print(
        "matched against dispatch (except 20 separate tail controls)",
        sum(counts.values()) - 20 - len(mismatches),
        "of",
        sum(counts.values()) - 20,
    )
    print("counts", dict(counts), "differences", mismatches)
    extra = read("name-results.json", names(), NAME_PIN)
    for k, r in extra.items():
        check(
            r["diagnostics"] == ["cache-inventory-closed"]
            and r["answers"]["joint_write"]
            and r["answers"]["both_saved"],
            k,
        )
    print(
        "literal-name controls",
        len(extra),
        sum(len(r["answers"]) for r in extra.values()),
    )


if __name__ == "__main__":
    audit()
