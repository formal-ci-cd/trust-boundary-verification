"""Read v316 byte-pinned synthetic models. Never rewrite an SMV or run a solver."""

import json
import re
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

TARGET = "no_denied_outcome_saved_entry_only_no"
END = " in {done, failed, skipped, cancelled}"
TOKEN = re.compile(r"\b[A-Za-z_]\w*\b")


def need(value, why):
    if not value:
        raise ValueError(why)


TEMPLATES = {
    "free": "7843b92c7d2433359f2e982acdadfef48942207dc21c766283f5c03656b01f31",
    "dependent": "69d189fca5f70105b800f1fb2c39074aa4f4fbc478767f9eaa090abdd7c3e29e",
}


def core_gate(line, n):
    # For the emitted syntax only. Follow the first actor literal to its enclosing conjunctions.
    head = line.strip()
    if head in {f"cancel_job = {j} : TRUE;" for j in (1, n + 1)}:
        return True
    prefix, _, tail = head.partition("actor = ")
    if not re.fullmatch(
        r"\(+(?:TRUE & |\(pr_placement_context & object_2 & object_2_untrusted & TRUE\) & \(+)?",
        prefix,
    ):
        return False
    if not re.match(rf"(?:1|{n + 1}) & pc_j", tail):
        return False
    depth = limit = prefix.count("(") - prefix.count(")")
    for ch in tail:
        if ch == "(":
            depth += 1
        if ch == ")":
            depth -= 1
            limit = min(depth, limit)
        if depth == limit and ch in "|<>":
            return False
        if not depth and ch == ":":
            return True
    return False


