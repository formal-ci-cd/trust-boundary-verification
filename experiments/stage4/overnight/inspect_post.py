"""Verify additional order proofs. Keep the frozen initial score distinct."""
from collections import Counter
import csv
from pathlib import Path
import sys
from post import extend, registered, questions
from strength import SOLVER, evidence
from automatic import ALGORITHMS, DEPTH, HERE, LIMIT
from sensitivity import read, sha, require


def audit(root,dest):
    d = root/"post-x"
    raw = root/"post-results-raw"
    plan = read(d/"index.json")
    require(read(raw/"plan.json")==dict(index=sha(d/"index.json"),solver=SOLVER,script=sha(HERE/"automatic.py"),
              depth=DEPTH,limit=LIMIT,design=sha(HERE/"post-plan.md")),raw)
    require(read(raw/"end.json")=={k+"."+a:"processed" for k in plan for a in ALGORITHMS},raw)
    with (root/"cache-results.csv").open() as file:
        refs = list(csv.DictReader(file))
    old = {(r["id"],r["query"]):r for r in refs}
    require(len(old)==len(refs)==896,"input")
    saved = set()
    extra = {}
    out = []
    for k,cfg in registered(root/"cache-plan.json").items():
        orig = root/"cache-x"/k
        q, suffix = questions(cfg,read(orig/"base.smv.map.json"))
        base = (orig/"base.smv").read_text()+suffix
        addition,fields,facts = extend(base,q)
        if not fields:
            continue
        saved.add(k)
        p = d/(k+".smv")
        require(p.read_text()==base+addition,k)
        require(plan[k]==dict(model=sha(p),original=sha(orig/"base.smv"),fields=fields,facts=facts),k)
        proof = {a:evidence(raw/(k+"."+a),p,list(fields),a,DEPTH)[0] for a in ALGORITHMS}
        for rid,rule in fields.items():
            name = (k,rule["query"])
            row = old[name]
            wins = [proof[a][rid] is False for a in ALGORITHMS]
            require(not (any(wins) and row["ctl"]=="True"),name)
            if all(wins) and not row["proofs"]:
                extra.setdefault(name,rule["family"])
            out.append(dict(id=k, query=rule["query"], label=rid, type=rule["family"], paired=all(wins),model=sha(p)))
    require(saved==set(plan) and len(saved)==64 and len(out)==768,"post coverage")
    with dest.open("x",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(out[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    print("new",Counter(extra.values()))
    print("remaining",Counter(r["query"] for k,r in old.items() if r["ctl"]=="False" and not r["proofs"] and k not in extra))


if __name__=="__main__":
    audit(*(Path(p) for p in sys.argv[1:]))
