"""Verify saved probes and retain only scheduling fields of a skip-order witness."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v348"))
from review348 import execute, extract, queries
from review370 import SOLVER, check, digest, encode, status


def verify(directory, results, cases):
    check(results["rows"].keys() == cases.keys(), "case set")
    for key, row in results["rows"].items():
        stem = directory / key
        case = cases[key]
        check(row["input"] == digest(encode(case)), key)
        for f in ("source.yml", "reader.yml", "settings.json"):
            check((stem / f).read_bytes() == case[f].encode(), key)
        if row["code"]:
            check(
                not (stem / "pair.smv").exists()
                and row["reason"] == (stem / "compile.log").read_text().strip()[:480],
                key,
            )
            continue
        raw = (stem / "pair.smv").read_bytes()
        mapping = (stem / "pair.smv.map.json").read_bytes()
        probe = (stem / "probe.smv").read_bytes()
        log = (stem / "solver.log").read_bytes()
        for label, blob in (
            ("model", raw),
            ("map", mapping),
            ("probe", probe),
            ("log", log),
        ):
            check(row[label] == digest(blob), key)
        questions = queries(json.loads(mapping), case["questions"])
        prefix, sep, tail = raw.partition(b"CTLSPEC NAME ")
        check(
            sep and all(line.startswith(sep) for line in (sep + tail).splitlines()), key
        )
        suffix = "DEFINE\n" + "".join(
            f"  v348_{k} := ({v});\n" for k, v in questions.items()
        )
        suffix += "CTLSPEC FALSE;\n" + "".join(
            f"CTLSPEC AG !v348_{k};\n" for k in questions
        )
        check(probe == prefix + suffix.encode(), key)
        check(row["answers"] == extract(log.decode(), questions), key)


def witness(directory, solver, output):
    path = directory / "late-hard-all" / "probe.smv"
    probe = path.read_bytes()
    core = probe.partition(b"CTLSPEC FALSE;")[0]
    prop = "AG !v348_reverse_skip"
    test = core + f"CTLSPEC FALSE;\nCTLSPEC {prop};\n".encode()
    output.mkdir()
    (output / "probe.smv").write_bytes(test)
    check(digest(solver.read_bytes()) == SOLVER, "solver")
    code, log = execute(output, [solver, "-ctt", "probe.smv"], "solver.log")
    check(
        code == 0 and extract(log.decode(), ["reverse_skip"]) == {"reverse_skip": 1},
        "trace query",
    )
    blocks = re.split(r"(?m)^-- specification ", log.decode())[1:]
    (part,) = [
        x.partition("\n")[2]
        for x in blocks
        if x.splitlines()[0].rpartition(" is ")[0].strip() == prop
    ]
    values = {}
    states = []
    names = ("pending", "success", "failure", "skipped")
    labels = {status(0, n).split(" = ")[1]: n for n in names}
    for line in part.splitlines():
        if re.match(r"^\s*-> State:", line):
            values = values.copy()
            states.append(values)
        elif states and " = " in line:
            key, _, value = line.strip().partition(" = ")
            if key == "pc_j0" or key == "had_failure_j0":
                values[key] = value
            if re.fullmatch(r"outcome_j0_s[1-4]", key):
                values[key] = labels[value]
    check(states and all(len(s) == 6 for s in states), "visible child outcomes")
    last = states[-1]
    check(
        last["outcome_j0_s2"] == "failure"
        and last["outcome_j0_s3"] == "pending"
        and last["outcome_j0_s4"] == "skipped",
        "reverse witness",
    )
    return {
        "from": digest(probe),
        "test": digest(test),
        "log": digest(log),
        "states": states,
    }


if __name__ == "__main__":
    d, summary = map(Path, sys.argv[1:3])
    verify(d, json.loads(summary.read_bytes()), json.load(sys.stdin))
    if len(sys.argv) > 3:
        print(
            json.dumps(
                witness(d, Path(sys.argv[3]).resolve(), Path(sys.argv[4])),
                sort_keys=True,
                indent=2,
            )
        )
