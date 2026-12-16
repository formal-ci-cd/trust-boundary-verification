"""Track the exact predecessor of each first receipt, not a union of past saves."""

import json
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from cohorts import FLAGS, SETS, check, consistency, induction, read, receipt, sha
from long_order import pack
from records import data, distribution, lines, steps

# isort: split
from cohort import bound_file, levels

CMD = receipt.COMMAND


def instrument(m, src, mutation=""):
    objs = {o["id"]: o for o in m["objects"]}
    fields = {(v["object"], v["relative_path"]): v for v in m["members"]}
    check(len(objs) == len(m["objects"]) and len(fields) == len(m["members"]), "ambiguous source")
    model = induction.augment(consistency.probes(m, src)[0])
    monitors = {}
    terms = ["v3_not_inductive"]
    decl = []
    updates = []
    for i, r in enumerate(m["member_receipts"]):
        name = r["received"]
        origin = r["untrusted"]
        obj = objs[r["object"]]
        member = fields[r["object"], r["relative_path"]]
        typ = "cache" if obj["cache"] else "artifact"
        if not r["relative_path"]:
            check(
                obj["cache"]
                and member.get("source_file")
                and len(obj["patterns"]) == 1
                and r.get("root_file"),
                "empty relative name",
            )
            typ = "root"
        check(name not in monitors and not obj.get("initial"), "receipt")
        j = r["job"]
        s = r["step"]
        outcome = f"outcome_j{obj['job']}_s{obj['step']}"
        source = obj["id"]
        memberflag = member["presence"]
        ok = f"v11_ok_{i}"
        copied = f"v11_copy_{i}"
        expected = f"({source} & {memberflag} & {outcome} = v73756363657373 & actor = {j + 1} & pc_j{j} = s{s})"
        tag = member["origin"]
        if mutation == "actor":
            expected = expected.replace(f"actor = {j + 1}", "actor = 0")
        if mutation == "origin":
            tag = f"!{tag}"
        if mutation == "initial":
            eq = f"init({name}) := FALSE;"
            check(model.count(eq) == 1, "init")
            model = model.replace(eq, f"init({name}) := TRUE;")
        # Frozen after the first receipt, even if later changes affect the source.
        for flag, v in [(ok, expected), (copied, tag)]:
            decl.append(f"  {flag} : boolean;")
            updates.append(
                f"  init({flag}) := FALSE;\n  next({flag}) := case {name} : {flag}; TRUE : {v}; esac;"
            )
        terms.append(f"(({name} & (!{ok} | ({copied} xor {origin}))) | ({origin} & !{name}))")
        earlier = " | ".join([f"pc_j{j} = waiting", *[f"pc_j{j} = s{n}" for n in range(s + 1)]])
        terms.append(f"({name} & ({earlier}))")
        monitors[name] = {
            "source": source,
            "presence": memberflag,
            "tag": member["origin"],
            "received_origin": origin,
            "job": j,
            "step": s,
            "outcome": outcome,
            "category": typ,
        }
    check(monitors, "empty")
    text = (
        model
        + "\nVAR\n"
        + "\n".join(decl)
        + "\nASSIGN\n"
        + "\n".join(updates)
        + "\nDEFINE\n  v3_wrong_order := ("
        + " | ".join(terms)
        + ");\n  v3_received := ("
        + " | ".join(sorted(monitors))
        + ");\n"
    )
    return text, monitors


def observe(binary, d):
    p = subprocess.run(
        [
            binary,
            "compile",
            "./input.yml",
            *FLAGS,
            "--trace-member-receipts",
            "--output",
            "obs.smv",
        ],
        cwd=d,
        preexec_fn=bound_file,
        capture_output=True,
        check=False,
    )
    check(not p.returncode, p.stderr[:150])
    return read(d / "obs.smv.map.json"), (d / "obs.smv").read_text()


def controls(binary, root):
    root.mkdir()
    for kind in ("artifact", "cache", "root"):
        target = "dir/x" if kind == "root" else "dir"
        if kind == "artifact":
            save = "actions/upload-artifact@v4\n        with: {path: dir, name: paper}"
            load = "actions/download-artifact@v4\n        with: {path: dir, name: paper}"
        else:
            save = f"actions/cache/save@v4\n        with: {{path: {target}, key: paper}}"
            load = f"actions/cache/restore@v4\n        with: {{path: {target}, key: paper}}"
        for fault in ("normal", "skip", "initial", "origin", "actor"):
            d = root / (kind + "-" + fault)
            d.mkdir()
            condition = "\n        if: false" if fault == "skip" else ""
            (d / "input.yml").write_text(f"""on: push
jobs:
  send:
    runs-on: ubuntu-latest
    steps:
      - run: |
          mkdir -p dir
          echo amber > dir/x
      - uses: {save}{condition}
  receive:
    needs: send
    runs-on: ubuntu-latest
    steps:
      - uses: {load}
      - run: cat dir/x
""")
            m, s = observe(binary, d)
            model, binding = instrument(m, s, fault)
            check({x["category"] for x in binding.values()} == {kind}, "category")
            (d / "model.smv").write_text(model)
            p = subprocess.run(
                ["NuSMV", "-int"],
                cwd=d,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                input=CMD.replace(b"-k 2 ", b"-k 16 "),
                timeout=60,
                check=False,
            )
            (d / "log").write_bytes(p.stdout)
            ans = receipt.decode(p.stdout, p.returncode)
            print(kind, fault, ans)
            if fault in ("normal", "skip"):
                check(
                    ans
                    == {
                        "invariant": "proved",
                        "existence": "absent" if fault == "skip" else "present",
                    },
                    "control",
                )
            else:
                check(ans["invariant"] == "counterexample", "corruption")


