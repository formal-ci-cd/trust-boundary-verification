"""Rebuild the short route panels in an empty directory, re-read raw logs and compare."""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

V = Path(__file__).resolve().parents[1]
PANELS = {
    247: "routes247",
    249: "probe249",
    248: "check248",
    251: "check251",
    252: "pairs252",
    253: "multi253",
    254: "check254",
    256: "previous256",
}


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    def unique(items):
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError("duplicate field")
        return obj

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def compare(n, raw):
    actual = read(raw)
    path = V / f"v{n}"
    if n == 247:
        index = {
            k: (model, aggregate, answers)
            for k, model, aggregate, answers, _ in map(
                json.loads, (path / "answers.jsonl").read_text().splitlines()[1:]
            )
        }

        def bits(a):
            if len(a) != 13 or not all(type(v) is bool for v in a):
                raise ValueError("invalid answer")
            return "".join(str(int(v)) for v in a)

        observed = {
            k: (r["model"], bits(r["aggregate"]), [bits(a) for a in r["answers"]])
            for k, r in actual["rows"].items()
        }
        if len(observed) != 573 or observed != index:
            raise ValueError("unscoped answers")
        return len(index)
    if n == 249:
        old = read(path / "results.json")
        if (
            len(actual) != 125
            or old.keys() != actual.keys()
            or any(
                old[k][t] != v[t]
                for k, v in actual.items()
                for t in ("model", "probe", "answers")
            )
        ):
            raise ValueError("joint delivery")
        return len(old)
    if n == 256:
        old = read(path / "results.json")["rows"]
        new = actual["rows"]
        if len(new) != 148 or old.keys() != new.keys():
            raise ValueError("archive")
        for k, prior in old.items():
            row = new[k]
            if "unknown" in prior:
                if prior["unknown"] != row.get(
                    "unknown"
                ) or "no-object-candidate" not in row.get("detail", ""):
                    raise ValueError((k, "changed refusal"))
            elif "unknown" in row or any(
                row[t] != prior[t] for t in ("model", "answer", "diagnostics")
            ):
                raise ValueError((k, "changed observations"))
        return len(new)
    subprocess.run([sys.executable, "-B", path / f"recount{n}.py", raw], check=True)
    return len(actual["rows"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    root = args.output.resolve()
    b = args.binary.resolve(strict=True)
    if not args.audit:
        root.mkdir()

    def tools():
        return {"binary": digest(b), "solver": digest(Path(shutil.which("NuSMV")))}

    meta = tools()
    inventory = {}
    for n, script in PANELS.items():
        prefix = V / f"v{n}"
        dst = root / f"v{n}"
        target = [root / "v247", dst] if n == 249 else [dst, b]
        cmd = [sys.executable, "-B", prefix / f"{script}.py", *target]
        print("running", n, flush=True)
        start = time.monotonic()
        if not args.audit:
            subprocess.run(cmd, check=True)
        subprocess.run([*cmd, "--audit"], check=True)
        rows = dst / "results.json"
        count = compare(n, rows)
        inventory[str(n)] = {"rows": count, "results": digest(rows)}
        print(n, count, "checked", round(time.monotonic() - start, 1), "s", flush=True)
    summary = {"meta": meta, "panels": inventory}
    manifest = root / "replay.json"
    if not args.audit:
        with manifest.open("x") as out:
            json.dump(summary, out, sort_keys=True, indent=2)
            out.write("\n")
    if read(manifest) != summary or tools() != meta:
        raise ValueError("changed inputs or results")
    print("all panels reconciled", flush=True)


if __name__ == "__main__":
    main()
