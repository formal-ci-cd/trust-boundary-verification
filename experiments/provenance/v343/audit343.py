"""Post-hoc audit of v340/v342. No SMV or remote execution. Python 3.10+."""

import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import combinations, groupby
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v340"))
from reference340 import inputs  # YAML generator only, no graph or expected answers.

PIN = "d64f074a30d945a2068e04d3acd57b362ae30b55547940ab165a080b707664ec"
EDGES = ("01", "12", "23", "34", "35", "36", "37", "46", "57")
LABELS = ("", "AC", "ACD", "A", "AS", "AF", "ASE", "AFE")
C = "no_boundary_outcome_saved"
D = "no_boundary_outcome_sent"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return sha256(data).hexdigest()


def read(n):
    raw = (HERE.parent / f"v{n}/results.json").read_bytes()

    def unique(pairs):
        check(len(dict(pairs)) == len(pairs), "duplicate JSON keys")
        return dict(pairs)

    return json.loads(raw, object_pairs_hook=unique), digest(raw)


def prediction(k):
    """The losing job in each pair fails. Only non-tolerated failures count."""
    pre, post = ({int(c == "0") for c in part} for part in (k[:2], k[2:4]))
    end = {p | q for p in pre for q in post}
    write = k[4:]
    entry = {frozenset(write[p | q] for q in post) for p in pre}
    single = {frozenset(write[f]) for f in end}
    yes, no, both = map(frozenset, ("1", "0", "01"))
    row = {
        "no_pr_artifact_boundary": yes in single,
        "no_pr_object_available": True,
        "no_pr_object_restored": True,
        "to_success": 0 in end,
        "to_failure": 1 in end,
        "joint": False,
        "terminal_without_receipt": False,
    }
    for phase, entries in ((C, entry), (D, single)):
        # Every D state is still C. Each earlier nonempty outcome set can
        # shrink to a singleton, but cannot acquire a new option.
        seen = entries | single
        flags = {
            "": True,
            "_yes": yes in single,
            "_no": no in single,
            "_branch": both in seen,
            "_stuck": False,
            "_only_yes": yes in seen,
            "_only_no": no in seen,
            "_entry_only_yes": yes in entries,
            "_entry_only_no": no in entries,
            "_entry_branch": both in entries,
            "_entry_stuck": False,
            "_may_block": False,
            "_may_diverge": True,
        }
        row.update({phase + s: v for s, v in flags.items()})
    return row


def answers(record, expected, key):
    check(
        record["exit"] == 0
        and not record["timeout"]
        and not record["errors"]
        and "unknown" not in record,
        key,
    )
    a = record["answers"]
    check(a == expected and all(type(v) is int for v in a.values()), key)
    return a


def classify(a):
    branch, y, z, stuck = (
        a[C + "_entry_" + t] for t in ("branch", "only_yes", "only_no", "stuck")
    )
    check(
        a[C] and not stuck and (branch or y or z), "no exhaustive entry classification"
    )
    if not branch:
        return "none"
    return "mixed" if y or z else "all"


def prefixes():
    # A unique past at every source is sufficient for this DAG.
    words = {"0"}
    for i, j in EDGES:
        past = [w for w in words if w.endswith(i)]
        check(i < j and len(past) == 1, (i, j, past))
        words.add(past[0] + j)
    check(all(sum(w.endswith(i) for w in words) == 1 for i, _ in EDGES), words)
    return sorted(words)


def codes(k, symbols):
    b = "S" if k[-2:] == "10" else "F"
    labels = [set(s + ("B" if b in s else "")) for s in LABELS]
    return ["".join(str(int(p in s)) for p in symbols) for s in labels]


def project(k, symbols, words):
    # A finite list represents a prefix, or an infinite trace with the
    # last letter repeated forever. Re-compress after dropping atoms.
    values = codes(k, symbols)
    return sorted(
        {" ".join(c for c, _ in groupby(values[int(i)] for i in w)) for w in words}
    )


def check_cb(k, a):
    # Preconditions for replacing EF(E & B), EF(E & !B) by EF B, EF AG !B.
    check(not a[C + "_may_block"], k)
    states = codes(k, "EB")
    for i, j in EDGES:
        u, v = states[int(i)], states[int(j)]
        check(u[1] == "0" or v[1] == "1", "B persistence")
        check(u != "10" or v == "10", "terminal without B")


def suffix(k):
    """Reconstruct the bytes of the 27 tests plus the initial sentinel."""
    names = (
        "pr_object_available",
        "boundary_outcome_saved",
        "boundary_outcome_sent",
        "object_receipt_1_pr_restored",
        "object_receipt_0_pr_restored",
        "boundary_outcome_end",
        "pr_artifact_boundary",
    )
    lines = ["DEFINE"]
    ids = [f"v342_p{i}" for i in range(8)]
    for name, bits in zip(ids, codes(k, "ACDSFEB"), strict=True):
        literals = [
            atom if bit == "1" else "!" + atom
            for atom, bit in zip(names, bits, strict=True)
        ]
        lines.append(f"  {name} := {' & '.join(literals)};")
    lines.append("  v342_outside := !(" + " | ".join(ids) + ");")
    questions = ["FALSE", ids[0], "AG !v342_outside"]
    for i, node in enumerate(ids):
        succ = [ids[int(j)] for a, j in EDGES if int(a) == i]
        lines.extend(
            [
                f"  v342_d{i} := !{node};",
                f"  v342_o{i} := !({' | '.join([node, *succ])});",
            ]
        )
        questions.append(f"AG !({node} & AX v342_d{i})")
        for other in [f"v342_o{i}", *succ]:
            questions.append(f"AG !({node} & EX {other})")
    lines.extend(f"CTLSPEC {q};" for q in questions)
    return digest(("\n".join(lines) + "\n").encode())


