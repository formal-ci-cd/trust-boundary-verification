"""Offline applicability of the October subset on the same fixed packet as the XEON run."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "public-cases/registry/evaluation"))
from check import SMV, packet, read


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(base, inputs, full):
    old = base / "old"
    out = base / "cross"
    out.mkdir()
    contracts = out / "empty-contracts.json"
    contracts.write_text("{}\n")
    reference = {r.parent.name: read(r)["inputs"] for r in full.glob("slot?/work/*/run.json")}
    cases = packet(inputs)
    if set(cases) != set(reference) or len(cases) != 20:
        raise ValueError("different inputs")
    for key, files in cases.items():
        d = out / key
        w = d / ".github/workflows"
        w.mkdir(parents=True)
        for f in files:
            name = Path(f.stem)
            if name.suffix not in {".yaml", ".yml"} or (w / name).exists():
                raise ValueError("ambiguous path")
            shutil.copyfile(f, w / name)
        hashes = [sha(w / f.stem) for f in files]
        if hashes != reference[key]:
            raise ValueError(key)
        result = dict(inputs=hashes, id=key)
        for kind in ("artifact", "cache"):
            cmd = [sys.executable, f"tools/evaluate_{kind}_subset.py", str(d),
                   "--nusmv", str(SMV), "--output", str(d / kind)]
            if kind == "cache":
                cmd += ["--composites", str(contracts), "--policy",
                        "historical-pre-2026-06-26" if key.startswith("cilium-") else "unknown"]
            start = time.monotonic()
            with (d / (kind + ".log")).open("wb") as log:
                p = subprocess.run(cmd, cwd=old, stdout=log, stderr=subprocess.STDOUT)
            info = dict(rc=p.returncode, seconds=round(time.monotonic()-start, 4),
                        log=sha(d / (kind + ".log")))
            if not p.returncode:
                path = d / kind / "analysis.json"
                report = read(path)
                rows = report["results"]
                info.update(report=sha(path), candidates=report.get("cachePairCandidates", report.get("candidateCount")),
                            paths=len(rows), statuses=dict(Counter(r["status"] for r in rows)),
                            models=len(list((d / kind).glob("*.smv"))))
                if kind == "cache" and report["workflowCount"] != len(files):
                    raise ValueError(key)
            result[kind] = info
        (d / "result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(key, [(result[k]["rc"], result[k].get("paths"), result[k].get("models"))
                    for k in ("artifact", "cache")], flush=True)


if __name__ == "__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
