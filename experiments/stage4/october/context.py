"""Supplementary safety checks for all seven archived YAMLs in each Cache control."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load(p):
    return json.loads(p.read_text())


def prepare(base):
    composite = Path(__file__).resolve().parents[1] / "composite"
    out = base / "full-context"
    out.mkdir()
    cases = {}
    for i in range(59, 69):
        r = load(base / "rust" / str(i) / "result.json")
        source = base / "captured" / r["original_run"] / ".github/workflows"
        paths = [source / name for name in ("bundle-size.yml", "release.yml")]
        paths += sorted(set(source.glob("*.yml")) - set(paths))
        if len(paths) != 7 or any(sha(p) != r["files"][p.name] for p in paths[:2]):
            raise ValueError(i)
        scenario = load(composite / ("mitigation.json" if i in (66, 67) else "pre-incident.json"))
        for policy in (["historical", "current"] if i == 67 else ["historical"]):
            name = str(i) if i != 67 else "67-" + policy
            d = out / name
            d.mkdir()
            if policy == "current":
                scenario["cache_policy"] = "github-current-2026-11-14"
            (d / "scenario.json").write_text(json.dumps(scenario, indent=2) + "\n")
            extra = ["--composite-sources", composite / "same-store.json"] if i != 68 else []
            cmd = [base / "current", "compile", *paths, "--scenario", d / "scenario.json", "--trace-uses",
                   "--no-job-limit", *extra, "--output", d / "model.smv"]
            with (d / "compile.log").open("wb") as log:
                proc = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT)
            if proc.returncode:
                cases[name] = dict(variant=r["variant"], input_sha=[sha(p) for p in paths],
                                   scenario=sha(d / "scenario.json"), composite=bool(extra),
                                   error=(d / "compile.log").read_text().strip(), rc=proc.returncode)
                print(name, cases[name]["error"])
                continue
            m = load(d / "model.smv.map.json")
            if len(m["ir"]["workflows"]) != 7:
                raise ValueError("workflow count")
            cases[name] = dict(variant=r["variant"], input_sha=[sha(p) for p in paths],
                               scenario=sha(d / "scenario.json"), composite=bool(extra),
                               jobs=len(m["ir"]["jobs"]), objects=len(m["objects"]),
                               model=sha(d / "model.smv"), bytes=(d / "model.smv").stat().st_size,
                               coverage=m["verdict"])
            print(name, cases[name]["jobs"], cases[name]["objects"])
    (out / "index.json").write_text(json.dumps(cases, indent=2) + "\n")


def launch(source, out):
    from safety_only import solve, save, KEYS, SMV, LIMIT
    cases = load(source / "index.json")
    keys = {str(i) for i in range(59, 69) if i != 67} | {"67-current", "67-historical"}
    available = [k for k in keys if "model" in cases.get(k, {})]
    if set(cases) != keys or not available or any("error" not in cases[k] for k in keys-set(available)):
        raise ValueError("incomplete translation ledger")
    if any(sha(source / k / "model.smv") != cases[k]["model"] for k in available):
        raise ValueError("changed model set")
    out.mkdir()
    save(out / "plan.json", dict(cases=cases, solver=sha(SMV), properties=KEYS, limit=LIMIT))

    def worker(key):
        d = out / key
        d.mkdir()
        shutil.copyfile(source / key / "model.smv", d / "model.smv")
        r = solve(d)
        r["coverage"] = cases[key]["coverage"]
        save(d / "run.json", r)
        print(key, r["status"], flush=True)
        return key, r["status"]

    with ThreadPoolExecutor(max_workers=len(available)) as pool:
        save(out / "end.json", dict(pool.map(worker, sorted(available))))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        prepare(Path(sys.argv[1]).resolve())
    else:
        launch(*(Path(p).resolve() for p in sys.argv[1:]))