if __name__ == "__main__" and sys.argv[1] == "control":
    controls(Path(sys.argv[2]).resolve(), Path(sys.argv[3]))


def prepare(binary, v6, rollout, d):
    d.mkdir()
    meta = []
    for group in ("dev", "confirm"):
        root = rollout / "bench" / group
        orig = read(root / "inputs.json")
        check(
            orig["compiler"] == sha(binary) and orig["rows"] == sha(root / "reports.jsonl"),
            "compiler",
        )
        sources = Path(SETS[group][1]) if group == "dev" else v6 / SETS[group][1]
        rows = lines(root / "reports.jsonl")
        check(len(rows) == 500, "sample")
        for row in rows:
            if "save" not in row["solver"]:
                continue
            i = row["id"]
            with tempfile.TemporaryDirectory() as tmp:
                wd = Path(tmp)
                f = sources / (row["input"] + ".yml")
                check(sha(f) == f.stem, "input")
                shutil.copyfile(f, wd / "input.yml")
                m, src = observe(binary, wd)
            base = root / "load" / f"{i}.smv"
            check(sha(base) == row["scan"]["sha"], "original")
            r = {
                "group": group,
                "id": i,
                "projection": receipt.compare_base(levels.project(src), base.read_text()),
                "objects": "object" in row["solver"],
                "count": len(m.get("member_receipts", [])),
            }
            meta.append(r)
            if not r["count"]:
                continue
            check(r["objects"], "only member")
            model, binding = instrument(m, src)
            path = d / f"{len(meta) - 1}.smv"
            path.write_text(model)
            r.update(model=sha(path), entries=binding)
    (d / "index.json").write_text(json.dumps(meta, indent=2))
    (d / "commands").write_bytes(CMD)
    ids = sorted(
        [i for i, r in enumerate(meta) if r["count"]],
        key=lambda i: -(d / f"{i}.smv").stat().st_size,
    )
    (d / "order").write_text("".join(str(i) + "\n" for i in ids))
    pack(d, [d / "order", d / "commands", d / "index.json", *[d / f"{i}.smv" for i in ids]])
    print(Counter((r["group"], r["objects"], bool(r["count"])) for r in meta))


def examine(log, bindings, k=None):
    frames = list(steps(log, k))
    if k is not None:
        end = next(i for i, s in enumerate(frames) if s["v3_received"] == "TRUE")
        check(end > 0, "initial")
        frames = frames[: end + 1]
    prev, now = frames[-2:]
    check(
        all(
            s["v3_received"] == "FALSE" and all(s[f] == "FALSE" for f in bindings)
            for s in frames[:-1]
        ),
        "earlier",
    )
    labels = []
    for f, b in bindings.items():
        if now[f] != "TRUE":
            continue
        check(
            prev[b["source"]] == prev[b["presence"]] == "TRUE"
            and prev[b["outcome"]] == "v73756363657373",
            "origin",
        )
        check(
            int(prev["actor"]) == b["job"] + 1
            and prev["pc_j" + str(b["job"])] == "s" + str(b["step"]),
            "consumer",
        )
        check(prev[b["tag"]] == now[b["received_origin"]], "tag")
        labels.append(b["category"])
    check(labels and now["v3_received"] == "TRUE", "empty")
    return len(frames) - 1, labels


def finish(d):
    meta = read(d / "index.json")
    ids = list(map(int, (d / "order").read_text().splitlines()))
    check(
        (d / "commands").read_bytes() == CMD
        and sorted(ids) == [i for i, r in enumerate(meta) if r["count"]],
        "cohort",
    )
    files = [d / "order", d / "commands", d / "index.json", *[d / f"{i}.smv" for i in ids]]
    check(
        (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "manifest",
    )
    for i, log, m in data(d, ids):
        r = meta[i]
        check(sha(d / f"{i}.smv") == r["model"], "model")
        answer = receipt.decode(log, m["exit"])
        if m["exit"]:
            answer["existence"] = "unknown"
        if answer["existence"] == "present":
            depth, labels = examine(log, r["entries"])
            answer.update(depth=depth, labels=labels)
        r.update(**m, **answer)
    out = {"pin": sha(d / "SHA256SUMS"), "logs": sha(d / "traces.tgz")}
    for group in ("dev", "confirm"):
        rows = [r for r in meta if r["group"] == group]
        active = [r for r in rows if r["count"]]
        out[group] = {
            "save": len(rows),
            "object": sum(r["objects"] for r in rows),
            "member": len(active),
            "projection": Counter(r["projection"] for r in rows),
            "bindings": Counter(b["category"] for r in active for b in r["entries"].values()),
            "first": Counter(label for r in active for label in set(r.get("labels", []))),
            "invariant": Counter(x["invariant"] for x in active),
            "existence": Counter(x["existence"] for x in active),
            "exit": Counter(x["exit"] for x in active),
            "elapsed_ms": distribution([v["elapsed_ms"] for v in active]),
        }
    print(out)
    (d / "answers.json").write_text(json.dumps(meta, indent=2))
    (d / "summary.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(Path(sys.argv[2]).resolve(), *map(Path, sys.argv[3:]))
    elif sys.argv[1] == "finish":
        finish(Path(sys.argv[2]))
