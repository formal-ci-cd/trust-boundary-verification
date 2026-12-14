"""Additional SAT invariant checks for the same frozen, offline NuSMV evaluation."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import shutil
import sys

from safety_only import KEYS, LIMIT, frozen
from xeon import BAD, SMV, read, run, save, sha

BOUND = 32


def request(depth=BOUND):
    cmds = ["read_model -i model.smv", "go_bmc", "echo SEED",
            'check_invar_bmc_inc -a zigzag -k 1 -p "FALSE"', "echo PICKED"]
    for k in KEYS:
        cmds += [f"echo LEFT_{k}", f'check_invar_bmc_inc -a zigzag -k {depth} -p "!{k}"',
                 f"echo RIGHT_{k}"]
    return "\n".join(cmds + ["echo COMPLETE", "quit", ""])


def decode(log, depth=BOUND):
    """Require an initial state, explicit proofs or concrete counterexamples. Null means unknown."""
    clean = log.replace("NuSMV > ", "")
    expected = ["SEED", "PICKED"] + [s+k for k in KEYS for s in ("LEFT_", "RIGHT_")] + ["COMPLETE"]
    markers = re.findall(r"^(SEED|PICKED|LEFT_\w+|RIGHT_\w+|COMPLETE) *$", clean, re.M)
    if markers != expected or BAD.search(clean) or re.search(r"not built|cannot build|fatal error", clean, re.I):
        return None
    seed = re.search(r"^SEED *$(.*?)^PICKED *$", clean, re.M | re.S)[1]
    if not re.search(r"^-- invariant FALSE +is false *$", seed, re.M) or "-> State: 1.1 <-" not in seed:
        return None
    answers = {}
    for key in KEYS:
        block = re.search(rf"^LEFT_{key} *$(.*?)^RIGHT_{key} *$", clean, re.M | re.S)[1]
        results = re.findall(rf"^-- invariant !{key} +is (true|false) *$", block, re.M)
        states = re.findall(r"-> State: \d+\.(\d+) <-", block)
        if not results and not states and re.search(
                rf"^-- no proof or counterexample found with bound {depth} *$", block, re.M):
            answers[key] = None
        elif results == ["true"] and not states:
            answers[key] = False
        elif results == ["false"] and states and states[0] == "1" and re.search(
                rf"^ +{key} = TRUE *$", block, re.M):
            answers[key] = True
        else:
            return None
    if clean.count("-- invariant ") != 1 + sum(v is not None for v in answers.values()):
        return None
    return answers


def main(source, out):
    _, paths = frozen(source)
    out.mkdir()
    save(out / "plan.json", dict(solver=sha(SMV), runner=sha(Path(__file__)), limit=LIMIT,
                                 request=request(), models={p.parent.name: sha(p) for p in paths}))

    def trial(p):
        d = out / p.parent.name
        d.mkdir()
        model = d / "model.smv"
        shutil.copyfile(p, model)
        if sha(model) != sha(p) or re.search(r"^\s*(FAIRNESS|JUSTICE|COMPASSION)\b", model.read_text(), re.M):
            raise ValueError(d.name)
        proc = run(d, "nusmv", [SMV, "-int"], LIMIT, request())
        log = d / "nusmv.log"
        ans = None if proc["rc"] or proc["timeout"] else decode(log.read_text(errors="replace"))
        status = ("timeout" if proc["timeout"] else "invalid" if ans is None
                  else "inconclusive" if None in ans.values() else "answered")
        save(d / "run.json", dict(id=d.name, model=sha(model), solver=proc, log_sha=sha(log),
                                  request_sha=sha(d / "request.txt"), answers=ans, status=status))
        print(d.name, status, proc["wall_s"], flush=True)
        return d.name, status

    with ThreadPoolExecutor(max_workers=len(paths)) as pool:
        save(out / "end.json", dict(pool.map(trial, paths)))


if __name__ == "__main__":
    main(*(Path(s).resolve() for s in sys.argv[1:]))
