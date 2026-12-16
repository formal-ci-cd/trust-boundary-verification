"""Check fixed save and restore entry points against their own official metadata."""

import hashlib
import importlib.util
import json
import re
import sys
from itertools import product
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("previous_contracts", root / "v4/contracts.py")
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
sys.path.insert(0, str(root / "v6"))
from long_order import check, read, sha


def revisions():
    rows = read(prior.CAT)
    revs = sorted({x["revision"] for x in rows if x["reference"].startswith("actions/cache@")})
    check(len(revs) == 4 and all(re.fullmatch(r"[a-f0-9]{40}", s) for s in revs), "catalog")
    return revs


def compare(base):
    results = []
    for rev, op in product(revisions(), ("save", "restore")):
        name = "actions/cache/" + op
        verified = prior.check(
            base, {"reference": name + "@" + rev, "revision": rev, "basis": name + "@v4"}
        )
        before = base / "cache" / verified["basis_revision"]
        after = base / "cache" / rev

        def fingerprint(d, op=op):
            ts = {str(f.relative_to(d)): sha(f) for f in (d / "src").rglob("*.ts")}
            meta = (d / op / "action.yml").read_bytes()
            return ts, re.sub(rb"(?m)^( *using: *['\x22]?)node[0-9]+", rb"\1node", meta)

        ts, meta = fingerprint(after)
        check(ts and (ts, meta) == fingerprint(before), "source change")
        check(
            hashlib.sha256(json.dumps(ts, sort_keys=True).encode()).hexdigest()
            == verified["ts_digest"],
            "archive",
        )
        check(verified["metadata_sha256"] == sha(after / op / "action.yml"), "entry point")
        results.append(verified)
    return results


def make(d, base):
    d.mkdir()
    verified = compare(base)
    (d / "approved.json").write_text(json.dumps(verified, indent=2) + "\n")
    index = {}
    for rev, side, condition in product(
        revisions(), ("store", "fetch", "both"), ("normal", "miss", "lookup", "skip")
    ):
        source = rev if side in ("store", "both") else "v4"
        dest = rev if side in ("fetch", "both") else "v4"
        key = "other" if condition == "miss" else "first"
        skip = "        if: false\n" if condition == "skip" else ""
        opt = "          lookup-only: true\n" if condition == "lookup" else ""
        text = f"""on: push
jobs:
  store:
    runs-on: ubuntu-latest
    steps:
      - run: |
          mkdir -p out
          echo amber > out/item.txt
      - uses: actions/cache/save@{source}
{skip}        with:
          path: out
          key: first
  fetch:
    needs: store
    runs-on: ubuntu-latest
    steps:
      - uses: actions/cache/restore@{dest}
        with:
          path: out
          key: {key}
{opt}      - run: cat out/item.txt
"""
        label = f"{rev[:8]}-{side}-{condition}"
        index[label] = {
            "text": text,
            "reference": text.replace(rev, "v4"),
            "save": condition != "skip",
            "receive": condition == "normal",
        }
    check(len(index) == 48, "sample")
    (d / "index.json").write_text(json.dumps(index, sort_keys=True, indent=2))
    print(sha(d / "approved.json"), sha(d / "index.json"))


if __name__ == "__main__":
    make(*map(Path, sys.argv[1:]))
