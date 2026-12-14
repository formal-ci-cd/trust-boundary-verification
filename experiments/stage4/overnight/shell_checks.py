"""Symmetric replay of exactly the same cases on the base and patched compilers."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from compact import require, sha, read
from matrix import commands, decode, BIN
from oracle import inputs, plan, FILES
from routes import atom

PIN = "cc0827966b60273bd7ee902288ad56d5e533bddcd43b55356aa97959b109b029"
HERE = Path(__file__).resolve().parent


def save(p, obj):
    with p.open("x") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def grid(source):
    require(sha(source) == PIN and read(source) == plan(), "registration")
    return read(source)


def additions(mapping):
    mid = mapping["ir"]["jobs"][1]["steps"][1]
    ops = mid["operations"]
    require(len(ops) == 1 and ops[0]["kind"] == "Program" and
            len(ops[0]["program"]["instructions"]) == 3, mid)
    members = {m["relative_path"]:m["presence"] for m in mapping["members"] if m["object"]=="object_0"}
    require(set(members) == set(FILES), members)
    q = {}
    for bit in (0,1):
        key = f"q_{bit}"
        condition = ("" if bit else "!") + members[FILES[1]]
        success, failure = [f"outcome_j1_s1 = {atom(s)}" for s in ("success","failure")]
        active = (f"({condition} & outcome_j1_s0 = {atom('success')} & "
                  f"({success} | {failure}))")
        point = f"{active} & pc_j1 = s2"
        q[key+"_success"] = f"{point} & {success}"
        q[key+"_failure"] = f"{point} & {failure}"
        for i, path in enumerate(FILES):
            site, = [s for s in mapping["use_sites"]
                     if s["kind"].startswith("candidate-") and s["file"] == "/workspace/"+path]
            direct = site["direct_artifact"]
            require(site["job"] == 1 and site["step"] == 2 and direct["members"] == {"1":members[path]}, path)
            file = "file_j1_"+atom(site["file"])
            require(direct["tag"] == "direct_"+file, file)
            label = key+f"_{i}"
            q[label+"_exists"] = f"{point} & {file}"
            q[label+"_shared"] = f"{point} & {file}_shared"
            q[label+"_direct"] = f"{point} & direct_{file} = 1"
            q[label+"_use"] = f"{active} & {direct['privileged_symbol']}"
    return ("\nDEFINE\n" + "".join(f"  {k} := {v};\n" for k,v in q.items())).encode(), {k:k for k in q}


def trial(binary, d, row):
    d.mkdir()
    for name, body in inputs(row["sequence"]).items():
        (d/name).write_text(body)
        require(sha(d/name)==row["inputs"][name], d)
    args = [binary,"compile","first.yml","second.yml","--scenario","scenario.json","--output","model.smv"]
    phase = "compile"
    result = dict(index=row["index"])
    try:
        with (d/"compile.log").open("xb") as f:
            subprocess.run(args, cwd=d, stdout=f, stderr=f, check=True)
        phase = "translation"
        mapping = d/"model.smv.map.json"
        model = d/"model.smv"
        result.update(mapping=sha(mapping), original=sha(model))
        extra, syms = additions(read(mapping))
        require(set(syms)==set(row["expected"]), d)
        with model.open("ab") as f:
            f.write(extra)
        (d/"request.txt").write_text(commands(syms))
        phase = "solver"
        with (d/"nusmv.log").open("xb") as f:
            proc = subprocess.run([BIN,"-dynamic","-int"],input=commands(syms).encode(),cwd=d,
                                  stdout=f, stderr=f, timeout=43200)
        require(proc.returncode == 0, d)
        answers = decode((d/"nusmv.log").read_text(),syms)
        result.update(rc=proc.returncode, model=sha(model), answers=answers, status="answered",
                      request=sha(d/"request.txt"), log=sha(d/"nusmv.log"))
    except subprocess.TimeoutExpired:
        result["status"] = "timeout"
    except (ValueError,KeyError,subprocess.CalledProcessError) as exc:
        result.update(status=phase, detail=str(exc)[:400])
    save(d/"result.json",result)
    return result["status"]


def run(binary, source, dest):
    cases = grid(source)
    dest.mkdir()
    save(dest/"meta.json", dict(binary=sha(binary), solver=sha(Path(BIN)), script=sha(Path(__file__)),
                                 predictions=PIN, limit=43200))
    def block(i):
        return [trial(binary,dest/f'{row["index"]:04}',row) for row in cases[i:i+24]]
    blocks = range(0,len(cases),24)
    with ThreadPoolExecutor(max_workers=len(blocks)) as workers:
        counts = Counter(x for group in workers.map(block,blocks) for x in group)
    save(dest/"end.json", counts)
    print(counts,flush=True)


def pack(tree, predictions, dest):
    from package import archive
    a = HERE.parent/"assurance"
    grid(predictions)
    names = subprocess.check_output(["git","ls-files","Cargo.lock","Cargo.toml","src","assets"],text=True)
    files = {p:tree/p for p in names.splitlines()}
    files.update({p:a/p for p in ["controls.py","compact.py","matrix.py","routes.py"]})
    files.update({p:HERE/p for p in ["oracle.py","shell_checks.py","shell-plan.md"]})
    with tempfile.TemporaryDirectory() as d:
        launch = Path(d)/"launch.sh"
        text = (a/"launch-matrix.sh").read_text()
        require(text.count("matrix.py ")==1, "launch")
        launch.write_text(text.replace("matrix.py ", "shell_checks.py run "))
        archive(dest,{**files, "predictions.json":predictions, "launch.sh":launch})


if __name__ == "__main__":
    {"pack":pack, "run":run}[sys.argv[1]](*(Path(p).resolve() for p in sys.argv[2:]))
