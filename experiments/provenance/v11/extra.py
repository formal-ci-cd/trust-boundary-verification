"""Search for a named receipt under a fixed schedule. Re-execute on the original model."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v9"))
from replay import answer, prefix
from replay import commands as xml_commands
from witnesses import (
    audit,
    check,
    commands,
    data,
    pack,
    read,
    reduce_model,
    sha,
    specialized,
    verify,
)

# isort: split
from members import examine


def run(v9, root, mode):
    src = root / "main"
    d = root / "alternate"
    original = root / "original"
    if mode == "prepare":
        d.mkdir()
    meta = read(src / "index.json")
    ids = (src / "order").read_text().split()
    check(len(ids) == len(set(ids)) == 6, "subset")
    files = [d / "order"]
    info = {}
    for i in ids:
        item = meta[int(i)]
        k = str(item["id"])
        same = read(v9 / "trial" / item["group"] / "object" / "records.json")[k]
        f = src / (i + ".smv")
        check(sha(f) == item["model"], "sha")
        raw = f.read_text()
        model, excluded, flags = reduce_model(raw, same["order"])
        check(audit(specialized(raw, same["order"]), model) == flags, "audit")
        info[i] = (same["k"], same["order"], excluded)
        for ext, b in [("smv", model.encode()), ("in", commands("object", same["k"]))]:
            file = d / (i + "." + ext)
            if mode == "prepare":
                file.write_bytes(b)
            check(file.read_bytes() == b, "model")
            files.append(file)
    if mode == "prepare":
        (d / "order").write_bytes((src / "order").read_bytes())
        pack(d, files)
        return
    check(
        (d / "order").read_bytes() == (src / "order").read_bytes()
        and (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "tasks",
    )
    if mode == "replay":
        original.mkdir()
    files = [original / "order"]
    report = {}
    for i, log, rec in data(d, ids):
        item = meta[int(i)]
        k, order, excluded = info[i]
        result = report[i] = {
            "group": item["group"],
            "status": "unknown",
            "k": k,
            "log": rec["raw"],
        }
        body = log.decode(errors="replace").replace("NuSMV > ", "")
        if rec["exit"] or re.search(
            r"error|aborting|not well typed|unknown command|undefined", body, re.IGNORECASE
        ):
            continue
        if re.findall(r"^(LIVE|COMPLETE) *$", body, re.MULTILINE) != ["LIVE", "COMPLETE"]:
            continue
        if (
            "-- specification" not in body
            and f"-- no counterexample found with bound {k} and no loop" in body
        ):
            result["status"] = "unconfirmed"
            continue
        verify(log, k, "object", order, excluded)
        depth, labels = examine(log, item["entries"], k)
        base = src / (i + ".smv")
        xml, _ = prefix(base.read_text(), log, depth, "member")
        for ext, b in [
            ("smv", base.read_bytes()),
            ("xml", xml),
            ("in", xml_commands(f"/input/{i}.xml")),
        ]:
            f = original / (i + "." + ext)
            if mode == "replay":
                f.write_bytes(b)
            check(f.read_bytes() == b, "changed")
            files.append(f)
        result.update(status="candidate", depth=depth, labels=sorted(set(labels)))
    passing = [n for n, v in report.items() if v["status"] == "candidate"]
    req = "".join(n + "\n" for n in passing)
    if mode == "replay":
        (original / "order").write_text(req)
        print({n: v["status"] for n, v in report.items()})
        pack(original, files)
        return
    check(
        mode == "finish"
        and (original / "order").read_text() == req
        and (original / "SHA256SUMS").read_text()
        == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "replay identity",
    )
    for i, log, rec in data(original, passing):
        row = report[i]
        row.update(status=answer(log, rec["exit"], row["depth"]), verification=rec["raw"])
    (root / "extra.json").write_text(json.dumps(report, indent=2))
    print([(x["group"], x["status"], x.get("depth")) for x in report.values()])


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
