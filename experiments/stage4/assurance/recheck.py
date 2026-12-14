"""Independent runs on seven-workflow SMVs."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

from boundary import request, decode, induction
from safety_only import solve
from xeon import SMV, read, run, save, sha
from strengthen import candidates, request as strong, decode as parse_strong, TARGET

SECONDS = 43200
OCTOBER = {str(i) for i in range(59,69) if i != 67} | {"67-historical", "67-current"}


def context_models(source, old):
    index = read(source/"index.json")
    prior = read(old/"index.json")
    if set(index) != OCTOBER or set(prior) != OCTOBER:
        raise ValueError("different October cases")
    for k in sorted(index):
        row = index[k]
        if any(row[t] != prior[k][t] for t in ("input_sha","scenario","composite","variant")):
            raise ValueError("changed inputs " + k)
        if ("model" in prior[k]) != (k not in {"60","61","62"}):
            raise ValueError("changed exclusion " + k)
        if row["model"] != prior[k].get("model", row["model"]):
            raise ValueError("unexpected model change " + k)
        if row["model"] != sha(source / k / "model.smv"):
            raise ValueError(k)
    return index


def trial(key, src, dest, method, keys):
    d = dest/key
    d.mkdir()
    target = d / "model.smv"
    target.write_bytes(src.read_bytes())
    if sha(target) != sha(src):
        raise ValueError(key)
    if method == "ctl":
        if keys != induction.KEYS:
            raise ValueError("CTL scope")
        result = solve(d)
    else:
        cmd = request(keys)
        proc = run(d, "nusmv", [SMV, "-int"], SECONDS, cmd)
        log = d/"nusmv.log"
        a = None if proc["rc"] or proc["timeout"] else decode(log.read_text(errors="replace"), keys)
        result = dict(solver=proc, log_sha=sha(log), request_sha=sha(d/"request.txt"),
                      model=sha(target), raw=a, answers=None if not a else a.copy())
        if a and TARGET in a and a[TARGET] is None:
            extra = candidates(target.read_text())
            if extra:
                sub = d / "strong"
                sub.mkdir()
                (sub / "model.smv").write_bytes(target.read_bytes())
                p = run(sub, "nusmv", [SMV, "-int"], SECONDS, strong(extra))
                rows = None if p["rc"] or p["timeout"] else parse_strong((sub/"nusmv.log").read_text(), extra)
                result.update(strengthened=dict(solver=p, proposals=extra, answers=rows,
                                               log_sha=sha(sub/"nusmv.log"),request_sha=sha(sub/"request.txt")))
                if rows and any(set(r.values()) == {"proved"} for r in rows):
                    result["answers"][TARGET] = False
        result["status"] = ("timeout" if proc["timeout"] else "invalid" if a is None else
                            "inconclusive" if None in result["answers"].values() else "answered")
    result.update(method=method, keys=keys)
    save(d/"result.json",result)
    print(key, result["status"], result["answers"], flush=True)
    return key, result["status"]


def main(source, old, out):
    index = context_models(source,old)
    out.mkdir()
    cases = [(k+".sat",source/k/"model.smv","sat",induction.KEYS) for k in sorted(index)]
    cases += [(k+".ctl",source/k/"model.smv","ctl",induction.KEYS) for k in ("60","61","62")]
    save(out/"plan.json",dict(solver=sha(SMV),launcher=sha(Path(__file__)),limit=SECONDS,
                               models={name:sha(p) for name,p,_,_ in cases}))
    with ThreadPoolExecutor(max_workers=len(cases)) as pool:
        results = list(pool.map(lambda x: trial(x[0],x[1],out,x[2],x[3]),cases))
    save(out/"end.json",dict(results))


if __name__ == "__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
