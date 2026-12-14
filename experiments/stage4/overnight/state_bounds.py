"""Upper bounds from declared finite domains. No claim that any valuation is reachable."""
from collections import defaultdict
import csv
from math import prod
from pathlib import Path
import re
import sys
from sensitivity import read, sha, require
from deep import SELECTED

CLASSES = ("FROZENVAR","VAR","IVAR")


def size(domain):
    if domain=="boolean":
        return 2
    span = re.fullmatch(r"(-?\d+)\.\.(-?\d+)",domain)
    if span:
        count = int(span[2])-int(span[1])+1
        require(count>0,domain)
        return count
    names = re.fullmatch(r"\{(\w+(?:, \w+)*)\}",domain)
    require(names,domain)
    values = names[1].split(", ")
    require(len(values)==len(set(values)),domain)
    return len(values)


def cardinality(lines):
    groups = defaultdict(list)
    seen = set()
    active = None
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("--"):
            continue
        if line in CLASSES:
            active = line
            continue
        if line.split(" ",1)[0] in ("DEFINE","INIT","ASSIGN","TRANS","CTLSPEC"):
            break
        if active is None:
            require(line=="MODULE main" or line.startswith("CONSTANTS "),line)
            continue
        pair = re.fullmatch(r"(\w+) : (.+);",line)
        require(pair is not None and pair[1] not in seen,line)
        seen.add(pair[1])
        groups[active].append(size(pair[2]))
    require(set(groups)==set(CLASSES),list(groups))
    state = groups["VAR"] + groups["FROZENVAR"]
    count = prod(state)
    return dict(frozen=len(groups["FROZENVAR"]),state_vars=len(groups["VAR"]),inputs=len(groups["IVAR"]),
                singleton_states=state.count(1),bits_sum=sum((n-1).bit_length() for n in state),
                state_upper=str(count),digits=len(str(count)),input_combinations=str(prod(groups["IVAR"])))


def mapped_domain(mapping, row):
    # Independent traversal of the symbol map. Singleton enums contribute a factor of one.
    def width(v):
        domain = v["domain"]
        if domain=="boolean":
            return 2
        if domain.startswith("{"):
            return 1+domain.count(",")
        lo,hi = map(int,domain.split(".."))
        return hi-lo+1
    variables = read(mapping)["variables"]
    for group, key in zip(CLASSES,("frozen","state_vars","inputs"),strict=True):
        require(sum(v["kind"]==group for v in variables.values())==row[key],mapping)
    require(len(variables)==row["frozen"]+row["state_vars"]+row["inputs"],mapping)
    for is_input,key in [(False,"state_upper"),(True,"input_combinations")]:
        count = prod(width(v) for v in variables.values() if (v["kind"]=="IVAR")==is_input)
        require(count==int(row[key]),mapping)


def bounds(old,root,dest):
    cases = []
    for k in ("60","61","62"):
        cases.append(("ctl",k,old/"full-context"/k/"model.smv",read(root/"context-final-raw/plan.json")["models"][k+".ctl"]))
    for k,c in read(root/"bdd-final-raw/plan.json")["trials"].items():
        cases.append(("bdd",k,old/"bdd"/(k+".smv"),c["sha256"]))
    for k in SELECTED:
        cases.append(("depth",k,root/"sensitivity"/k/"model.smv",read(root/"sensitivity/index.json")["models"][k]["sha256"]))
    require(len(cases)==17,"scope")
    rows = []
    for test, key, p, digest in cases:
        require(sha(p)==digest,p)
        with p.open() as f:
            rows.append(dict(batch=test,key=key,bytes=p.stat().st_size,**cardinality(f),model=digest))
        if test=="bdd":
            mapping = old/"small1"/key.split("-q_")[0]/"trace.smv.map.json"
        elif test=="ctl":
            mapping = p.with_name("model.smv.map.json")
        else:
            mapping = p.with_name("base.smv.map.json")
        mapped_domain(mapping, rows[-1])
    with dest.open("x",newline="") as f:
        w = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__=="__main__":
    bounds(*(Path(p) for p in sys.argv[1:]))
