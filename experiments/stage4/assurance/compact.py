"""Offline equivalence by exact DEFINE expansion, and erasure of cache source observers."""
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
SAME_STORE = HERE.parent / "composite/same-store.json"
DEFINE = re.compile(rb"^  (cache_guard_\d+) := (.+);\n", re.M)
NAME = re.compile(rb"\bcache_guard_\d+\b")
SOURCES = re.compile(rb"^  cache_source_j\w+ : 0\.\.\d+;\n|^  init\(cache_source_j\w+\) := 0;\n"
                     rb"|^  next\(cache_source_j\w+\) := (?:case\n(?:    [^\n]+\n)+  esac;|cache_source_j\w+;)\n", re.M)


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def require(ok, why):
    if not ok:
        raise ValueError(why)


def expand(model):
    found = DEFINE.findall(model)
    defs = dict(found)
    require(len(found) == len(defs), "duplicate guard")
    complete = {}
    for name in sorted(defs, key=lambda k: int(k.split(b"_")[-1])):
        complete[name] = NAME.sub(lambda m: complete[m[0]], defs[name])
    stripped = DEFINE.sub(b"", model)
    stripped = re.sub(rb"^DEFINE\n(?=INIT |ASSIGN\n)", b"", stripped, flags=re.M)
    return NAME.sub(lambda m: complete[m[0]], stripped), len(defs)


def build(binary, original, out):
    index = read(original/"index.json")
    require(len(index)==11, "expected 11 configurations")
    out.mkdir()
    rows = []
    for k, data in index.items():
        src = original/k
        require(sha(src/"model.smv") == data["model"] and sha(src/"scenario.json")==data["scenario"], k)
        m = read(src/"model.smv.map.json")
        paths = [Path(w["source"]) for w in m["ir"]["workflows"]]
        require(len(paths)==7 and [sha(p) for p in paths]==data["input_sha"],k)
        d = out/k
        d.mkdir()
        opts = ["--trace-uses","--share-cache-guards","--no-job-limit","--scenario",src/"scenario.json"]
        if data["composite"]:
            opts.extend(["--composite-sources",SAME_STORE])
        ref = (src/"model.smv").read_bytes()
        row = dict(case=k,original=len(ref),original_sha256=data["model"])
        for tag in ("compact","trace"):
            p = d / (tag+".smv")
            start = time.monotonic()
            cmd = [binary,"compile",*paths,*opts,"--output",p]
            if tag=="trace":
                cmd += ["--trace-cache-sources"]
            with (d/(tag+".log")).open("xb") as log:
                subprocess.run(cmd,check=True,stdout=log,stderr=log)
            row[tag+"_seconds"] = round(time.monotonic()-start,4)
            output = p.read_bytes()
            if tag=="compact":
                expected, count = expand(output)
                require(expected==ref, "different guards "+k)
                row.update(defines=count,compact=len(output),compact_sha256=sha(p))
                require(m==read(d/"compact.smv.map.json"),k+" mapping")
            else:
                require(SOURCES.sub(b"",output)==(d/"compact.smv").read_bytes(),"observer interference "+k)
                mapping = read(d/"trace.smv.map.json")
                sources = [v for v in mapping["variables"] if v.startswith("cache_source_j")]
                for name in sources:
                    del mapping["variables"][name]
                require(m==mapping and bool(sources)==data["composite"],k+" trace mapping")
                row.update(observers=len(sources),trace=len(output),trace_sha256=sha(p))
        rows.append(row)
        print(k,row["original"],row["compact"],row["trace"],row["observers"],flush=True)
    with (out/"compact.csv").open("x") as f:
        w=csv.DictWriter(f,rows[0],lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    build(*(Path(v).resolve() for v in sys.argv[1:]))
