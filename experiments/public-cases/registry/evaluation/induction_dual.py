"""Second fixed-model pass. Check the same predicates with forward dual induction and COI."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

import induction as first

BOUND = 128


def request():
    return first.request(BOUND).replace("-a zigzag ", "-a dual -s forward ")


def main(source, previous, out):
    _, paths = first.frozen(source)
    plan = first.read(previous / "plan.json")
    if (plan["models"] != {p.parent.name: first.sha(p) for p in paths}
            or plan["solver"] != first.sha(first.SMV) or plan["request"] != first.request()
            or plan["runner"] != first.sha(Path(first.__file__))):
        raise ValueError("different initial trial")
    for p in paths:
        d = previous / p.parent.name
        r = first.read(d / "run.json")
        # A reduced model alone cannot certify that the original has an initial state.
        if (r["id"] != d.name or r["model"] != first.sha(p)
                or r["solver"]["rc"] or r["solver"]["timeout"]
                or (d / "request.txt").read_text() != first.request()
                or r["log_sha"] != first.sha(d / "nusmv.log") or not r["answers"]
                or first.decode((d / "nusmv.log").read_text()) != r["answers"]):
            raise ValueError(d.name)
    out.mkdir()
    first.save(out / "plan.json", dict(plan, runner=first.sha(Path(__file__)), request=request(),
                                      prior=first.sha(previous / "plan.json"), coi=True))

    def trial(p):
        d = out / p.parent.name
        d.mkdir()
        first.shutil.copyfile(p, d / "model.smv")
        proc = first.run(d, "nusmv", [first.SMV, "-coi", "-int"], first.LIMIT, request())
        log = d / "nusmv.log"
        ans = None if proc["rc"] or proc["timeout"] else first.decode(log.read_text(errors="replace"), BOUND)
        status = ("timeout" if proc["timeout"] else "invalid" if ans is None
                  else "inconclusive" if None in ans.values() else "answered")
        first.save(d / "run.json", dict(id=d.name, model=first.sha(d / "model.smv"), solver=proc,
                                        log_sha=first.sha(log), request_sha=first.sha(d / "request.txt"),
                                        answers=ans, status=status))
        print(d.name, status, proc["wall_s"], flush=True)
        return d.name, status

    with ThreadPoolExecutor(max_workers=len(paths)) as pool:
        first.save(out / "end.json", dict(pool.map(trial, paths)))


if __name__ == "__main__":
    main(*(Path(s).resolve() for s in sys.argv[1:]))
