"""Secondary check on the same model, no auxiliary invariant."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from sensitivity import read, save, sha, require, HERE, PLAN, registry

SELECTED = ("59-historical-free-equal", "59-historical-free-different",
            "59-current-free-equal", "66-historical-free-equal")
KEYS = ["read_with_contents"]
LIMIT = 43200
DEPTH = 128


def prepare(source, dest):
    from package import archive
    import tempfile
    idx = read(source/"index.json")
    require(idx["plan"] == PLAN and set(idx["models"]) == set(registry()), "registration")
    files = {p:HERE/p for p in ("deep.py", "deep.md", "sensitivity.py", "registered.json", "conditions.py")}
    files["prepared/index.json"] = source/"index.json"
    for k in SELECTED:
        p = source/k/"model.smv"
        require(sha(p) == idx["models"][k]["sha256"], k)
        files["prepared/"+k+".smv"] = p
    with tempfile.TemporaryDirectory() as d:
        launcher = Path(d)/"launch.sh"
        t = (HERE/"launch.sh").read_text()
        require(t.count("sensitivity.py launch") == 1, "launch")
        launcher.write_text(t.replace("sensitivity.py launch", "deep.py launch"))
        archive(dest, {**files, "launch.sh":launcher})


def launch(source, out):
    from boundary import request, decode
    from xeon import run, SMV
    idx = read(source/"index.json")
    cmd = request(KEYS, DEPTH).replace("-a zigzag ", "-a dual -s forward ")
    out.mkdir()
    save(out/"plan.json", dict(models={k:idx["models"][k]["sha256"] for k in SELECTED},
         args=["-coi", "-int"], request=cmd, solver=sha(SMV), script=sha(Path(__file__)),
         design=sha(HERE/"deep.md"), limit=LIMIT))

    def one(k):
        d = out/k
        d.mkdir()
        model = d/"model.smv"
        model.write_bytes((source/(k+".smv")).read_bytes())
        require(sha(model) == idx["models"][k]["sha256"], k)
        proc = run(d, "nusmv", [SMV, "-coi", "-int"], LIMIT, cmd)
        log = d/"nusmv.log"
        ans = None if proc["rc"] or proc["timeout"] else decode(log.read_text(errors="replace"), KEYS, DEPTH)
        status = ("timeout" if proc["timeout"] else "invalid" if not ans else
                  "inconclusive" if None in ans.values() else "answered")
        save(d/"result.json",dict(model=sha(model), solver=proc, answers=ans, status=status,
                                  log_sha=sha(log), request_sha=sha(d/"request.txt")))
        print(k, status, proc["wall_s"], flush=True)
        return k, status

    with ThreadPoolExecutor(max_workers=len(SELECTED)) as pool:
        save(out/"end.json", dict(pool.map(one, SELECTED)))


if __name__ == "__main__":
    {"prepare":prepare,"launch":launch}[sys.argv[1]](*(Path(a) for a in sys.argv[2:]))
