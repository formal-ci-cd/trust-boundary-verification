"""BDD check of a generic two-input observation rule and four controlled faults."""

import re
import subprocess
import sys
from pathlib import Path

from cohort_v3 import digest, load
from consistency_audit import validate
from levels import save

RULE = """MODULE main
VAR
  offered : boolean;
  success : boolean;
  dirty : boolean;
  chosen : boolean;
  other : boolean;
  seen : boolean;
  received : boolean;
  marked : boolean;
  reference : boolean;
  second : boolean;
  total : boolean;
DEFINE
  present := offered & success;
  event1 := chosen & present;
  tagged := event1 & dirty;
  combined := event1 | other;
ASSIGN
  init(seen) := FALSE;
  next(seen) := seen | (present & success);
  init(received) := FALSE;
  next(received) := received | event1;
  init(marked) := FALSE;
  next(marked) := marked | tagged;
  init(reference) := FALSE;
  next(reference) := reference | (event1 & dirty);
  init(second) := FALSE;
  next(second) := second | other;
  init(total) := FALSE;
  next(total) := total | combined;
CTLSPEC AG (received -> seen)
CTLSPEC AG (marked <-> reference)
CTLSPEC AG (marked -> received)
CTLSPEC AG (total <-> (received | second))
CTLSPEC !(EF (received & !marked))
CTLSPEC !(EF ((marked & !dirty) & !present))
CTLSPEC !(EF (!received & second))
"""

CHANGES = {
    "normal": None,
    "no_success": ("offered & success", "offered", 0),
    "no_origin": ("chosen & present", "chosen", 0),
    "wrong_label": ("tagged := event1 & dirty", "tagged := event1 & !dirty", 1),
    "incomplete_union": ("combined := event1 | other", "combined := event1", 3),
}


def run(folder):
    folder.mkdir()
    result = {}
    for label, change in CHANGES.items():
        model = RULE
        if change:
            before, after, index = change
            validate(model.count(before) == 1, "ambiguous substitution")
            model = model.replace(before, after)
        src = folder / (label + ".smv")
        src.write_text(model)
        p = subprocess.run(
            ["NuSMV", src.name], cwd=folder, capture_output=True, timeout=60, check=True
        )
        text = p.stdout.decode()
        (folder / (label + ".log")).write_bytes(p.stdout + p.stderr)
        validate(not p.stderr and not re.search("error|aborted", text, re.I), "diagnostics")
        entries = re.findall(r"^-- specification (.*?) +is (true|false) *$", text, re.M)
        validate(len(entries) == 7, "missing answer")
        answers = dict(entries)
        queries = re.findall("^CTLSPEC (.+)$", model, re.M)
        validate(len(answers) == len(queries) and set(answers) == set(queries), "wrong question")
        truth = [answers[q] == "true" for q in queries]
        expected = [True] * 4 + [False] * 3
        if change:
            expected[index] = False
        validate(truth == expected, "unexpected counterexample")
        for block in text.split("-- specification ")[1:]:
            if block.splitlines()[0].endswith("is false"):
                validate("-> State: " in block, "missing witness")
        result[label] = dict(sha256=digest(src), truth=truth)
    return result


if __name__ == "__main__":
    data = run(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        save(Path(sys.argv[2]), data)
    else:
        validate(data == load(Path(__file__).with_name("composition-results.json")), "result drift")
    for name, r in data.items():
        print(name, r["truth"])
