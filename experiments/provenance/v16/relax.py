"""Leave all other constraints intact. Replay a full-order witness after releasing .bin only."""

import sys
from pathlib import Path

from paired import get
from recheck import replay, run, witnesses
from scan import digest, require, write


def main(root, dest):
    key = "dev-352"
    src = root / "strict" / key
    m = get(src / "model.smv.map.json")
    original = (src / "model.smv").read_text()
    guards = {
        f"TRANS actor = {o['job'] + 1} -> !upload_j{o['job']}_s{o['step']}_empty"
        for o in m["objects"]
        if not o["cache"]
        and not o["include_hidden_files"]
        and all("/.bin/" in pat for pat in o["patterns"])
    }
    require(
        len(guards) == 8 and all(original.splitlines().count(g) == 1 for g in guards),
        key,
    )
    raw = "".join(
        s for s in original.splitlines(keepends=True) if s.strip() not in guards
    )
    terms = " | ".join(sorted(t["received"] for t in m["object_receipts"]))
    augmented = raw.split("\nCTLSPEC ")[0] + f"\nDEFINE\n  v3_received := ({terms});\n"
    schedule = witnesses.choose(m, raw, "object")
    k = schedule["cost"]
    dest.mkdir()
    (dest / "model.smv").write_text(witnesses.specialized(augmented, schedule["order"]))
    rc, trace = run(dest, witnesses.commands("object", k), 160)
    require(rc == 0 and b"COMPLETE" in trace and b" is false" in trace, "no witness")
    import re

    states = re.split(rb"-> State: 1\.\d+ <-", trace)[1:]
    require(len(states) == k + 1, "frame count")
    depth = next(
        i
        for i, s in enumerate(states)
        if re.search(rb"(?m)^ +object_receipt_\d+ = TRUE *$", s)
    )
    xml, _ = replay.prefix(raw, trace, depth, "object")
    report = {
        "excluded": len(guards),
        "steps": depth,
        "model": digest(src / "model.smv"),
    }
    for tag, code in [("released", raw), ("restricted", original)]:
        d = dest / tag
        d.mkdir()
        (d / "model.smv").write_text(code)
        (d / "proof.xml").write_bytes(xml)
        rc, log = run(d, replay.commands("proof.xml"), 180)
        require(rc == 0, tag)
        report[tag] = replay.answer(log, rc, depth)
    print(report)
    write(dest / "result.json", report)
    require(
        report["released"] == "replayed" and report["restricted"] == "invalid",
        "contrast",
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
