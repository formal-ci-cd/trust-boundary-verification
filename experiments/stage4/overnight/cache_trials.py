"""Compile two small frozen YAML files. Inspect CTL first on the exact model used for the SAT comparison."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
from matrix import commands, decode as parse_ctl
from cache_controls import fixture, plan
from sensitivity import HERE, require, read, save, sha
from routes import atom
from expanded import extend
from package import archive
from automatic import launch as launch_sat, LIMIT

REGISTERED = "2711eaba203c72af3e1afbaa3244b12e7ea53ba940dbba3ce256e4cd89241b37"
RULES = {"automatic.py":"668b826abd41376f47637a1853f79a5a65e432498ef94b789288c9d75812766f",
         "expanded.py":"be09603cef6e56fcc39c999e266dcc944241b4f4fdc9467602f6830cd264c73a"}


def registered(p):
    require(sha(p)==REGISTERED and read(p)==plan(),"cache expectations")
    require(all(sha(HERE/k)==v for k,v in RULES.items()),"changed solver templates")
    return read(p)


def questions(cfg, mapping):
    source, timing, finish, relation, layout = cfg["case"]
    p, c, s = (0,1,0) if layout=="normal" else (1,0,2)
    obj, = [o for o in mapping["objects"] if o["cache"]]
    require((obj["job"],obj["step"],obj["post"],obj["id"])==(p,1,timing=="post",f"object_{p}"),cfg)
    src, dst = f"version_j{p}_s1",f"version_j{c}_s{s}"
    require(all(mapping["variables"][v]["kind"]=="FROZENVAR" for v in (src,dst)),cfg)
    init = src+(" != " if relation=="version" else " = ")+dst
    saved = obj["id"]
    selected = f"cache_source_j{c}_s{s} = {p+1}"
    file = f"file_j{c}_"+atom("/workspace/record.txt")
    ok, failed = atom("success"), atom("failure")
    q = dict(q_active=f"outcome_j{p}_s0 = {ok} & outcome_j{c}_s{s} = {ok}",
             q_saved=saved, q_early=f"{saved} & pc_j{p} = s2",
             q_failed=f"{saved} & outcome_j{p}_s2 = {failed}", q_selected=selected,
             q_landed=f"{selected} & pc_j{c} = s{s+1} & {file} & {file}_shared",
             q_consumed=f"{selected} & outcome_j{c}_s{s+1} = {ok} & {file}_shared")
    require(set(q)==set(cfg["expected"]), cfg)
    return q, "\nINIT "+init+"\nDEFINE\n"+"".join(f"  {k} := {v};\n" for k,v in q.items())


def build(binary, design, dest):
    configs = registered(design)
    dest.mkdir()
    index = {}
    for key, cfg in configs.items():
        d = dest/key
        d.mkdir()
        for name, value in fixture(cfg["case"]).items():
            (d/name).write_text(value)
            require(sha(d/name)==cfg["inputs"][name],d)
        with (d/"compile.log").open("xb") as f:
            subprocess.run([binary,"compile","first.yml","second.yml","--scenario","scenario.json",
                            "--output","base.smv"],cwd=d,stdout=f,stderr=f,check=True)
        m = d/"base.smv.map.json"
        q, extra = questions(cfg,read(m))
        base = d/"base.smv"
        text = base.read_text()+extra
        addition, fields, frozen = extend(text,q)
        p = dest/(key+".smv")
        p.write_text(text+addition)
        index[key] = dict(model=sha(p),original=sha(base),mapping=sha(m),fields=fields,facts=frozen,keys=list(q))
    save(dest/"index.json",index)
    save(dest/"origin.json",dict(compiler=sha(binary),registration=REGISTERED,rules=RULES))
    print("models",len(index),"targets",sum(len(v["keys"]) for v in index.values()),
          "candidates",sum(len(v["fields"]) for v in index.values()))


def pack(source,dest):
    a = HERE.parent/"assurance"
    files = {p:HERE/p for p in ["automatic.py","expanded.py","automatic-plan.md","conditions.py","cache-plan.md",
             "sensitivity.py","cache_controls.py","cache_trials.py","package.py"]}
    files.update({p:a/p for p in ("matrix.py","controls.py","compact.py","routes.py")})
    files.update({"prepared/"+p.name:p for p in source.iterdir() if p.is_file()})
    with tempfile.TemporaryDirectory() as d:
        launch = Path(d)/"launch.sh"
        launch.write_text((HERE/"launch.sh").read_text().replace("sensitivity.py launch","cache_trials.py launch"))
        archive(dest,{**files,"launch.sh":launch})


def launch(source, dest):
    from xeon import SMV, run
    dest.mkdir()
    index = read(source/"index.json")
    require(len(index)==128 and read(source/"origin.json")["rules"]==RULES,"grid")
    require(all(sha(HERE/n)==s for n,s in RULES.items()),"rules")
    base = dest/"ctl"
    base.mkdir()
    save(base/"plan.json",dict(index=sha(source/"index.json"),script=sha(Path(__file__)),
                               solver=sha(SMV),limit=LIMIT))
    def one(key):
        d = base/key
        d.mkdir()
        p = d/"model.smv"
        p.write_bytes((source/(key+".smv")).read_bytes())
        require(sha(p)==index[key]["model"],key)
        syms = {q:q for q in index[key]["keys"]}
        proc = run(d,"nusmv",[SMV,"-dynamic","-int"],LIMIT,commands(syms))
        log = d/"nusmv.log"
        status = "timeout" if proc["timeout"] else "invalid"
        ans = None
        if proc["rc"]==0 and not proc["timeout"]:
            try:
                ans = parse_ctl(log.read_text(),syms)
                status = "answered"
            except (ValueError,TypeError):
                pass
        save(d/"result.json",dict(status=status,solver=proc,model=sha(p),answers=ans,
                                  log_sha=sha(log),request_sha=sha(d/"request.txt")))
        return key,status
    with ThreadPoolExecutor(max_workers=len(index)+1) as pool:
        sat = pool.submit(launch_sat,source,dest/"sat")
        save(base/"end.json",dict(pool.map(one,index)))
        sat.result()
    save(dest/"end.json",dict(ctl=sha(base/"end.json"),sat=sha(dest/"sat/end.json")))


if __name__=="__main__":
    {"build":build,"pack":pack,"launch":launch}[sys.argv[1]](*(Path(p).resolve() for p in sys.argv[2:]))
