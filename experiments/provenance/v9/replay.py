"""Re-execute *complete* witness prefixes on the original instrumented models."""

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from witnesses import check, data, pack, read, sha


def commands(name):
    return f"""read_model -i model.smv
go_bmc
echo BEGIN
read_trace {name}
execute_traces -v -e sat
echo COMPLETE
quit
""".encode()


def prefix(model, log, depth, kind, mutate=""):
    text = log.decode().replace("NuSMV > ", "").split("LIVE")[-1].split("COMPLETE")[0]
    pieces = re.split(r"^ *-> (State|Input): 1\.(\d+) <- *$", text, flags=re.MULTILINE)
    check(len(pieces) >= 1 + 3 * (2 * depth + 1) and depth > 0, "incomplete frames")
    names = {"state": set(), "input": set()}
    constant = set()
    group = None
    for line in model.splitlines():
        if line and line[0] != " ":
            group = {"FROZENVAR": "state", "VAR": "state", "IVAR": "input"}.get(line)
        elif group and line.strip():
            m = re.fullmatch(r"  (\w+) : (.+);", line)
            check(m, "unexpected declaration " + line[:128])
            if re.fullmatch(r"\{\w+\}", m[2]) or (re.fullmatch(r"(\d+)\.\.\1", m[2])):
                constant.add(m[1])
            else:
                names[group].add(m[1])
    check(names["state"] and "actor" in names["input"], "shape")
    flags = {
        v
        for v in names["state"]
        if re.fullmatch(
            r"object_\d+"
            if kind == "save"
            else {"object": r"object_receipt_\d+", "member": r"member_receipt_\d+"}[kind],
            v,
        )
    }
    check(flags, "observer")
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<counter-example type="0" id="1" desc="prefix">',
    ]
    frame = {"state": {}, "input": {}}
    for i in range(2 * depth + 1):
        section, n, part = pieces[3 * i + 1 : 3 * i + 4]
        t = section.lower()
        check((t, int(n)) == (("state", "input")[i % 2], (i + 1) // 2 + 1), "alignment")
        values = re.findall(r"^ +(\w+) = ([\w-]+) *$", part, re.MULTILINE)
        check(len(dict(values)) == len(values), "duplicate")
        f = frame[t]
        f.update((key, val) for key, val in values if key in names[t])
        check(
            set(f) == names[t],
            f"missing {t} {len(names[t] - set(f))} {sorted(names[t] - set(f))[:3]}",
        )
        if t == "state":
            check(any(f[v] == "TRUE" for v in flags) == (i == 2 * depth), "first observation")
            out.append("<node>")
        fake = f.copy()
        if i == 0 and mutate == "initial":
            fake["object_0"] = "TRUE"
        if i == 1 and mutate == "input":
            fake["actor"] = "0"
        if i == 2 * depth and mutate == "last":
            fake[next(v for v in sorted(flags) if f[v] == "TRUE")] = "FALSE"
        out.append(f'<{t} id="{n}">')
        out.extend(f'<value variable="{v}">{x}</value>' for v, x in fake.items())
        out.append(f"</{t}>")
        if t == "input" or i == 2 * depth:
            out.append("</node>")
    out.append("<loops></loops></counter-example>")
    return ("\n".join(out) + "\n").encode(), {g: len(z) for g, z in names.items()}


def answer(log, rc, k):
    body = log.decode(errors="replace").replace("NuSMV > ", "")
    if (
        not rc
        and "Trace execution failed!" in body
        and "Trace is stored at 1 index" in body
        and "COMPLETE" in body
        and "completed successfully" not in body
    ):
        return "invalid"
    if rc or re.search(
        r"error|undefined|incomplete|not well typed|aborting|unknown command|missing value",
        body,
        re.IGNORECASE,
    ):
        return "unknown"
    if re.findall(r"^(BEGIN|COMPLETE) *$", body, re.MULTILINE) != ["BEGIN", "COMPLETE"]:
        return "unknown"
    body = body.split("BEGIN")[-1].split("COMPLETE")[0]
    if body.count("Trace is stored at 1 index") != 1:
        return "unknown"
    if "Trace 1 execution failed" in body:
        return "invalid"
    if body.count("Trace 1 execution completed successfully.") != 1:
        return "unknown"
    check(re.findall(r"^(\d+) steps? performed\.", body, re.MULTILINE) == [str(k)], "steps count")
    check(
        re.findall(r"^-- executing step (\d+) \.\.\. ok *$", body, re.MULTILINE)
        == list(map(str, range(1, k + 1))),
        "gap",
    )
    return "replayed"


def controls(d, base):
    d.mkdir()
    for kind in ("save", "object"):
        src = (
            Path("outputs/provenance-v5/clean-v4/controls")
            / ("save" if kind == "save" else "")
            / "normal"
            / (kind + ".smv")
        )
        log = (base / (kind + "normal") / "solver.log").read_bytes()
        depth = (
            log.decode()
            .split("v3_" + ("created" if kind == "save" else "received") + " = TRUE")[0]
            .count("-> State:")
            - 1
        )
        for mutation in ("", "initial", "input", "last"):
            folder = d / (kind + "-" + (mutation or "ok"))
            folder.mkdir()
            (folder / "model.smv").write_bytes(src.read_bytes())
            xml, _ = prefix(src.read_text(), log, depth, kind, mutation)
            (folder / "proof.xml").write_bytes(xml)
            p = subprocess.run(
                ["NuSMV", "-int"],
                cwd=folder,
                input=commands("proof.xml"),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=60,
                check=False,
            )
            (folder / "log").write_bytes(p.stdout)
            status = answer(p.stdout, p.returncode, depth)
            print(kind, depth, mutation, status)
            check(status == ("invalid" if mutation else "replayed"), p.stdout[-500:])


if __name__ == "__main__" and sys.argv[1] == "controls":
    controls(*map(Path, sys.argv[2:]))


def candidates(root, group, stage):
    for job in ["save", "object"] if stage == "trial" else ["extra"]:
        source = root / stage / group
        if job != "extra":
            source /= job
        results = read(source / "answers.json")
        ids = (source / "order").read_text().split()
        for pos, (idx, log, meta) in enumerate(data(source, ids)):
            res = results[pos] if job == "extra" else results[idx]
            if res["status"] != "present":
                continue
            check(res["raw"] == meta["raw"] and res["exit"] == meta["exit"] == 0, "log")
            yield (
                res.get("kind", job),
                res.get("id", idx),
                res.get("rank", 1),
                log,
                res["depth"],
                res["raw"],
            )


def prepare(base, root, group, out, write):
    d = root / out / group
    if write:
        d.mkdir(parents=True)
    items = []
    files = []
    for stage in ("trial", "second"):
        for kind, i, rank, log, k, digest in candidates(root, group, stage):
            plain = base / "bench" / group / kind / (i + ".smv")
            rec = read(root / "trial" / group / kind / "records.json")[i]
            check(sha(plain) == rec["base"], "model")
            xml, counts = prefix(plain.read_text(), log, k, kind)
            n = len(items)
            for ext, content in [
                ("smv", plain.read_bytes()),
                ("xml", xml),
                ("in", commands(f"/input/{n}.xml")),
            ]:
                f = d / f"{n}.{ext}"
                if write:
                    f.write_bytes(content)
                check(f.read_bytes() == content, "prefix or source drift")
                files.append(f)
            items.append(
                dict(id=i, kind=kind, rank=rank, depth=k, model=sha(plain), log=digest, **counts)
            )
    ids = sorted(
        range(len(items)), key=lambda j: -((d / f"{j}.smv").stat().st_size * items[j]["depth"])
    )
    seq = "".join(str(v) + "\n" for v in ids)
    members = [d / "order", *files]
    if write:
        (d / "index.json").write_text(json.dumps(items, indent=2))
        (d / "order").write_text(seq)
        pack(d, members)
        print(len(items), sum(z["depth"] for z in items))
        return
    check((d / "order").read_text() == seq and items == read(d / "index.json"), "rebuild")
    check(
        (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in members),
        "manifest",
    )
    for n, log, meta in data(d, ids):
        item = items[n]
        item.update(meta, status=answer(log, meta["exit"], item["depth"]))
    (d / "verified.json").write_text(json.dumps(items, indent=2))
    print(group, Counter(v["status"] for v in items))


if __name__ == "__main__" and sys.argv[1] != "controls":
    check(sys.argv[1] in {"prepare", "finish"}, "operation")
    prepare(
        Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5], sys.argv[1] == "prepare"
    )
