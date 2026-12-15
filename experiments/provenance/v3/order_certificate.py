"""Check a sufficient syntactic condition on the emitted SMV, not arbitrary NuSMV syntax.
The source-success implication is discharged separately by the SAT induction trial.
"""

from collections import Counter
from pathlib import Path
import re
import sys

from consistency_audit import validate
from cohort_v3 import load, digest
from levels import save


def source_factor(expr, name):
    """Only allow a final positive object factor of the outer conjunction."""
    if not re.fullmatch(r"object_[0-9]+", name):
        return False
    if not re.fullmatch(r"\(.+ & " + name + r"(?: & choice_j\d+_s\d+ = \d+)?\)", expr):
        return False
    depth = 0
    for match in re.finditer(
        r"[()]|<->|->|[|?;:]|\b(?:xor|xnor|case|esac)\b|\b" + name + r"\b", expr
    ):
        tok = match[0]
        if tok == "(":
            depth += 1
        elif tok == ")":
            depth -= 1
            if depth < 0 or depth == 0 and match.end() != len(expr):
                return False
        elif depth == 1 and tok != name:
            return False
    # A suffix hidden inside nested brackets would require further closing parentheses.
    return depth == 0


def history(name, block):
    entries = block.splitlines()
    validate(entries and entries[-1] == "    TRUE : " + name + ";", "no persistence")
    guards = []
    for row in entries[:-1]:
        validate(row.startswith("    ") and row.endswith(" : TRUE;"), "unexpected update")
        guards.append(row[4 : -len(" : TRUE;")])
    validate(guards, "empty history")
    return guards


def certify(text, baseline, n):
    validate(baseline.endswith("\n"), "baseline format")
    known = {
        k: t
        for k, t in re.findall(
            r"\((object_\d+) & !\((outcome_j\d+_s\d+) = v73756363657373\)\)", baseline
        )
    }
    validate(len(known) > 0, "no producer")
    mapping = re.findall(r"\((object_receipt_\d+) & !v3_seen_(object_\d+)\)", text)
    validate(len(mapping) == n and len(dict(mapping)) == n, "ambiguous observation")
    origin = dict(mapping)
    from objects import join

    terms = [
        "v3_not_inductive",
        *(f"({r} & !v3_seen_{o})" for r, o in mapping),
        "!(transfer <-> v3_received)",
    ]
    validate(
        re.findall(r"^  v3_wrong_order := (.+);$", text, re.M) == [join(terms)], "wrong property"
    )
    saved = Counter(
        re.findall(
            r"^  init\(v3_seen_object_\d+\) := FALSE;\n  next\(v3_seen_object_\d+\) := [^\n]+;$",
            text,
            re.M,
        )
    )
    validate(sum(saved.values()) == len(set(origin.values())), "unexpected history")
    for source in set(origin.values()):
        flag = "v3_seen_" + source
        validate(source in known, "missing producer result")
        expected = f"  init({flag}) := FALSE;\n  next({flag}) := {flag} | ({source} & {known[source]} = v73756363657373);"
        validate(saved[expected] == 1, "wrong historical state")
    counts = Counter(re.findall(r"^  init\((\w+)\) := FALSE;$", text, re.M))
    blocks = re.findall(
        r"^  next\((transfer|object_receipt_\d+)\) := case\n((?:    [^\n]*\n)+)  esac;", text, re.M
    )
    validate(
        len(blocks) == n + 1 and set(dict(blocks)) == set(origin) | {"transfer"}, "transition keys"
    )
    base = Counter()
    traced = Counter()
    for name, block in blocks:
        validate(counts[name] == 1, "wrong initial value")
        guards = history(name, block)
        if name == "transfer":
            base.update(guards)
        else:
            validate(all(source_factor(g, origin[name]) for g in guards), "source guard not proved")
            traced.update(guards)
    validate(base == traced, "missing or duplicated transfer")
    (formula,) = re.findall(r"^  v3_received := (.+);$", text, re.M)
    validate(formula == join(list(origin)), "union drift")
    return len(origin), sum(traced.values())


def provenance(text):
    """Check positive, persistent histories, independently of guard satisfiability."""
    origin = dict(re.findall(r"\((object_receipt_\d+) & !v3_seen_(object_\d+)\)", text))
    validate(origin, "no channels")
    blocks = re.findall(
        r"^  next\((untrusted_transfer|object_receipt_\d+(?:_untrusted)?)\) := case\n((?:    [^\n]*\n)+)  esac;",
        text,
        re.M,
    )
    indexed = {name: history(name, block) for name, block in blocks}
    initial = Counter(re.findall(r"^  init\((\w+)\) := FALSE;$", text, re.M))
    required = {name + "_untrusted" for name in origin} | {"untrusted_transfer"}
    validate(
        len(indexed) == len(blocks) and set(indexed) == required | set(origin), "missing provenance"
    )
    validate(all(initial[name] == 1 for name in required), "initial provenance")
    expected = Counter()
    for name, source in origin.items():
        terms = Counter("(" + guard + " & " + source + "_untrusted)" for guard in indexed[name])
        validate(terms == Counter(indexed[name + "_untrusted"]), "different provenance")
        expected.update(terms)
    validate(expected == Counter(indexed["untrusted_transfer"]), "different global origin")
    return sum(expected.values())


def run(root):
    from objects import project
    from consistency_audit import summarize, inductive
    from consistency_followup import retry

    totals, original = summarize(root / "invariants", root / "save-traces.tgz")
    results, proofs = inductive(root, totals, original)
    validate(results == load(Path(__file__).with_name("consistency-results.json")), "proof drift")
    proved = {x["id"] for x in proofs if x["combined"] == "proved"}
    (pending,) = [x for x in proofs if x["combined"] == "unknown"]
    validate(retry(root, root / "strength", pending)["status"] == "proved", "retry failed")
    proved.add(pending["id"])
    validate(
        digest(root / "whole/SHA256SUMS")
        == "7f647755c6e8b6d26f3803253eaaed1c467797d0a04adfc5ffa0a56f99fec2e8",
        "observer manifest",
    )
    pins = {
        name: h
        for h, name in (
            line.split() for line in (root / "whole/SHA256SUMS").read_text().splitlines()
        )
    }
    rows = load(root / "whole/records.json")
    validate([row["id"] for row in rows] == [x["id"] for x in proofs], "different cohort")
    validate(
        {f"{x['id']}.smv" for x in rows if x["sites"]} == set(pins) - {"commands", "order"},
        "different subset",
    )
    counts = Counter()
    for row in rows:
        if not row["sites"]:
            continue
        i = row["id"]
        validate(i in proved, "missing independent source proof")
        path = root / "whole" / f"{i}.smv"
        validate(digest(path) == row["model"] == pins[path.name], "wrong input")
        text = path.read_text()
        baseline = (root / "invariants" / f"{i}.smv").read_text()
        # All original declarations, updates, constraints and original consistency
        # probes must remain unchanged after the timestamp observers are removed.
        prefix = text.split("\nDEFINE\n  v3_not_inductive :=", 1)[0]
        validate(project(prefix) == baseline, "not the proved transition system")
        n, g = certify(text, baseline, row["sites"])
        u = provenance(text)
        validate(u == g, "unpaired origin")
        counts.update(dict(models=1, observations=n, guard_occurrences=g, provenance_occurrences=u))
    return dict(counts)


if __name__ == "__main__":
    actual = run(Path(sys.argv[1]))
    print(actual)
    if len(sys.argv) > 2:
        save(Path(sys.argv[2]), actual)
    else:
        validate(actual == load(Path(__file__).with_name("order-certificate.json")), "count drift")
