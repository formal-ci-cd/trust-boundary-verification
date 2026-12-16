"""Explore alternative schedules. A negative search is never evidence of absence."""

import json
import re
import shutil
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v9"))
from replay import answer, prefix
from replay import commands as replay_commands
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
    pcs,
    read,
    reduce_model,
    sha,
    specialized,
)

# isort: split
from strengthen import blocked, probe

TARGET = [("dev", 231), ("dev", 294), ("confirm", 131), ("confirm", 173)]


def tasks(binary, root, baseline):
    for group, i in TARGET:
        p = root / "bench" / group
        pins = read(p / "inputs.json")
        check(
            pins["compiler"] == sha(binary) and pins["rows"] == sha(p / "reports.jsonl"), "version"
        )
        row = lines(p / "reports.jsonl")[i]
        w = baseline / "trial" / group / "object"
        selector = read(w / "records.json")[str(i)]
        src = p / "object" / f"{i}.smv"
        check(selector["base"] == sha(src) == row["solver"]["object"], "base")
        check(read(w / "answers.json")[str(i)]["status"] == "unconfirmed", "trial")
        more = read(baseline / "second" / group / "answers.json")
        check(
            [x["status"] for x in more if x["kind"] == "object" and x["id"] == str(i)]
            == ["unconfirmed"] * 3,
            "prior",
        )
        source = (Path(SETS[group][1]) if group == "dev" else root / SETS[group][1]) / (
            row["input"] + ".yml"
        )
        check(sha(source) == row["input"], "yaml")
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            shutil.copyfile(source, d / "input.yml")
            build, m = convert(binary, d, ["./input.yml"], True)
            check(build["sha"] == row["observed"]["sha"], "same graph")
        base = src.read_text()
        common = {"group": group, "id": i, "original": sha(src)}
        yield base, dict(**common, rank=0, k=sum(len(v) for v in pcs(base).values()), mode="direct")
        for r in range(selector["schedules"]):
            opt = choose(m, base, "object", r)
            result, _, metrics = reduce_model(base, opt["order"])
            check(audit(specialized(base, opt["order"]), result) == metrics, "delta")
            cond = "\nTRANS operation_success\n"
            check(result.count(cond) == 1, "switch")
            trial = dict(**common, rank=r + 1, k=opt["cost"], order=list(opt["order"]))
            if r >= 4:
                yield result, dict(**trial, mode="success")
            yield result.replace(cond, "\n"), dict(**trial, mode="free")


def inventory(d, files, ids, write):
    sequence = "".join(f"{i}\n" for i in ids)
    if write:
        (d / "order").write_text(sequence)
    check((d / "order").read_text() == sequence, "order")
    files = [d / "order", *files]
    if write:
        pack(d, files)
    else:
        check(
            (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
            "manifest",
        )


def stage(binary, root, baseline, out, mode):
    d = out / "search"
    w = out / "replay"
    check(mode in ("prepare", "replay", "finish"), "mode")
    if mode == "prepare":
        d.mkdir()
    if mode == "replay":
        w.mkdir()
    specs = []
    files = []
    for n, (text, spec) in enumerate(tasks(binary, root, baseline)):
        specs.append(spec)
        for ext, b in (("smv", text.encode()), ("in", commands("object", spec["k"]))):
            f = d / f"{n}.{ext}"
            if mode == "prepare":
                f.write_bytes(b)
            check(f.read_bytes() == b, "transformed")
            files.append(f)
    ids = sorted(
        range(len(specs)), key=lambda n: -((d / f"{n}.smv").stat().st_size * specs[n]["k"])
    )
    inventory(d, files, ids, mode == "prepare")
    if mode == "prepare":
        (d / "index.json").write_text(json.dumps(specs, indent=2))
        print(Counter((r["mode"], r["k"]) for r in specs))
        return
    check(read(d / "index.json") == specs, "same query")
    candidates = []
    files = []
    for n, log, meta in data(d, ids):
        spec = specs[n]
        k = spec["k"]
        spec.update(meta, status="unknown")
        body = log.decode(errors="replace").replace("NuSMV > ", "")
        if meta["exit"] or re.search(
            r"error|undefined|aborting|not well typed|unknown command", body, re.IGNORECASE
        ):
            continue
        if re.findall(r"^(LIVE|COMPLETE) *$", body, re.MULTILINE) != ["LIVE", "COMPLETE"]:
            continue
        if (
            "-- specification" not in body
            and f"-- no counterexample found with bound {k} and no loop" in body
        ):
            spec["status"] = "unconfirmed"
            continue
        p = root / "bench" / spec["group"]
        i = spec["id"]
        original = p / "object" / f"{i}.smv"
        rec = first_receipt(
            (d / f"{n}.smv").read_text(), log, lines(p / "reports.jsonl")[i]["graph"]["entries"], k
        )
        xml, _ = prefix(original.read_text(), log, rec["depth"], "object")
        spec.update(**rec, status="candidate")
        candidates.append(n)
        for ext, b in (
            ("smv", original.read_bytes()),
            ("in", replay_commands(f"/input/{n}.xml")),
            ("xml", xml),
        ):
            f = w / f"{n}.{ext}"
            if mode == "replay":
                f.write_bytes(b)
            check(f.read_bytes() == b, "trace")
            files.append(f)
    if candidates:
        inventory(w, files, candidates, mode == "replay")
    print(Counter((r["id"], r["status"]) for r in specs))
    if mode == "replay":
        return
    if candidates:
        for n, raw, meta in data(w, candidates):
            x = specs[n]
            x.update(status=answer(raw, meta["exit"], x["depth"]), verification=meta["raw"])
    (out / "answers.json").write_text(json.dumps(specs, indent=2))
    for g, i in TARGET:
        print(
            g,
            i,
            Counter((r["mode"], r["status"]) for r in specs if r["id"] == i and r["group"] == g),
        )


def reuse(root, out):
    d = out / "stable"
    d.mkdir()
    f = root / "bench/dev/object/294.smv"
    prev = read(Path(__file__).resolve().parents[1] / "v5/strength.json")["claims"]["object"]
    check(sha(f) == prev["base"], "eligibility")
    observed = probe(f.read_text(), blocked([0, 2, 4]), d, "true")
    check(observed == prev, "exact result")
    print(observed)


if __name__ == "__main__":
    if sys.argv[1] == "reuse":
        reuse(*map(Path, sys.argv[2:]))
    else:
        stage(Path(sys.argv[2]).resolve(), *map(Path, sys.argv[3:]), sys.argv[1])
