"""Compare accepted paired invariant proofs with the independently run target queries."""
from collections import Counter
from pathlib import Path
import csv
import sys
from automatic import ALGORITHMS, DEPTH, HERE, LIMIT, extend, models
from audit import evidence
from strength import A, SOLVER
from sensitivity import read, require, sha


def previous(family, root):
    file = {"condition":root/"verified.csv","route":A/"results/first-audit.csv","scope":A/"results/scoped.csv"}[family]
    with file.open() as f:
        return {row.get("case",row.get("condition")):row for row in csv.DictReader(f)}


def inspect(prev, root, dest, mode="first"):
    require(mode in ("first","expanded"),mode)
    if mode=="first":
        folder, batch, design, build = "auto2", "auto-results-raw", "automatic-plan.md", extend
    else:
        from expanded import extend as build
        folder, batch, design = "auto3", "expanded-results-raw", "expanded-plan.md"
    source = root/folder
    raw = root/batch
    index = read(source/"index.json")
    require(read(raw/"plan.json")==dict(index=sha(source/"index.json"),script=sha(HERE/"automatic.py"),
                                       solver=SOLVER,depth=DEPTH,limit=LIMIT,design=sha(HERE/design)),
            "plan")
    expected = {}
    rows = []
    counts = Counter()
    for key, model, terms in models(prev,root):
        group, ident = key.split("-",1)
        labels = previous(group,root)[ident]
        p = source/(key+".smv")
        addition, fields, facts = build(model.read_text(),terms)
        require(p.read_bytes()==model.read_bytes()+addition.encode(),key)
        require(index[key]==dict(model=sha(p),original=sha(model),fields=fields,facts=facts),key)
        pair = {}
        for algo in ALGORITHMS:
            name = key+"."+algo
            expected[name] = "processed"
            require(read(raw/name/"result.json")["status"]=="processed",name)
            pair[algo], _, _ = evidence(raw/name,p,list(fields),algo,DEPTH)
        for q in terms:
            target = labels[q]
            require(target in ("True","False"), (key,q))
            flag = "first_unresolved" if group=="condition" else "proved_extra"
            unresolved = q in labels[flag].split("|")
            wins, singles = [], []
            for k, info in fields.items():
                if info["query"]!=q:
                    continue
                # A false composite answer may witness only the auxiliary condition.
                # Only proofs of the disjunction's unreachability discharge the target.
                proved = {algo for algo in pair if pair[algo][k] is False}
                if proved:
                    require(target=="False", (key,q,k,proved))
                    (wins if len(proved)==len(pair) else singles).append(k)
            first = fields[wins[0]]["family"] if wins else "none"
            rows.append(dict(group=group, model_id=ident, query=q, known_reachable=target,
                             initially_unresolved=unresolved, first_paired=first,
                             proofs="|".join(wins), one_method_only="|".join(singles),model=sha(p)))
            counts[group, target, first] += 1
    require(len(rows)==168 and len(expected)==2*len(index)==72 and read(raw/"end.json")==expected, "coverage")
    with dest.open("x",newline="") as out:
        w=csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(sorted(counts.items()))
    print("previously inconclusive",Counter(r["first_paired"] for r in rows if r["initially_unresolved"]))


if __name__=="__main__":
    inspect(*(Path(p) for p in sys.argv[1:4]),*sys.argv[4:])
