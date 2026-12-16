"""Try alternative schedules without asserting absence from a restricted model."""

import json
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

from witnesses import (
    SETS,
    audit,
    check,
    choose,
    commands,
    convert,
    data,
    first_receipt,
    lines,
    pack,
    read,
    reduce_model,
    sha,
    specialized,
    validate,
    verify,
)


def main(binary, root, d, group, mode):
    base = root / "bench" / group
    rows = lines(base / "reports.jsonl")
    check(sha(binary) == read(base / "inputs.json")["compiler"], "binary")
    primary = d / "trial" / group
    out = d / "second" / group
    if mode == "prepare":
        out.mkdir(parents=True)
    source = Path(SETS[group][1]) if group == "dev" else root / SETS[group][1]
    items = []
    for kind in ["save", "object"]:
        r = primary / kind
        records = read(r / "records.json")
        for i, v in read(r / "answers.json").items():
            if v["status"] != "unconfirmed":
                continue
            sel = records[i]
            ranks = ([0] if sel["cost"] > sel["k"] else []) + list(
                range(1, min(4, sel["schedules"]))
            )
            if not ranks:
                continue
            with tempfile.TemporaryDirectory() as td:
                wd = Path(td)
                f = source / (rows[int(i)]["input"] + ".yml")
                check(sha(f) == f.stem, "source")
                shutil.copyfile(f, wd / "input.yml")
                obs = "object" in rows[int(i)]["solver"]
                run, m = convert(binary, wd, ["./input.yml"], obs)
                check(
                    run["sha"] == rows[int(i)]["observed" if obs else "scan"]["sha"], "same table"
                )
            plain = base / kind / (i + ".smv")
            check(sha(plain) == sel["base"], "model")
            text = plain.read_text()
            check(list(choose(m, text, kind)["order"]) == sel["order"], "ranking")
            for rank in ranks:
                pick = choose(m, text, kind, rank)
                pick["k"] = min(pick["cost"], 256)
                name = str(len(items))
                model, excluded, stats = reduce_model(text, pick["order"])
                check(audit(specialized(text, pick["order"]), model) == stats, "simplification")
                f = out / (name + ".smv")
                inp = out / (name + ".in")
                if mode == "prepare":
                    f.write_text(model)
                    inp.write_bytes(commands(kind, pick["k"]))
                check(
                    f.read_text() == model and inp.read_bytes() == commands(kind, pick["k"]),
                    "tasks",
                )
                items.append(
                    dict(
                        kind=kind,
                        id=i,
                        rank=rank + 1,
                        **pick,
                        model=sha(f),
                        excluded=sorted(excluded),
                    )
                )
    ids = sorted(range(len(items)), key=lambda j: -(out / f"{j}.smv").stat().st_size)
    order = "".join(str(n) + "\n" for n in ids)
    files = [out / "order", *[out / (str(n) + ext) for n in ids for ext in (".in", ".smv")]]
    if mode == "prepare":
        (out / "order").write_text(order)
        (out / "cases.json").write_text(json.dumps(items, indent=2))
        pack(out, files)
        print(group, len(items), Counter(v["rank"] for v in items))
        return
    check(
        (out / "order").read_text() == order
        and read(out / "cases.json") == json.loads(json.dumps(items)),
        "same tasks",
    )
    check(
        (out / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "pin",
    )
    result = []
    for n, log, meta in data(out, ids):
        x = items[n]
        f = out / f"{n}.smv"
        kind = x["kind"]
        k = x["k"]
        status, cut = validate(log, meta["exit"], k, kind, f)
        if status == "present":
            start = verify(log, k, kind, x["order"], set(x["excluded"]))
            if kind == "object":
                witness = first_receipt(
                    f.read_text(), log, rows[int(x["id"])]["graph"]["entries"], k
                )
                check(witness["depth"] == cut, "trace")
                meta.update(witness)
            else:
                meta["depth"] = start
        result.append(dict(**meta, status=status, rank=x["rank"], kind=kind, id=x["id"]))
    print(group, Counter((r["kind"], r["status"]) for r in result))
    (out / "answers.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), *map(Path, sys.argv[2:4]), *sys.argv[4:])
