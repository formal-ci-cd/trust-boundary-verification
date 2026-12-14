"""Exploratory strengthening for unanswered safety predicates on unchanged frozen models."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shutil
import sys

from induction import KEYS, LIMIT, frozen
from xeon import BAD, SMV, read, run, save, sha

TARGET = KEYS[1]
DEPTH = 2
ALGORITHMS = {"zigzag": "zigzag", "dual": "dual -s forward"}


def candidates(model):
    # Heuristics only propose additional state predicates. They never constrain the model.
    def rhs(name):
        m = re.search(r"next\(" + re.escape(name) + r"\) := (case.*?esac|[^;]*);", model, re.S)
        return m[1] if m else ""

    def refs(pattern, terms):
        return sorted(set(re.findall(pattern, " ".join(terms))))

    clauses = rhs(TARGET).splitlines()
    proposals = []
    for lines in (clauses, [line for line in clauses if "FALSE" not in line]):
        sites = refs(r"(\w+)_shared\b", lines)
        shared = [x + "_shared" for x in sites]
        both = [f"({x}_shared & {x}_untrusted)" for x in sites if x + "_untrusted :" in model]
        stores = refs(r"object_\d+\w*?_untrusted\b", (rhs(x + "_untrusted") for x in sites))
        files = refs(r"file_\w+_untrusted\b", (rhs(x) for x in stores))
        for extra in [shared, both, both + stores, both + stores + files]:
            if extra and extra not in proposals and sum(len(t) + 3 for t in extra) < 3000:
                proposals.append(extra)
    return proposals


def formula(extra):
    # Explicit grouping is checked against NuSMV's printed formula.
    expr = TARGET
    for term in extra:
        if not re.fullmatch(r"\w+|\(\w+ & \w+\)", term):
            raise ValueError("invalid literal")
        expr = f"({expr} | {term})"
    return "!" + expr


def request(proposals):
    cmds = ["read_model -i model.smv", "go_bmc", "echo SEED",
            'check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"', "echo PICKED"]
    for i, extra in enumerate(proposals):
        for name, algo in ALGORITHMS.items():
            key = f"{name}_{i}"
            cmds += [f"echo LEFT_{key}", f'check_invar_bmc_inc -a {algo} -k {DEPTH} -p "{formula(extra)}"',
                     f"echo RIGHT_{key}"]
    return "\n".join(cmds + ["echo COMPLETE", "quit", ""])


def decode(log, proposals):
    text = log.replace("NuSMV > ", "")
    markers = ["SEED", "PICKED"]
    for i in range(len(proposals)):
        for name in ALGORITHMS:
            markers.extend([f"LEFT_{name}_{i}", f"RIGHT_{name}_{i}"])
    if (BAD.search(text) or re.search(r"not built|can not be used|cannot build|fatal error|too long", text, re.I)
            or re.findall(r"^(SEED|PICKED|LEFT_\w+|RIGHT_\w+|COMPLETE) *$", text, re.M) != markers + ["COMPLETE"]):
        raise ValueError("diagnostic or missing marker")
    seed = re.search(r"^SEED *$(.*?)^PICKED *$", text, re.M | re.S)[1]
    if not re.search(r"^-- invariant FALSE +is false *$", seed, re.M) or "-> State: 1.1 <-" not in seed:
        raise ValueError("missing full initial state")
    rows, count = [], 1
    for i, extra in enumerate(proposals):
        row = {}
        for name in ALGORITHMS:
            key = f"{name}_{i}"
            body = re.search(rf"^LEFT_{key} *$(.*?)^RIGHT_{key} *$", text, re.M | re.S)[1]
            hits = re.findall(r"^-- invariant (.+?) +is (true|false) *$", body, re.M)
            if not hits and re.search(rf"^-- no proof or counterexample found with bound {DEPTH} *$", body, re.M):
                row[name] = "unknown"
            elif hits == [(formula(extra), "true")] and "-> State:" not in body:
                row[name] = "proved"
                count += 1
            elif hits == [(formula(extra), "false")] and "-> State:" in body:
                # A counterexample may violate just the extra conjuncts, never infer TARGET.
                row[name] = "refuted-strengthening"
                count += 1
            else:
                raise ValueError("unexpected answer " + key)
        if set(row.values()) == {"proved", "refuted-strengthening"}:
            raise ValueError("disagreement")
        rows.append(row)
    if count != text.count("-- invariant "):
        raise ValueError("extra result")
    return rows


def main(source, prior, out):
    _, paths = frozen(source)
    plan = read(prior / "plan.json")
    if plan["models"] != {p.parent.name: sha(p) for p in paths} or plan["solver"] != sha(SMV):
        raise ValueError("source changed")
    # All incomplete inputs and all positive controls from the full first pass.
    selected = [p for p in paths if read(prior / p.parent.name / "run.json")["answers"][TARGET] is not False]
    out.mkdir()
    save(out / "plan.json", dict(runner=sha(Path(__file__)), models={p.parent.name: sha(p) for p in selected},
                                 solver=sha(SMV), prior=sha(prior / "plan.json"), limit=LIMIT))

    def trial(p):
        d = out / p.parent.name
        d.mkdir()
        model = d / "model.smv"
        shutil.copyfile(p, model)
        extra = candidates(model.read_text())
        save(d / "proposals.json", extra)
        proc = run(d, "nusmv", [SMV, "-int"], LIMIT, request(extra))
        log = d / "nusmv.log"
        rows = None if proc["rc"] or proc["timeout"] else decode(log.read_text(errors="replace"), extra)
        proofs = [i for i, r in enumerate(rows or []) if set(r.values()) == {"proved"}]
        save(d / "run.json", dict(id=d.name, model=sha(model), solver=proc, log_sha=sha(log),
                                  request_sha=sha(d / "request.txt"), answers=rows, proofs=proofs))
        print(d.name, len(extra), proofs, flush=True)
        return d.name, proofs

    with ThreadPoolExecutor(max_workers=len(selected)) as pool:
        save(out / "end.json", dict(pool.map(trial, selected)))


if __name__ == "__main__":
    main(*(Path(x).resolve() for x in sys.argv[1:]))
