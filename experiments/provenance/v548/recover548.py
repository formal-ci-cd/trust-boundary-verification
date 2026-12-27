"""Post-evaluation sensitivity arm. Only same-revision missing workflow files. No service execution."""

import hashlib
import sys
import urllib.error
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v541"))
from measure541 import FLAGS, check, load_units, pairs, reason, roles, save
from support541 import MISSING, fetch, url


def run(w, old, b, out):
    out.mkdir(mode=0o700)
    units = load_units(w)
    baseline = pairs.read(w / "final402/private.json")
    check(pairs.sha(b) == baseline["compiler"], "binary")
    cases = {}
    for i, prior in enumerate(baseline["trials"]):
        if i < 100 or prior.get("reason") != "missing":
            continue
        row = units[i]
        folder = w / "final402" / f"{i:03d}"
        support = {
            n: (old / "cohort/files" / (h + ".yml"), h)
            for n, h in row["support"].items()
        }
        check(
            all(pairs.sha(folder / Path(n).name) == h for n, (_, h) in support.items()),
            "input",
        )
        added = {}
        result = prior
        for j in range(8):
            match = MISSING.search((folder / "compile.log").read_text(errors="replace"))
            if not match:
                break
            name = match[1]
            check(
                Path(name).name.casefold()
                not in {Path(n).name.casefold() for n in support},
                "ambiguous",
            )
            try:
                raw = fetch(url(row, name))
            except urllib.error.HTTPError as e:
                result = {"status": "rejected", "reason": "http" + str(e.code)}
                break
            except urllib.error.URLError:
                result = {"status": "rejected", "reason": "network"}
                break
            h = hashlib.sha256(raw).hexdigest()
            local = out / h
            if not local.exists():
                local.write_bytes(raw)
            check(pairs.sha(local) == h, "bytes")
            support[name] = (local, h)
            added[name] = h
            folder = out / f"{i:03d}-{j}"
            result = pairs.compile_pair(b, folder, row["names"], support, FLAGS)
            if result["status"] == "flat":
                result.update(roles(pairs.read(folder / "model.smv.map.json")))
                break
            if result["status"] != "rejected":
                break
            result["reason"] = reason(folder)
            if result["reason"] != "missing":
                break
        cases[i] = {"additional": added, "result": result}
    check(len(cases) == 6, "coverage")
    save(out / "private.json", cases)
    print(
        Counter(
            t["result"].get("reason", t["result"]["status"]) for t in cases.values()
        )
    )


if __name__ == "__main__":
    run(*(Path(p).resolve() for p in sys.argv[1:]))
