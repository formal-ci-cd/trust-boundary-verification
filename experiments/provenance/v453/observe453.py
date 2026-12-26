"""Observe exactly what one ordinary CLI trace shows about a branching CTL question."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v431"))
from design431 import inputs

PIN = "341a0b8583ab56a8c39b8c5f2c384c4c4c485cbd7ed6df92454cbbb2af43c38d"
TARGET = "delivery_object_0_"
EVENTS = ("saved", "sent", "end", "gain", "plain", "missing")
QUESTIONS = ["no_pr_placement_context"] + [
    "no_" + TARGET + suffix for suffix in
    ("saved_entry_both_received", "sent_same_initial", "sent_entry_gain", "sent_entry_plain",
     "sent_entry_missing", "sent_entry_both_received", "sent_entry_three")
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def call(d, stem, args):
    with (d / (stem + ".json")).open("xb") as out, (d / (stem + ".err")).open("xb") as err:
        subprocess.run(args, cwd=d, stdout=out, stderr=err, timeout=95, check=True)


def observe(witness):
    states = witness["states"]
    assert states
    first = {}
    for event in EVENTS:
        values = [s["values"].get(TARGET + event) for s in states]
        if set(values) <= {"TRUE", "FALSE"}:
            first[event] = values.index("TRUE") if "TRUE" in values else None
        else:
            first[event] = "unknown"
    return {"states": len(states), "first": first}


def test(d, cli, row, guard):
    d.mkdir()
    files = inputs("NZp", "0", "0", "0", guard, "rw", "0")
    for name, raw in files.items():
        (d / name).write_bytes(raw)
    assert {name: digest(d / name) for name in files} == row["hashes"]
    call(d, "build", [cli, "compile", "source.yml", "reader.yml", "--scenario", "settings.json",
                      "--compare-initial-outcomes", "--output", "pair.smv"])
    smv = d / "pair.smv"
    manifest = d / "pair.smv.map.json"
    meta = json.loads(manifest.read_bytes())
    props = meta["properties"]
    assert len(set(props.values())) == len(props)
    fields = {n: n in row["positive"] for n in QUESTIONS[1:]}
    fields[QUESTIONS[0]] = True  # The scenario fixes the external fork; v433 omitted this question.
    result = {"model": digest(smv), "map": digest(manifest), "same_model": digest(smv) == row["model"],
              "observations": {}}
    previous = None
    for mode, extra in (("ordinary", []), ("answers", ["--answers-only"]),
                        ("single", ["--property", QUESTIONS[-1]])):
        log = mode + ".log"
        call(d, mode, [cli, "verify", "pair.smv", "--log", log, "--timeout", "80", *extra])
        r = json.loads((d / (mode + ".json")).read_bytes())
        assert r["status"] in ("completed-within-finite-model", "completed-with-unknown-coverage")
        assert r["initial_states_nonempty"] is True and r["ctl_initial_states_nonempty"] is True
        assert r["exit_code"] == 0 and r.get("answers_only", False) == (mode == "answers")
        assert digest(smv) == result["model"] and digest(manifest) == result["map"]
        asked = QUESTIONS[-1:] if mode == "single" else QUESTIONS
        answers = {a["expression"]: a["value"] for a in r["properties"]}
        assert len(answers) == len(r["properties"]) == (1 if mode == "single" else len(props))
        assert all(answers[props[n]] is (not fields[n]) for n in asked)
        witnesses = {w["property"]: w for w in r["witnesses"]}
        expected = set() if mode == "answers" else {expr for expr, v in answers.items() if not v}
        assert len(witnesses) == len(r["witnesses"]) and witnesses.keys() == expected
        if mode == "ordinary":
            previous = answers, r["deliveries"]
        elif mode == "answers":
            assert (answers, r["deliveries"]) == previous
        else:
            assert r["selected_properties"] == {QUESTIONS[-1]: props[QUESTIONS[-1]]}
            assert "deliveries" not in r
        result["observations"][mode] = {
            "status": r["status"], "questions": len(answers), "false": sum(not v for v in answers.values()), "witnesses": len(witnesses),
            "log": digest(d / log), "result": digest(d / (mode + ".json")),
            "paths": {n: observe(witnesses[props[n]]) for n in asked if props[n] in witnesses},
        }
    result["sent"] = previous[1]["object_0"]["sent"]
    result["reachable"] = {n: not previous[0][props[n]] for n in QUESTIONS}
    return result


def run(cli, work):
    pins = V / "v439/panel.json"
    assert digest(pins) == PIN
    rows = json.loads(pins.read_bytes())
    work.mkdir()
    out = {"tools": [digest(p) for p in (cli, Path(shutil.which("NuSMV")))], "rows": {}}
    for guard in ("SF", "AF"):
        key = f"NZp-000-{guard}-rw-0"
        result = out["rows"][key] = test(work / key, cli, rows[key], guard)
        print(key, result["observations"]["ordinary"]["paths"], flush=True)
    with (work / "results.json").open("x") as file:
        json.dump(out, file, indent=2)


if __name__ == "__main__":
    run(*[Path(arg).resolve() for arg in sys.argv[1:]])