def inspect(s, m, n, chain):
    jobs = m["ir"]["jobs"]
    need(len(jobs) == n + 1 and len(m["object_receipts"]) == 4, "counts")
    need(
        [o["object"] for o in m["object_receipts"]]
        == [f"object_{j}" for j in range(4)],
        "candidates",
    )
    rule = m["run_pair"]["denied_artifact_route"]
    need(
        rule["object"] == "object_2"
        and rule["history"] == "object_receipt_2_pr_restored",
        "target",
    )
    need(m["disable_cancel_input"] and m["require_artifact_selection"], "options")
    variables = m["variables"]
    decls = dict(re.findall(r"^  (\w+) : (.+);$", s, re.MULTILINE))
    need(decls == {k: v["domain"] for k, v in variables.items()}, "declarations")
    defs = dict(re.findall(r"^  (\w+) := (.+);$", s, re.MULTILINE))
    updates = dict(
        re.findall(
            r"^  next\((\w+)\) := case\n(.*?)^  esac;", s, re.MULTILINE | re.DOTALL
        )
    )
    init = dict(re.findall(r"^  init\((\w+)\) := (.+);$", s, re.MULTILINE))
    need(
        updates.keys()
        == init.keys()
        == {k for k, v in variables.items() if v["kind"] == "VAR"},
        "state",
    )
    props = dict(re.findall(r"^CTLSPEC NAME (\w+) := (.+);$", s, re.MULTILINE))
    need(props == m["properties"] and TARGET in props, "queries")
    roots = {k: v for k, v in props.items() if k.startswith("no_denied_")}
    need(len(roots) == 29, "property count")
    need(
        not re.search(
            r"^(FAIRNESS|JUSTICE|COMPASSION|INVAR|PROCESS|CONSTRAINT)", s, re.MULTILINE
        ),
        "unsupported",
    )
    transitions = set(re.findall(r"^TRANS (.*)$", s, re.MULTILINE))
    need("cancel_job = 0" in transitions and len(transitions) == 2 * n + 5, "cancel")
    need(decls["actor"] == decls["cancel_job"] == f"0..{n + 1}", "actor range")
    checks = {}
    positions = {job["id"]: j for j, job in enumerate(jobs)}
    need(
        set(positions) == {"build", "inspect"} | {f"report{i}" for i in range(1, n)},
        "ids",
    )
    need(positions["build"] == 0 and positions["inspect"] == n, "indices")
    for j in range(1, n):
        info = jobs[j]
        i = int(info["id"].removeprefix("report"))
        prior = chain and i > 1
        need(
            (info["id"], info["needs"], info["condition"], len(info["steps"]))
            == (f"report{i}", [f"report{i - 1}"] if prior else [], "", 2),
            "helper",
        )
        need(m["objects"][j + 3]["name"] == f"report-{i}", "name")
        pc = f"pc_j{j}"
        transitions.remove(
            f"actor = {j + 1} -> ({pc} = waiting | {pc} = s0 | {pc} = s1)"
        )
        transitions.remove(f"cancel_job = {j + 1} -> !({pc}" + END + ")")
        need(f"actor = {j + 1} & {pc} = s1" in updates["untrusted_saved"], "observer")
        names = [f"{k}_j{j}" for k in ("pc", "cancelled", "had_failure")]
        need([init[x] for x in names] == ["waiting", "FALSE", "FALSE"], "init")
        fragment = "".join(updates[x] for x in names)
        for old, new in [
            (f"actor = {j + 1} ", "actor = H "),
            (f"cancel_job = {j + 1} ", "cancel_job = H "),
        ]:
            fragment = fragment.replace(old, new)
        fragment = re.sub(rf"_j{j}(?!\d)", "_jH", fragment)
        if prior:
            predecessor = positions[info["needs"][0]]
            fragment = fragment.replace(f"pc_j{predecessor} ", "pc_jP ")
        form = "dependent" if prior else "free"
        digest = sha256(fragment.encode()).hexdigest()
        need(digest == TEMPLATES[form], form)
        checks[form] = digest
    # Only compare dependencies of the queried observations and the legal input constraints.
    barrier = " & ".join(f"pc_j{j}" + END for j in range(n))
    ended = {
        t: " | ".join(f"pc_j{j} = {t}" for j in range(n))
        for t in ("failed", "cancelled")
    }
    expressions = {**defs, **updates}
    for k in ("denied_outcome_end", "denied_outcome_sent", f"pc_j{n}"):
        v = expressions[k]
        need(v.count(barrier) == (4 if k == f"pc_j{n}" else 1), "barrier")
        v = v.replace(barrier, "pc_j0" + END + " & AUX_DONE")
        if k == f"pc_j{n}":
            for status, clause in ended.items():
                need(v.count(clause) == 2, status)
                v = v.replace(clause, f"pc_j0 = {status}")
        expressions[k] = v
    pending = {
        **roots,
        "TRANS": "\n".join(sorted(transitions)),
        "INIT": "\n".join(re.findall(r"^INIT (.*)$", s, re.MULTILINE)),
    }
    active = {}
    symbols = variables.keys() | expressions.keys()
    while pending:
        k, v = pending.popitem()
        if k in active:
            continue
        active[k] = v
        for symbol in set(TOKEN.findall(v)) & symbols:
            pending[symbol] = expressions.get(symbol, "")
    blob = "\n".join(active.values())
    need("untrusted_saved" not in active and "AUX_DONE" in blob, "projection")
    need(not any(0 < int(i) < n for i in re.findall(r"_j(\d+)", blob)), "auxiliary job")
    need(
        not any(int(i) > 3 for i in re.findall(r"object_(\d+)", blob)),
        "auxiliary object",
    )
    need(set(re.findall(r"actor = (\d+)", blob)) == {"0", "1", str(n + 1)}, "actor")
    choice = f"choice_j{n}_s0"
    need(
        decls[choice] == f"0..{n + 3}"
        and set(re.findall(choice + r" = (\d+)", blob)) == set("1234"),
        "selector",
    )
    need(
        len(active) == 84
        and Counter(variables[k]["kind"] for k in variables.keys() & active.keys())
        == {"VAR": 17, "IVAR": 6, "FROZENVAR": 16},
        "dependency count",
    )
    for k in active.keys() & updates.keys():
        block = updates[k]
        need(block.endswith(f"    TRUE : {k};\n"), "self fallback")
        for line in block.splitlines()[:-1]:
            need(core_gate(line, n), "idle guard")
    core = {
        k: (
            v,
            init.get(k),
            decls.get(k) if k not in (choice, "actor", "cancel_job") else "input",
        )
        for k, v in active.items()
    }
    raw = json.dumps(core, sort_keys=True)
    raw = re.sub(rf"_j{n}(?!\d)", "_jR", raw)
    raw = re.sub(rf"(actor|cancel_job) = {n + 1}(?!\d)", r"\1 = READER", raw)
    return {
        "templates": checks,
        "dependencies": len(active),
        "core": sha256(raw.encode()).hexdigest(),
    }


