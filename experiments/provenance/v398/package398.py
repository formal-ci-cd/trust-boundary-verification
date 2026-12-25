"""Losslessly archive the diagrams and compact comparative ledger. Do not copy solver banners."""

import gzip
import lzma
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v391"))
from ends391 import expected
from measure398 import TOOLS, diff, encode, evaluate, fixed, need, read, sha

D = Path(__file__).resolve().parent
FIELDS = (
    "no_boundary_outcome_saved_entry_branch",
    "no_boundary_outcome_saved",
    "no_pr_artifact_boundary",
    "to_success",
)


def summarize(out, subset):
    spec, ref = fixed()
    if subset:
        ref = {tuple(p): ref[tuple(p)] for p in spec["pilot"]}
    pairs = out["pairs"]
    need(
        out["tools"] == TOOLS
        and out["spec"] == spec
        and pairs.keys() == {a + "/" + b for a, b in ref},
        "cohort",
    )
    need(out["models"].keys() == {k for p in ref for k in p}, "models")
    for stamp in out["models"].values():
        need(
            len(stamp) == 6 and all(len(bytes.fromhex(v)) == 32 for v in stamp),
            "hashes",
        )
    answers = {k: expected(k) for k in out["models"]}
    need(out["mismatches"] == diff(pairs, ref), "reason")
    result = {
        "models": len(answers),
        "pairs": len(pairs),
        "mismatches": len(out["mismatches"]),
    }
    for key, row in pairs.items():
        a, b = key.split("/")
        need(
            len(row) == 6
            and all(
                len(c) == 3
                and all(type(t) is int and t >= 0 for t in c)
                and c[0] + c[1]
                and c[1] + c[2]
                for c in row[:4]
            ),
            "shape",
        )
        sa, sb = row[4:]
        for k, j in ((a, sa), (b, sb)):
            need(j == [int(answers[k][n]) for n in FIELDS], "matching answer")
        c = result.setdefault(a[-5:], Counter())
        c["pairs"] += 1
        for title, (u, v, w) in zip(
            ("initial", "all", "sender", "end"), row[:4], strict=True
        ):
            c[
                title
                + (
                    "_same"
                    if not u and not w
                    else "_proper_subset"
                    if not w
                    else "_proper_superset"
                    if not u
                    else "_incomparable"
                )
            ] += 1
        equal = row[3][0] == row[3][2] == 0
        lost = sa[0] and not sb[0]
        c["branch_lost"] += int(lost)
        c["branch_gained"] += int(sb[0] and not sa[0])
        c["branch_lost_equal_end"] += int(lost and equal)
        c["branch_lost_no_save"] += int(lost and not sb[1])
        c["both_receivers_retained_on_loss"] += int(
            lost and sa[2] and sa[3] and sb[2] and sb[3]
        )
        c["end_diff_identical48"] += int(not equal and answers[a] == answers[b])
        c["main_lost"] += int(sa[2] and not sb[2])
        c["main_gained"] += int(sb[2] and not sa[2])
    return result


def bundle(root, dest, subset):
    dest.mkdir()
    table = (root / ("pilot.json" if subset else "full.json")).read_bytes()
    ledger = read(table)
    totals = summarize(ledger, subset)
    (dest / "ledger.json.xz").write_bytes(lzma.compress(table, preset=4))
    path = dest / "graphs.jsonl.xz"
    with lzma.open(path, "xb", preset=4) as stream:
        for k, stamps in sorted(ledger["models"].items()):
            raw = (root / "models" / (k + ".graph.gz")).read_bytes()
            need(sha(raw) == stamps[1], k)
            # Keep exact input bytes of each measured diagram, not a regenerated gzip header.
            txt = gzip.decompress(raw)
            need(txt.endswith(b"\n") and txt.count(b"\n") == 1, "record")
            stream.write(txt)
    summary = {
        "files": {p.name: sha(p.read_bytes()) for p in dest.iterdir()},
        "counts": totals,
    }
    (dest / "summary.json").write_bytes(encode(summary))
    print(totals)


def review(dest, subset, extended):
    note = read((dest / "summary.json").read_bytes())
    need(
        note["files"]
        == {
            p: sha((dest / p).read_bytes())
            for p in ("graphs.jsonl.xz", "ledger.json.xz")
        },
        "archive",
    )
    out = read(lzma.decompress((dest / "ledger.json.xz").read_bytes()))
    need(summarize(out, subset) == note["counts"], "totals")
    if not subset and (D.parent / "v399/pilot.json").exists():
        extra = {}
        for n in ("pilot", "rest"):
            extra.update(read((D.parent / f"v399/{n}.json").read_bytes())["rows"])
        need(len(extra) == 142, "extra")
        for k, r in extra.items():
            need(out["models"][k][2:4] == [r["model"], r["before"]], "common probes")
    print(note["counts"])
    if not extended:
        return
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        with lzma.open(dest / "graphs.jsonl.xz", "rb") as stream:
            for k, txt in zip(sorted(out["models"]), stream, strict=True):
                row = read(txt)
                stamp = out["models"][k]
                need(
                    stamp[2:]
                    == [
                        row["model"],
                        row["probe"],
                        row["log"],
                        sha(encode(row["graph"])),
                    ],
                    "identity",
                )
                need(row["answers"] == expected(k) and len(row["schema"]) == 137, k)
                (root / (k + ".graph.gz")).write_bytes(
                    gzip.compress(txt, compresslevel=1, mtime=0)
                )
        items = list(out["pairs"])
        with ProcessPoolExecutor(4) as workers:
            for k, r in zip(
                items,
                workers.map(
                    evaluate,
                    repeat(root),
                    (key.split("/") for key in items),
                    chunksize=12,
                ),
                strict=True,
            ):
                need(out["pairs"][k] == r, k)
        print("All diagram intersections and differences matched.")


if __name__ == "__main__":
    if "--bundle" in sys.argv:
        bundle(Path(sys.argv[1]), Path(sys.argv[2]), "--pilot" in sys.argv)
    else:
        review(
            D
            if len(sys.argv) == 1 or sys.argv[1].startswith("--")
            else Path(sys.argv[1]),
            "--pilot" in sys.argv,
            "--extended" in sys.argv,
        )