def one_line(a, b):
    check(a.keys() == b.keys(), "input files")
    changes = [
        (name, i, x.strip(), y.strip())
        for name in a
        for i, (x, y) in enumerate(
            zip(
                a[name].splitlines(keepends=True),
                b[name].splitlines(keepends=True),
                strict=True,
            ),
            1,
        )
        if x != y
    ]
    check(len(changes) == 1, changes)
    name, i, x, y = changes[0]
    check(
        name == "source.yml"
        and {x, y} == {b"continue-on-error: true", b"continue-on-error: false"},
        changes,
    )
    return i


def audit():
    orig, sha340 = read(340)
    obs, sha342 = read(342)
    rows = orig["rows"]
    check(set(rows) == {f"{i:06b}" for i in range(64)}, "64 configurations")
    registration, fixtures, selected, outcomes = {}, {}, {}, Counter()
    for k, row in sorted(rows.items()):
        files = inputs(tuple(map(int, k)))
        fixtures[k] = files
        expected = prediction(k)
        registration[k] = {
            "inputs": {n: digest(raw) for n, raw in files.items()},
            "expected": expected,
        }
        a = answers(row["observation"], expected, k)
        check(len(a) == 33 and not a[D + "_branch"], k)
        options = "Y" * a[C + "_yes"] + "Z" * a[C + "_no"]
        outcomes[options] += 1
        if options == "YZ":
            selected[k] = classify(a)
    raw = (
        json.dumps(registration, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode()
    check(digest(raw) == orig["pin"] == PIN, "v340 registration")
    check(outcomes == {"Y": 24, "Z": 24, "YZ": 16}, outcomes)
    check(
        set(obs["rows"]) == set(selected) and obs["solver"] == orig["stamp"][1],
        "v342 population",
    )
    expectation = {"start_label": 0, "outside": 0}
    expectation.update(
        {t + str(i): 0 for t in ("blocked", "unlisted") for i in range(8)}
    )
    expectation.update({f"edge{i}_{j}": 1 for i, j in EDGES})
    words = prefixes()
    terminal = [w for w in words if w[-1] in "67"]
    check((len(expectation), len(words), len(terminal)) == (27, 10, 4), words)
    projections = defaultdict(set)
    for k, row in obs["rows"].items():
        check(row["original"] == rows[k]["model"], k)
        check(row["suffix"] == suffix(k), k)
        check(
            row["history"]
            == {
                "onsuccess": "object_receipt_1_pr_restored",
                "onfailure": "object_receipt_0_pr_restored",
            },
            k,
        )
        answers(row["obs"], expectation, k)
        check_cb(k, rows[k]["observation"]["answers"])
        for ap in ("ACDSFEB", "CEB", "CB"):
            projections[ap].add(tuple(project(k, ap, words)))
    check(
        len(projections["ACDSFEB"]) == 2 and len(projections["CEB"]) == 1, "languages"
    )
    check(
        projections["CB"] == {("00", "00 10", "00 10 00", "00 10 00 01")}, "CB prefixes"
    )
    groups = {}
    for rights in ("01", "10"):
        keys = [k for k in selected if k.endswith(rights)]
        check(
            Counter(selected[k] for k in keys) == {"none": 2, "mixed": 4, "all": 2},
            rights,
        )
        check(len({tuple(project(k, "ACDSFEB", words)) for k in keys}) == 1, rights)
        flips = []
        for i, j in combinations(keys, 2):
            if sum(x != y for x, y in zip(i, j, strict=True)) != 1:
                continue
            check(selected[i] != selected[j], (i, j))
            flips.append([i, j, one_line(fixtures[i], fixtures[j])])
        check(len(flips) == 8, rights)
        simple = sum(
            selected[i] == "none" or selected[j] == "none" for i, j, _ in flips
        )
        check(simple == 4, rights)
        groups[rights] = {
            "entry_branch": {k: selected[k] for k in keys},
            "adjacent_yaml_changes": flips,
            "adjacent_flips_existential_branch": simple,
            "labels_ACDSFEB": codes(keys[0], "ACDSFEB"),
        }
    reduced = project("010101", "CEB", words)
    ends = project("010101", "CEB", terminal)
    check((len(reduced), len(ends)) == (7, 3), reduced)
    return {
        "sha256": {"v340": sha340, "v342": sha342, "registration": PIN},
        "checked_answers": {
            "v340": 33 * len(rows),
            "v342": len(expectation) * len(selected),
        },
        "end_options": dict(outcomes),
        "groups": groups,
        "prefixes": words,
        "terminal": terminal,
        "CEB_prefixes": reduced,
        "CEB_terminal": ends,
        "CB_prefixes": next(iter(projections["CB"])),
    }


if __name__ == "__main__":
    print(json.dumps(audit(), sort_keys=True, indent=2))
