"""Self-composition of two inert workflow models with shared choices."""

from pathlib import Path
import sys
import re
import subprocess
import json
from concurrent.futures import ThreadPoolExecutor

from cohort_v3 import digest, load
from levels import save
from crosscheck import parse
from consistency_audit import validate
from relay import queries

ORACLE = "27f5c84e862e88c8ca9014491168454cbc836e51dca466e9ac56c7584a0a1c6f"
KEYS = ["paired", "changed", "same", "outside", "detached"]


def only_value(left, right, medium):
    def files(d):
        return {p.name: p.read_bytes() for p in [*d.glob("*.yml"), d / "scenario.json"]}

    a, b = files(left), files(right)
    if medium == "artifact":
        path = "0.yml"
        mark = b'echo "amber" > packages/entry.txt'
    else:
        path = "scenario.json"
        mark = b'"amber\\n"'
    validate(a[path].count(mark) == 1, "missing unique seed")
    a[path] = a[path].replace(mark, mark.replace(b"amber", b"blue"))
    validate(a == b, "more than source value changed")


def pieces(d, name):
    src = (d / "model.smv").read_text()
    header, rest = src.split("\nFROZENVAR\n")
    validate(header.splitlines()[1] == "MODULE main", "module")
    const = header.splitlines()[2]
    validate(const.startswith("CONSTANTS ") and const.endswith(";"), "wrong constants")
    common, body = rest.split("\nVAR\n")
    args = re.findall(r"^  (\w+) : [^\n]+;$", common, re.M)
    validate(
        len(args) == len(set(args)) == len(common.splitlines()) - 1
        and common.splitlines().count("IVAR") == 1,
        "choice declarations",
    )
    code, props = body.split("\nCTLSPEC ", 1)
    validate(
        all(l.startswith("CTLSPEC ") for l in ("CTLSPEC " + props).splitlines()),
        "nonproperty after specs",
    )
    variables, logic = code.split("\nDEFINE\n", 1)
    states = set(re.findall(r"^  (\w+) : ", variables, re.M))
    nexts = re.findall(r"^  next\((\w+)\)", logic, re.M)
    initials = re.findall(r"^  init\((\w+)\)", logic, re.M)
    initials += re.findall(r"^INIT (\w+) in \{\w+\}$", logic, re.M)
    validate(
        len(states) == len(variables.splitlines()) == len(nexts) == len(initials)
        and states == set(nexts) == set(initials),
        "open state",
    )
    validate(
        "{" not in re.sub(r" in \{[\w, ]+\}", "", logic) and "union" not in logic,
        "implicit set choice",
    )
    q = load(d / "queries.json")
    validate(queries(load(d / "model.smv.map.json")) == q, "different observations")
    validate(
        {"complete", "seed", "receive", "read", "permitted", "argother", "use"} <= q.keys(),
        "missing predicate",
    )
    terms = {
        k: q.get(k, "FALSE")
        for k in (
            "complete",
            "seed",
            "receive",
            "read",
            "permitted",
            "argamber",
            "argblue",
            "argfixed",
            "argother",
            "use",
        )
    }
    reduced = "MODULE " + name + "(" + ", ".join(args) + ")\nVAR\n" + code + "\nDEFINE\n"
    reduced += "".join(f"  observed_pair_{k} := {v};\n" for k, v in terms.items())
    return set(const[len("CONSTANTS ") : -1].split(", ")), common, ", ".join(args), reduced


def compose(left, right, medium):
    only_value(left, right, medium)
    a, x, args, s = pieces(left, "worldA")
    b, y, bargs, t = pieces(right, "worldB")
    validate(x == y and args == bargs, "not shared choices")
    out = "MODULE main\nCONSTANTS " + ", ".join(sorted(a | b)) + ";\nFROZENVAR\n" + x + "\nVAR\n"
    out += "  lside : worldA(" + args + ");\n  rside : worldB(" + args + ");\nDEFINE\n"

    def both(key):
        return f"(lside.observed_pair_{key} & rside.observed_pair_{key})"

    out += (
        "  probe_paired := "
        + " & ".join(both(k) for k in ["complete", "seed", "receive", "read"])
        + ";\n"
    )
    out += "  both_allowed := " + both("permitted") + ";\n"
    out += (
        "  equal_arg := " + " | ".join(both(k) for k in ["argamber", "argblue", "argfixed"]) + ";\n"
    )
    out += """  disparity := (lside.observed_pair_permitted xor rside.observed_pair_permitted) | (both_allowed & !equal_arg);
  probe_changed := probe_paired & disparity;
  probe_same := probe_paired & !disparity;
  probe_outside := probe_paired & (lside.observed_pair_argother | rside.observed_pair_argother);
  probe_detached := probe_changed & !(lside.observed_pair_use & rside.observed_pair_use);
"""
    return out + s + t


def request_bytes(mode):
    sat = mode == "sat"
    check = "check_invar_bmc_inc -a zigzag -k 32" if sat else "check_invar"
    lines = ["read_model -i model.smv", "go_bmc" if sat else "go", check + ' -p "FALSE"']
    lines += [check + f' -p "!probe_{k}"' for k in KEYS]
    return ("\n".join([*lines, "quit", ""])).encode()


def solve(d, mode):
    request = request_bytes(mode)
    (d / (mode + ".request")).write_bytes(request)
    try:
        p = subprocess.run(
            ["NuSMV", "-int"],
            cwd=d,
            input=request,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=120,
        )
        raw, rc = p.stdout, p.returncode
    except subprocess.TimeoutExpired as e:
        raw, rc = e.stdout or b"", 124
    log = d / (mode + ".log")
    log.write_bytes(raw)
    try:
        validate(rc == 0, "process failed")
        answer = parse(raw.decode(), KEYS)
        return dict(code=rc, log=digest(log), answers=answer)
    except ValueError as exc:
        return dict(code=rc, log=digest(log), unknown=str(exc))


def cases(old, root):
    oracle = root / "oracle.json"
    validate(digest(oracle) == ORACLE, "different prior result")
    for group, table in load(oracle).items():
        parent = old / "r1" if group == "primary" else root / "rebuild-final/final-set"
        for key, row in table.items():
            if "-amber-" not in key:
                continue
            other = key.replace("-amber-", "-blue-")
            yield (
                key.replace("-amber-", "-"),
                parent / key,
                parent / other,
                row["published"] != table[other]["published"],
            )


def execute_one(item, out):
    label, left, right, expected = item
    d = out / label
    d.mkdir()
    (d / "model.smv").write_text(compose(left, right, label.split("-")[0]))
    result = dict(
        name=label,
        expected=expected,
        model=digest(d / "model.smv"),
        bdd=solve(d, "bdd"),
        sat=solve(d, "sat"),
    )
    save(d / "row.json", result)
    return result


if __name__ == "__main__":
    old, root, out = map(Path, sys.argv[1:4])
    out.mkdir()
    rows = list(cases(old, root))
    validate(len(set(x[0] for x in rows)) == len(rows) == 96, "changed set")
    if sys.argv[4:] == ["controls"]:
        for row in rows:
            if row[0] in ["artifact-inverse-write", "cache-direct-branch-write"]:
                print(execute_one(row, out))
    else:
        with ThreadPoolExecutor(max_workers=3) as pool, (out / "progress.jsonl").open("x") as f:
            for row in pool.map(lambda x: execute_one(x, out), rows):
                print(json.dumps(row), file=f, flush=True)