def audit(base, extra):
    sys.path.insert(0, "experiments/provenance/v316")
    from scale316 import PIN, frozen, registry, sha

    reg = registry()
    need(sha(frozen(reg)) == PIN, "pinned panel")
    cores = {}
    counts = Counter()
    pairs = {}
    for key, row in sorted(reg.items()):
        case = base / key
        n, chain, kind = row["args"]
        need(
            all(sha((case / p).read_bytes()) == h for p, h in row["hashes"].items()),
            "input",
        )
        model = (case / "pair.smv").read_bytes()
        mapping = (case / "pair.smv.map.json").read_bytes()
        if extra and (extra / key).exists():
            need(
                (extra / key / "pair.smv").read_bytes() == model
                and (extra / key / "pair.smv.map.json").read_bytes() == mapping,
                "extra",
            )
            counts["extra_equal"] += 1
        result = inspect(model.decode(), json.loads(mapping), n, chain)
        need(cores.setdefault(kind, result["core"]) == result["core"], "core")
        pairs[key] = [sha(model), sha(mapping)]
        counts["panels"] += 1
        counts["helpers"] += n - 1
        counts["dependent"] += n - 2 if chain else 0
    need(len(set(cores.values())) == 2 and counts["panels"] == 20, "inventory")
    return {"cores": cores, "counts": counts, "pairs": pairs}


def negatives(s, m):
    trials = [
        ("TRANS cancel_job = 0", "TRANS cancel_job = 1"),
        ("init(had_failure_j1) := FALSE", "init(had_failure_j1) := TRUE"),
        ("actor = 2 & pc_j1 = waiting", "actor = 1 & pc_j1 = waiting"),
        (
            "denied_artifact_restored := object_receipt_2_pr_restored",
            "denied_artifact_restored := untrusted_saved",
        ),
        ("denied_outcome_end := ((pc_j0" + END, "denied_outcome_end := ((pc_j1" + END),
        ("actor = 1 & pc_j0 = s5) &", "actor = 1 & pc_j0 = s5) |"),
    ]
    for old, new in trials:
        changed = s.replace(old, new)
        need(changed != s, "mutant missing")
        try:
            inspect(changed, m, 10, True)
        except ValueError:
            continue
        raise ValueError(old)
    return len(trials)


if __name__ == "__main__":
    d = Path(sys.argv[1])
    if len(sys.argv) == 2 and (d / "example.smv").exists():
        output = inspect(
            (d / "example.smv").read_text(),
            json.loads((d / "map.json").read_bytes()),
            10,
            True,
        )
        s = (d / "example.smv").read_bytes()
        mapping = (d / "map.json").read_bytes()
        expected = json.loads(Path(__file__).with_name("checks.json").read_bytes())
        need(
            [sha256(x).hexdigest() for x in (s, mapping)]
            == expected["pairs"]["10-chain-R"],
            "pins",
        )
        need(output["core"] == expected["cores"]["R"], "core")
        output["mutants"] = negatives(s.decode(), json.loads(mapping))
    else:
        output = audit(d, Path(sys.argv[2]) if len(sys.argv) == 3 else None)
    print(json.dumps(output, sort_keys=True, indent=2))
