"""Inspect where a relay stops, distinct from the final pair comparison."""

import json
import re
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from long_order import pack
from records import data
from study import build, check, decode, read, request, sha, solve, together

PINS = {
    "grid": "88ecfebd4e14e67842dae43bf24d4c06d2b43321c1a144de7f224c44d8487682",
    "pairs": "c6f9bd63d64c0d9c9ab45ac9d8d075f52dd76bdd5c4ce004700ed01970aa35c1",
}


def single(f, row):
    m = read(f / "model.smv.map.json")
    j = {x["id"]: k for k, x in enumerate(m["ir"]["jobs"])}
    a, b, c = [j[f"task{i}"] for i in range(3)]
    obj = sorted(m["objects"], key=lambda x: x["name"])
    rec = []
    for i, (owner, reader) in enumerate([(a, b), (b, c)]):
        x = obj[i]
        check(
            x["job"] == owner and x["step"] == 1 and x["cache"] and x["name"] == f"piece-{i}",
            "source",
        )
        [flag] = [
            r["received"]
            for r in m["member_receipts"]
            if r["object"] == x["id"]
            and r["job"] == reader
            and r["step"] == 0
            and r["destination"] == "/workspace/store/item.txt"
        ]
        rec.extend([x["id"], flag])
    [read_flag] = list(m["lineage"]["reads"].values())
    terms = {}
    for i, (job, step) in enumerate([(a, 1), (b, 0), (b, 1), (c, 0)]):
        terms[f"step{i}"] = " & ".join([*rec[:i], f"pc_j{job} = s{step}", f"!cancelled_j{job}"])
        terms[f"prefix{i + 1}"] = " & ".join(rec[: i + 1])
    terms["read"] = f"test_prefix4 & {read_flag} & pc_j{c} = done"
    return (
        (f / "model.smv").read_text()
        + "\nDEFINE\n"
        + "".join(f"  test_{key} := {val};\n" for key, val in terms.items())
    )


def generate(binary, root, row):
    root.mkdir()
    if "files" in row:
        build(binary, root / "a", row["files"], "CC", row["cut"], "left")
        text = single(root / "a", row)
    else:
        w, s, _, _ = row["key"].split("-")
        item = row["row"]
        left, _ = build(binary, root / "a", item["a"], w, int(s), "left")
        right, _ = build(binary, root / "b", item["b"], w, int(s), "right")
        text, _ = together(left, right, item["output"])
    f = root / "test.smv"
    f.write_text(text)
    return sha(f)


def expected(row):
    if "files" not in row:
        return row["row"]["expect"]
    n = row["length"]
    ans = {}
    for i in range(4):
        ans[f"step{i}"] = i <= n
        ans[f"prefix{i + 1}"] = i < n
    ans["read"] = n == 4
    return ans


def keys(f, row):
    names = re.findall(r"^  test_(\w+) := ", f.read_text(), re.MULTILINE)
    check(len(names) == len(set(names)) == 9 and set(names) == set(expected(row)), "properties")
    return names


def main(binary, source, d, mode):
    rows = []
    for kind, h in PINS.items():
        f = source / (kind + ".json")
        check(sha(f) == h, "design")
        rows.extend(read(f))
    if mode == "control":
        d.mkdir()
        chosen = {}
        for v in rows:
            k = (v["cut"], v["length"]) if "files" in v else (v["case"], v["key"].split("-")[2])
            chosen.setdefault(k, v)
        for i, row in enumerate(chosen.values()):
            folder = d / str(i)
            generate(binary, folder, row)
            for method in ("bdd", "sat"):
                answer = solve(folder, method, keys(folder / "test.smv", row))
                if answer.get("answers") != expected(row):
                    raise ValueError((i, method, expected(row), answer))
        print("pilot", len(chosen))
        return
    if mode == "prepare":
        d.mkdir()
        (d / "models").mkdir()
        with ThreadPoolExecutor(4) as pool:
            pins = list(
                pool.map(
                    lambda i: generate(binary, d / "models" / str(i), rows[i]), range(len(rows))
                )
            )
        (d / "pins.json").write_text(json.dumps({"models": pins, "binary": sha(binary)}))
    else:
        check(mode == "finish", "mode")
        meta = read(d / "pins.json")
        check(meta["binary"] == sha(binary), "binary")
        pins = meta["models"]
    ids = sorted(
        range(len(rows)), key=lambda i: -(d / "models" / str(i) / "test.smv").stat().st_size
    )
    details = [{} for row in rows]
    for method in ("sat", "bdd"):
        dest = d / method
        order = dest / "order"
        if mode == "prepare":
            dest.mkdir()
            order.write_text("".join(str(i) + "\n" for i in ids))
        check(order.read_text().splitlines() == list(map(str, ids)), "order")
        files = [order]
        props = {}
        for i, row in enumerate(rows):
            folder = d / "models" / str(i)
            for side in ["a"] if "files" in row else ["a", "b"]:
                originals = row.get("files") or row["row"][side]
                check(
                    all((folder / side / key).read_text() == src for key, src in originals.items()),
                    "source",
                )
            f = folder / "test.smv"
            props[i] = keys(f, row)
            cmd = request(method, props[i]).replace(b"test.smv", b"model.smv")
            model = dest / f"{i}.smv"
            req = dest / f"{i}.in"
            if mode == "prepare":
                shutil.copyfile(f, model)
                req.write_bytes(cmd)
            check(pins[i] == sha(f) == sha(model) and req.read_bytes() == cmd, "same input")
            files.extend([model, req])
        if mode == "prepare":
            pack(dest, files)
            continue
        check(
            (dest / "SHA256SUMS").read_text()
            == "".join(sha(f) + "  " + f.name + "\n" for f in files),
            "manifest",
        )
        for i, raw, rec in data(dest, ids):
            v = details[i][method] = rec
            if not rec["exit"]:
                try:
                    v["answers"] = decode(raw, props[i])
                except ValueError as e:
                    v["problem"] = str(e)
    if mode == "prepare":
        return
    report = {"grid": {}, "pairs": {}, "pins": PINS}
    for row, obs in zip(rows, details, strict=True):
        a, b = (obs[t].get("answers") for t in ("sat", "bdd"))
        tag = (
            "unknown"
            if not a or not b
            else "different"
            if a != b
            else "match"
            if a == expected(row)
            else "mismatch"
        )
        obs["status"] = tag
        if "files" in row:
            report["grid"].setdefault(f"{row['cut']}-{row['length']}", Counter())[tag] += 1
        else:
            g = report["pairs"].setdefault(row["case"], Counter())
            g[tag] += 1
            if tag == "match":
                g.update({k: int(v) for k, v in a.items()})
    (d / "answers.json").write_text(json.dumps(details))
    (d / "results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(report)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), *map(Path, sys.argv[2:4]), sys.argv[4])
