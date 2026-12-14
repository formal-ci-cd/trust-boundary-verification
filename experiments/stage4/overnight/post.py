"""Incremental check of post timing candidates. Read only base models and their question definitions."""
import re
from pathlib import Path
import sys
import tempfile
from cache_trials import registered, questions
from sensitivity import HERE, read, sha, save, require
from package import archive
from expanded import facts


def extend(text, terms):
    static = facts(text)
    rows = {}
    definitions = ["auto_frozen := " + " & ".join(static)]
    for query, expr in terms.items():
        require(text.count(f"\n  {query} := {expr};\n")==1, query)
        objects = dict.fromkeys(re.findall(r"\bobject_(\d+)\b",expr))
        for selector,slot in re.findall(r"\b(cache_source_j\d+_s\d+) = ([1-9]\d*)\b",expr):
            objects[str(int(slot)-1)] = selector+" = "+slot
        for i, chosen in sorted(objects.items()):
            obj = f"object_{i}"
            start = text.split(f"  next({obj}) := case\n",1)
            if len(start)!=2:
                continue
            clause = start[1].split("\n  esac;",1)[0]
            post = set(re.findall(r"\b(pc_j\d+) = post(\d+)",clause))
            if len(post)!=1:
                continue
            (pc, step), = post
            dom = re.search(rf"^  {pc} : \{{([^}}]+)\}};",text,re.M)[1].split(", ")
            later = [v for v in dom if v in {"done","failed","cancelled"} or
                     (re.fullmatch(r"post\d+",v) and int(v[4:])>int(step))]
            order = f"{obj} & !({pc} in {{" + ", ".join(later) + "})"
            blocked = f"{pc} = post{step} | {obj}" + (f" | {chosen}" if chosen else "")
            for family, aux in (("post_order",order), ("post_disabled",blocked)):
                label = f"auto_claim_{len(rows)}"
                definitions.append(f"{label} := {query} | !auto_frozen | ({aux})")
                rows[label] = dict(query=query, family=family, extra=aux)
    return "\nDEFINE\n"+"".join("  "+s+";\n" for s in definitions), rows, static


def prepare(root,dest):
    design = registered(root/"cache-plan.json")
    source = root/"cache-x"
    dest.mkdir()
    index = {}
    for k, cfg in design.items():
        d = source/k
        q, extra = questions(cfg,read(d/"base.smv.map.json"))
        core = (d/"base.smv").read_text()+extra
        addition, fields, static = extend(core,q)
        if not fields:
            continue
        p = dest/(k+".smv")
        p.write_text(core+addition)
        index[k] = dict(model=sha(p),original=sha(d/"base.smv"),fields=fields,facts=static)
    require(len(index)==64,"post fixtures")
    save(dest/"index.json",index)
    files = {p:HERE/p for p in ["automatic.py","sensitivity.py","conditions.py","post.py"]}
    files["automatic-plan.md"] = HERE/"post-plan.md"
    files.update({"prepared/"+p.name:p for p in dest.iterdir()})
    with tempfile.TemporaryDirectory() as temp:
        shell = Path(temp)/"launch.sh"
        shell.write_text((HERE/"launch.sh").read_text().replace("sensitivity.py launch","automatic.py launch"))
        archive(root/(dest.name+".tgz"),{**files,"launch.sh":shell})
    print(len(index),sum(len(r["fields"]) for r in index.values()))


if __name__=="__main__":
    prepare(*(Path(p) for p in sys.argv[1:]))
