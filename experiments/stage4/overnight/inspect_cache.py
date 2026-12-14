"""Check the transfer test against full CTL and, separately, score automatic induction proofs."""
from pathlib import Path
from collections import Counter
import csv
import sys
from cache_trials import registered, fixture, questions, commands, parse_ctl, extend
from automatic import ALGORITHMS, DEPTH, HERE, LIMIT
from strength import SOLVER, evidence
from sensitivity import sha, read, require


def inspect(root,dest):
    data = root/"cache-x"
    raw = root/"cache-results-raw"
    sat, ctl = raw/"sat", raw/"ctl"
    index = read(data/"index.json")
    configs = registered(root/"cache-plan.json")
    require(read(raw/"end.json") == {p.name:sha(p/"end.json") for p in (ctl,sat)},raw)
    meta = dict(index=sha(data/"index.json"),solver=SOLVER,limit=LIMIT)
    require(read(ctl/"plan.json")==dict(meta,script=sha(HERE/"cache_trials.py")),ctl)
    require(read(sat/"plan.json")==dict(meta,script=sha(HERE/"automatic.py"),depth=DEPTH,
                                       design=sha(HERE/"automatic-plan.md")),sat)
    require(set(index)==set(configs) and len(index)==128,data)
    require(read(ctl/"end.json")=={k:"answered" for k in index},ctl)
    require(read(sat/"end.json")=={k+"."+a:"processed" for k in index for a in ALGORITHMS},sat)
    rows = []
    totals = Counter()
    for key,cfg in configs.items():
        m = data/key/"base.smv.map.json"
        base = data/key/"base.smv"
        require(all(sha(data/key/name)==cfg["inputs"][name] and (data/key/name).read_text()==body
                    for name,body in fixture(cfg["case"]).items()),key)
        q, extra = questions(cfg,read(m))
        text = base.read_text()+extra
        addition, fields, facts = extend(text,q)
        p = data/(key+".smv")
        require(p.read_text()==text+addition,key)
        require(index[key]==dict(model=sha(p),original=sha(base),mapping=sha(m),fields=fields,facts=facts,keys=list(q)),key)
        d = ctl/key
        r = read(d/"result.json")
        require(r["model"]==sha(p) and r["solver"]["rc"]==0 and not r["solver"]["timeout"]
                and r["status"]=="answered",d)
        syms = {v:v for v in q}
        require((d/"request.txt").read_text()==commands(syms) and sha(d/"request.txt")==r["request_sha"],d)
        require(sha(d/"nusmv.log")==r["log_sha"],d)
        refs = parse_ctl((d/"nusmv.log").read_text(),syms)
        require(refs==r["answers"],d)
        proofs = {a:evidence(sat/(key+"."+a),p,list(fields),a,DEPTH)[0] for a in ALGORITHMS}
        for name,expected in cfg["expected"].items():
            matches = []
            for rid,info in fields.items():
                if info["query"]!=name:
                    continue
                solved = [proofs[a][rid] is False for a in ALGORITHMS]
                require(not (any(solved) and refs[name]), (key,rid,refs[name]))
                if all(solved):
                    matches.append(rid)
            first = fields[matches[0]]["family"] if matches else "none"
            rows.append(dict(id=key, configuration="/".join(cfg["case"]), query=name, expected=expected,
                             ctl=refs[name], first_paired=first, proofs="|".join(matches), model=sha(p)))
            totals["expected_match"] += expected==refs[name]
            totals["positive"] += refs[name]
            totals["negative"] += not refs[name]
            totals["plain"] += first=="plain"
            totals["paired"] += bool(matches)
    require(len(rows)==896, "incomplete coverage")
    with dest.open("x",newline="") as f:
        wr = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        wr.writeheader()
        wr.writerows(rows)
    print(dict(totals))
    print("mismatch",Counter(r["query"] for r in rows if r["expected"]!=r["ctl"]))
    print("unproved",Counter(r["query"] for r in rows if not r["ctl"] and not r["proofs"]))


if __name__=="__main__":
    inspect(*(Path(p) for p in sys.argv[1:]))
