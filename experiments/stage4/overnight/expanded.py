"""Second development trial. Retain each original query regardless of the suggested strengthening."""
from pathlib import Path
import re
import sys
import tempfile
import automatic
from package import archive
from sensitivity import HERE, require, save, sha


def facts(text):
    base = automatic.frozen(text)
    block = re.split(r"^(?:VAR|IVAR|DEFINE|ASSIGN|INIT)\b", text.split("\nFROZENVAR\n",1)[1],
                     maxsplit=1,flags=re.M)[0]
    domains = {n:set(contents.split(", ")) for n,contents in re.findall(r"^  (\w+) : \{([^}]+)\};$",block,re.M)}
    for a, op, b in re.findall(r"^INIT (\w+) (=|!=) (\w+)$",text,re.M):
        fact = f"({a} {op} {b})"
        if b in domains.get(a,()) and fact not in base:
            base.append(fact)
    return base


def variants(text, expr):
    yield from automatic.candidates(text,expr)
    draft = re.search(r"!?\bpr_draft_r\d+\b",expr)
    def guard(s):
        return f"({draft[0]} & ({s}))" if draft else s
    sources = dict.fromkeys(re.findall(r"\bobject_(\d+)\b",expr))
    for name, value in re.findall(r"\b(cache_source_j\d+_s\d+) = ([1-9]\d*)\b",expr):
        sources[str(int(value)-1)] = name+" = "+value
    for i, chosen in sorted(sources.items()):
        if f"  object_{i} : boolean;" not in text:
            continue
        saved = f"object_{i}"
        yield "saved", guard(saved)
        if chosen:
            yield "saved_selection", guard(saved+" | "+chosen)
            for family, condition in automatic.candidates(text,saved):
                if family in ("object","producer"):
                    yield family+"_selection",guard(condition+" | "+chosen)
    for term, job in re.findall(r"\b(outcome_(j\d+)_s\d+ = v[0-9a-f]+)\b",expr):
        yield "job_step",guard(f"{term} | !(pc_{job} in {{waiting, skipped, cancelled}})")


def extend(text, terms):
    extra, old, _ = automatic.extend(text,terms)
    require(extra.startswith("\nDEFINE\n") and old,"template")
    static = facts(text)
    additions = ["auto_frozen := "+" & ".join(static)]
    rows = {}
    for key, expr in terms.items():
        for family, hypothesis in variants(text,expr):
            name = f"auto_claim_{len(rows)}"
            rhs = key
            if hypothesis is not None:
                rhs += " | !auto_frozen"
            if hypothesis:
                rhs += f" | ({hypothesis})"
            additions.append(f"{name} := {rhs}")
            rows[name] = dict(query=key, family=family, extra=hypothesis)
    return "\nDEFINE\n"+"".join("  "+s+";\n" for s in additions), rows, static


def prepare(prev,root,dest):
    dest.mkdir()
    index = {}
    for key, original, terms in automatic.models(prev, root):
        extra, fields, frozen = extend(original.read_text(),terms)
        p = dest/(key+".smv")
        p.write_bytes(original.read_bytes()+extra.encode())
        index[key] = dict(model=sha(p), original=sha(original), fields=fields, facts=frozen)
    save(dest/"index.json",index)
    files = {p:HERE/p for p in ("automatic.py","sensitivity.py","conditions.py","expanded.py")}
    files["automatic-plan.md"] = HERE/"expanded-plan.md"
    files.update({"prepared/"+p.name:p for p in dest.iterdir()})
    with tempfile.TemporaryDirectory() as temp:
        shell = Path(temp)/"launch.sh"
        shell.write_text((HERE/"launch.sh").read_text().replace("sensitivity.py launch","automatic.py launch"))
        archive(root/(dest.name+".tgz"), {**files,"launch.sh":shell})
    print(len(index),sum(len(r["fields"]) for r in index.values()))


if __name__=="__main__":
    prepare(*(Path(v) for v in sys.argv[1:]))
