"""Acceptance of archived answers, separate from exploratory reporting on new runs."""

import re
import sys
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v313"), str(V / "v315")]
from compare315 import MODES
from test313 import LOCK, check, need, read, score

SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"
TOOL313 = "e955fce257f15bf243b846d53fe7bd1d943ed325c4736a7cf79bb8c2f35a8779"
TOOL315 = "2835fe0fde99ebcdc5dc2914b5829164c12be2fed383c47a1534a2490f8c8279"


def require_rows(rows, split, successful):
    for row in rows:
        need(
            len(row) == 4
            and isinstance(row[1], str)
            and all(
                isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) and v != "0" * 64
                for v in row[2:]
            ),
            "incomplete row",
        )
    calculated = score(split, rows)
    need(
        not calculated["unknown"]
        and calculated["count"]["evaluated"] == LOCK[split][1],
        "unanswered",
    )
    target = "main" if successful or split != "sensitivity" else "preserve"
    need(
        not any(label == target for _, label in calculated["cases"]),
        "reference mismatch",
    )
    return calculated


def validate313(obj, split):
    need(
        obj["tools"] == [TOOL313, SOLVER]
        and obj["pin"] == LOCK[split][0]
        and obj["split"] == split,
        "version",
    )
    need(require_rows(obj["rows"], split, False) == obj["score"], "counts")


def validate315(obj):
    need(
        obj["tools"] == [TOOL315, SOLVER] and obj["pin"] == LOCK["sensitivity"][0],
        "version",
    )
    need(set(obj["rows"]) == {f"{mode}-{i}" for mode in MODES for i in (0, 1)}, "modes")
    for k, rows in obj["rows"].items():
        require_rows(rows, "sensitivity", k.endswith("-1"))


def challenge(obj, fn):
    try:
        fn(obj)
    except (ValueError, KeyError, TypeError):
        return
    raise ValueError("corruption went undetected")


def main():
    check()
    pins = read((V / "v319/frozen.json").read_bytes())
    for name, digest in pins.items():
        need(
            sha256((V / name).read_bytes()).hexdigest() == digest, "archive fingerprint"
        )
    total = 0
    for split in LOCK:
        record = read((V / f"v313/{split}.json").read_bytes())
        validate313(record, split)
        for flag in ("executable", "strip", "missing", "flipped"):
            alt = deepcopy(record)
            match flag:
                case "executable":
                    alt["tools"][0] = "0" * 64
                case "strip":
                    alt["rows"] = [r[:2] for r in alt["rows"]]
                case "missing":
                    alt["rows"].pop()
                case "flipped":
                    r = alt["rows"][0]
                    r[1] = str(1 - int(r[1][0])) + r[1][1:]
            challenge(alt, lambda rec, group=split: validate313(rec, group))
            total += 1
    record = read((V / "v315/results.json").read_bytes())
    validate315(record)
    for key in record["rows"]:
        for x in (None, "0000000"):
            alt = deepcopy(record)
            alt["rows"][key][0][1] = x
            challenge(alt, validate315)
            total += 1
    print("frozen answers passed; corrupted records rejected", total)


if __name__ == "__main__":
    main()
