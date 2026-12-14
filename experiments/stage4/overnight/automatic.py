"""Generate candidate invariant violations. No labels, prior solver answers or case rules."""
import re
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from sensitivity import HERE, save, read, require, sha

DEPTH = 4
ALGORITHMS = ("zigzag","dual")
LIMIT = 43200


def frozen(text):
    block = text.split("\nFROZENVAR\n",1)[1]
    block = re.split(r"^(?:VAR|IVAR|DEFINE|ASSIGN|INIT)\b",block,maxsplit=1,flags=re.M)[0]
    names = set(re.findall(r"^  (\w+) :",block,re.M))
    constants = set(re.search(r"^CONSTANTS (.*);$", text, re.M)[1].split(", "))
    constants.update(("TRUE","FALSE"))
    facts = [f"({a} {op} {b})" for a,op,b in re.findall(r"^INIT (\w+) (=|!=) (\w+)$",text,re.M)
             if a in names and b in (constants | names)]
    require(facts, "no static facts")
    return facts


def candidates(text, expr):
    yield "plain", None
    yield "frozen", ""
    # All additions are disjoined with the entire original predicate. A bad guess can
    # prevent a proof, never establish one merely because some states were removed.
    draft = re.search(r"!?\bpr_draft_r\d+\b",expr)
    def guarded(s):
        return f"({draft[0]} & ({s}))" if draft else s
    objects = set(re.findall(r"\bobject_(\d+)\b",expr))
    for selected, slot in re.findall(r"\b(cache_source_j\d+_s\d+) = ([1-9]\d*)\b",expr):
        yield "selection",guarded(f"{selected} = {slot}")
        objects.add(str(int(slot)-1))
    for i in sorted(objects):
        if f"  object_{i}_armed : boolean;" in text:
            aux = f"object_{i} | object_{i}_armed"
            yield "object",guarded(aux)
            # A post hook writes the object in the producer's transition.
            start = text.split(f"  next(object_{i}) := case\n",1)
            if len(start) == 2:
                clause = start[1].split("\n  esac;",1)[0]
                jobs = set(re.findall(r"\bpc_(j\d+) = post\d+",clause))
                if len(jobs)==1:
                    job, = jobs
                    yield "producer",guarded(f"{aux} | !(pc_{job} in {{waiting, skipped, cancelled}})")
    for name, value in re.findall(r"\b(outcome_j\d+_s\d+) = (v[0-9a-f]+)\b",expr):
        yield "step", guarded(f"{name} = {value}")


def extend(text, terms):
    require(not re.search(r"^\s*(FAIRNESS|JUSTICE|COMPASSION)\b|\bauto_(?:frozen|claim_\d+)\b",text,re.M),
            "unexpected module")
    facts = frozen(text)
    rows = OrderedDict()
    fields = ["auto_frozen := " + " & ".join(facts)]
    for key, expr in terms.items():
        require(re.fullmatch(r"\w+",key) and text.count(f"\n  {key} := {expr};\n")==1, key)
        for family, extra in candidates(text,expr):
            name = f"auto_claim_{len(rows)}"
            rhs = key
            if extra is not None:
                rhs += " | !auto_frozen"
            if extra:
                rhs += f" | ({extra})"
            rows[name] = dict(query=key,family=family,extra=extra)
            fields.append(name+" := "+rhs)
    added = "\nDEFINE\n"+"".join("  "+s+";\n" for s in fields)
    return added, dict(rows), facts


def models(prev, root):
    for family, src in [("route",prev/"routes1"),("scope",prev/"scope2"),("condition",root/"sensitivity")]:
        idx = read(src/"index.json")
        for key, item in idx.get("models",idx).items():
            p = src/key/"model.smv" if family=="condition" else src/(key+".smv")
            require(sha(p)==item["sha256"],p)
            yield family+"-"+key,p,item.get("terms",item.get("queries"))


def prepare(prev, root, dest):
    from package import archive
    import tempfile
    dest.mkdir()
    index = {}
    for k, original, terms in models(prev, root):
        addition, fields, facts = extend(original.read_text(),terms)
        p = dest/(k+".smv")
        p.write_bytes(original.read_bytes()+addition.encode())
        index[k] = dict(model=sha(p), original=sha(original), fields=fields, facts=facts)
    require(len(index)==36 and sum(len(set(x["query"] for x in r["fields"].values())) for r in index.values())==168,
            "grid")
    save(dest/"index.json",index)
    files = {p:HERE/p for p in ("automatic.py","automatic-plan.md","sensitivity.py","conditions.py")}
    files.update({"prepared/"+p.name:p for p in dest.iterdir()})
    with tempfile.TemporaryDirectory() as temp:
        shell = Path(temp)/"launch.sh"
        shell.write_text((HERE/"launch.sh").read_text().replace("sensitivity.py launch","automatic.py launch"))
        archive(root/(dest.name+".tgz"), {**files,"launch.sh":shell})
    print(len(index),sum(len(r["fields"]) for r in index.values()))


def launch(source,out):
    from boundary import request,decode
    from xeon import run, SMV
    index = read(source/"index.json")
    out.mkdir()
    save(out/"plan.json",dict(index=sha(source/"index.json"), script=sha(Path(__file__)), solver=sha(SMV),
                             depth=DEPTH, limit=LIMIT, design=sha(HERE/"automatic-plan.md")))
    def one(work):
        k, algo = work
        d = out/(k+"."+algo)
        d.mkdir()
        entry = index[k]
        p = d/"model.smv"
        p.write_bytes((source/(k+".smv")).read_bytes())
        require(sha(p)==entry["model"],k)
        keys = list(entry["fields"])
        cmd = request(keys,DEPTH)
        if algo=="dual":
            cmd = cmd.replace("-a zigzag ","-a dual -s forward ")
        proc = run(d,"nusmv",[SMV,"-int"],LIMIT,cmd)
        log = d/"nusmv.log"
        ans = None if proc["rc"] or proc["timeout"] else decode(log.read_text(errors="replace"),keys,DEPTH)
        status = "timeout" if proc["timeout"] else "invalid" if ans is None else "processed"
        save(d/"result.json",dict(solver=proc,model=sha(p),request_sha=sha(d/"request.txt"),
                                  log_sha=sha(log),answers=ans,status=status))
        print(d.name,status,proc["wall_s"],flush=True)
        return d.name,status
    work = [(k,a) for k in index for a in ALGORITHMS]
    with ThreadPoolExecutor(max_workers=len(work)) as pool:
        save(out/"end.json",dict(pool.map(one,work)))


if __name__=="__main__":
    {"prepare":prepare,"launch":launch}[sys.argv[1]](*(Path(v) for v in sys.argv[2:]))
