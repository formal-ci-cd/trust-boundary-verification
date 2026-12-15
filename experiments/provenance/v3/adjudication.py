"""Local independent review preparation. Do not infer or publish reference labels."""

import csv
import hashlib
import json
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path

FIELDS = "source save restore retained read write joint".split()
COLUMNS = (
    "input reviewer path_id policy assumptions " + " ".join(FIELDS) + " change evidence notes"
).split()
VALUES = {"yes", "no", "unknown", "na"}
HERE = Path(__file__).resolve().parents[2] / "public-cases/registry"


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def prepare(packet, out):
    index = json.loads((packet / "index.json").read_text())
    with (HERE / "annotation.csv").open() as f:
        keys = {(r["case"], r["version"]) for r in csv.DictReader(f)}
    check(len(keys) == 20 and len(index) == 71, "unexpected sample size")
    groups = defaultdict(list)
    for item in index:
        f = packet / item["path"]
        key = item["case"], item["version"]
        check(
            key in keys
            and f.resolve().is_relative_to(packet.resolve())
            and f.suffix == ".txt"
            and item["sha256"] == digest(f),
            "input mismatch",
        )
        groups[key].append(f)
    check(groups.keys() == keys, "missing input")
    out.mkdir()
    ids = {}
    for key, files in groups.items():
        ident = (
            "item-"
            + hashlib.sha256("\n".join(sorted(digest(f) for f in files)).encode()).hexdigest()[:16]
        )
        check(ident not in ids, "duplicate input")
        ids[ident] = dict(case=key[0], version=key[1], files={f.name: digest(f) for f in files})
    for reviewer in ["A", "B"]:
        root = out / reviewer
        root.mkdir()
        with (root / "review.csv").open("x", newline="") as f:
            writer = csv.DictWriter(f, COLUMNS, lineterminator="\n")
            writer.writeheader()
            for ident in sorted(ids):
                meta = ids[ident]
                dest = root / ident
                dest.mkdir()
                for source in groups[meta["case"], meta["version"]]:
                    shutil.copyfile(source, dest / source.name)
                writer.writerow(dict(input=ident, reviewer=reviewer))
        shutil.copyfile(HERE / "protocol.md", root / "protocol.md")
        (root / "README.txt").write_text(
            "各フォルダの資料を読み，review.csv に判定してください．資料の処理は実行しません．\n"
            "同じ入力に複数の経路があれば行を複製し，path_id を分けてください．\n"
            "policy と assumptions に対象と外部条件，evidence にファイル名と行番号を記載します．\n"
            "joint は全条件が同じ実行で成立する場合だけ yes とします．判定できなければ unknown とします．\n"
            "他の人の判定やツールの出力は参照せず，既知の事例や資料は notes に明記してください．\n"
        )
    (out / "private-index.json").write_text(json.dumps(ids, sort_keys=True, indent=2))
    print("input versions", len(ids), "files", len(index), "ungraded", len(ids) * 2)


def validate(rows, reviewer, keys):
    found = {}
    blanks = 0
    for r in rows:
        check(set(r) == set(COLUMNS) and all(isinstance(x, str) for x in r.values()), "columns")
        check(r["input"] in keys and r["reviewer"] == reviewer, "wrong input or reviewer")
        if not any(r[k].strip() for k in COLUMNS[2:]):
            blanks += 1
            continue
        check(
            all(r[k].strip() for k in ["path_id", "policy", "assumptions", "evidence"]),
            "missing evidence or assumptions",
        )
        check(all(r[k] in VALUES for k in FIELDS), "invalid label")
        check(r["joint"] != "yes" or all(r[k] == "yes" for k in FIELDS), "inconsistent joint")
        k = (r["input"], r["path_id"].strip())
        check(k not in found, "duplicate path")
        found[k] = r
    check(not blanks and {k[0] for k in found} == set(keys), "ungraded input")
    return found


def compare(root):
    keys = json.loads((root / "private-index.json").read_text())
    check(len(keys) == 20, "invalid index")
    tables = []
    for reviewer in ["A", "B"]:
        for ident, entry in keys.items():
            for name, h in entry["files"].items():
                check(digest(root / reviewer / ident / name) == h, "review material changed")
        with (root / reviewer / "review.csv").open(encoding="utf-8-sig", newline="") as f:
            tables.append(validate(list(csv.DictReader(f)), reviewer, keys))
    a, b = tables
    counts = Counter()
    for k in set(a) | set(b):
        if k not in a or k not in b or any(a[k][s] != b[k][s] for s in ("policy", "assumptions")):
            counts["unmatched"] += 1
        elif a[k]["joint"] not in ("yes", "no") or b[k]["joint"] not in ("yes", "no"):
            counts["undetermined"] += 1
        elif any(a[k][s] != b[k][s] for s in FIELDS):
            counts["disagree"] += 1
        else:
            counts["agree"] += 1
    return dict(counts)


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(Path(sys.argv[2]), Path(sys.argv[3]))
    elif sys.argv[1] == "compare":
        print(compare(Path(sys.argv[2])))
