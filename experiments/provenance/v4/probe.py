"""Author-controlled examples. CLI and NuSMV output stay under a new work directory."""

import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fixtures import sha

PIN = "271d47517285b4b9f7c70918979feba1f99cc28c344f5956094805ed7e050f5f"


def load(f):
    return json.loads(f.read_text())


def digest(f):
    return sha(f.read_bytes())


def require(flag, reason):
    if not flag:
        raise ValueError(reason)


def decode(data, keys):
    s = data.decode(errors="replace").replace("NuSMV > ", "")
    require(
        not re.search(
            r"error|undefined|unknown command|aborting|not well typed|cannot assign",
            s,
            re.IGNORECASE,
        ),
        "diagnostic",
    )
    require(
        re.findall(r"^(BEGINV4|ENDV4) *$", s, re.MULTILINE) == ["BEGINV4", "ENDV4"],
        "missing markers",
    )
    s = s.split("BEGINV4")[1].split("ENDV4")[0]
    parts = re.split(r"^-- invariant (.*?) +is (true|false) *$", s, flags=re.MULTILINE)
    require(
        [p.strip() for p in parts[1::3]] == ["FALSE"] + ["!test_" + k for k in keys],
        "wrong queries",
    )
    require(parts[2] == "false", "initial set")
    for prop, ans, trace in zip(parts[1::3], parts[2::3], parts[3::3], strict=True):
        if ans == "false":
            require(
                "-> State:" in trace
                and (
                    prop.strip() == "FALSE"
                    or re.search(r"^\s*" + prop.strip()[1:] + r" = TRUE\s*$", trace, re.MULTILINE)
                ),
                "missing witness",
            )
    return {k: v == "false" for k, v in zip(keys, parts[5::3], strict=True)}


def probes(m, expect, placement):
    facts = {}
    test = {"build": "pc_j0 = done"}
    objects = m["objects"]
    if "unresolved" in expect:
        facts.update(
            unresolved=any(x["code"] == "setup-cache-unresolved" for x in m["ir"]["diagnostics"]),
            has_object=bool(objects),
        )
    if "save" in expect:
        if len(objects) != 1:
            return facts, test
        o = objects[0]["id"]
        test["save"] = o
        if "early" in expect:
            test["early"] = f"{o} & (pc_j0 = waiting | pc_j0 = s0 | pc_j0 = s1 | pc_j0 = post0)"
    if "receive" in expect and "save" in test:
        test["receive"] = "transfer"
    if "excluded" in expect and "save" in test:
        bad = [x["presence"] for x in m["members"] if x["relative_path"].endswith("b.txt")]
        if bad:
            test["excluded"] = " | ".join(bad)
        else:
            facts["excluded"] = False
    if "value" in expect and "save" in test:
        receipts = [
            x
            for x in m.get("member_receipts", [])
            if x["job"] == 1 and x["object"] == o and x["destination"].endswith("/a.txt")
        ]
        readers = [x for x in m["use_sites"] if x["job"] == 1 and x["kind"] == "file-read"]
        # Only this fixed cohort: literal echo to a single cache file, closed initial
        # inventory, one producer and a direct read after restore. The root entry
        # alone cannot establish the existence of a named file in other workflows.
        if placement and not receipts and objects[0]["cache"] and len(readers) == 1:
            path = readers[0]["file"]
            src = "file_j0_v" + path.encode().hex()
            members = m.get("members", [])
            got = [
                x
                for x in m.get("object_receipts", [])
                if x["job"] == 1 and x["object"] == o and x["destination"] == path
            ]
            if (
                path.endswith("/a.txt")
                and objects[0]["path"] == path
                and len(members) == len(got) == 1
                and members[0]["source_file"] == src
                and not members[0]["relative_path"]
            ):
                placed = "restore_placed_j1_file_j1_v" + path.encode().hex()
                receipts = [
                    {
                        "destination": path,
                        "received": " & ".join(
                            [got[0]["received"], members[0]["presence"], placed]
                        ),
                    }
                ]
        if len(receipts) == len(readers) == 1 and readers[0]["file"] == receipts[0]["destination"]:
            r = readers[0]
            prefix = f"""pc_j1 = done & {o} & {receipts[0]["received"]} & {r["content_flag"]}"""
            match = r["content_value"] + " = v616d6265720a"
            test["value"] = prefix + " & " + match
            test["wrong"] = prefix + " & !(" + match + ")"
    return facts, test


def check(binary, fixtures, out, label, case, method, placement):
    d = out / label
    d.mkdir()
    for name, f in [("yaml", "main.yml"), ("scenario", "scenario.json")]:
        src = fixtures / label / f
        require(digest(src) == case[name], "fixture drift")
        shutil.copyfile(src, d / f)
    expected = case["expected"]
    meta = {"answers": {}, "probes": [], "expected": expected}
    try:
        cmd = [
            binary,
            "compile",
            "main.yml",
            "--scenario",
            "scenario.json",
            "--trace-member-receipts",
            "--trace-object-receipts",
            "--trace-uses",
            "--output",
            "model.smv",
        ]
        if placement:
            cmd.extend(["--observe-restore-placement", "true"])
        p = subprocess.run(
            cmd, check=False, cwd=d, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        (d / "compile.log").write_bytes(p.stdout)
        require(p.returncode == 0, "compile")
        m = load(d / "model.smv.map.json")
        facts, queries = probes(m, expected, placement)
        meta.update(
            codes=sorted({x["code"] for x in m["ir"]["diagnostics"]}),
            model=digest(d / "model.smv"),
            probes=list(queries),
        )
        smv = (
            (d / "model.smv").read_text()
            + "\nDEFINE\n"
            + "".join("  test_" + k + " := (" + v + ");\n" for k, v in queries.items())
        )
        (d / "test.smv").write_text(smv)
        inv = "check_invar" if method == "bdd" else "check_invar_bmc_inc -a zigzag -k 24"
        commands = [
            "read_model -i test.smv",
            "go" if method == "bdd" else "go_bmc",
            "echo BEGINV4",
            inv + ' -p "FALSE"',
        ]
        commands += [inv + ' -p "!test_' + k + '"' for k in queries]
        req = "\n".join([*commands, "echo ENDV4", "quit", ""]).encode()
        (d / "request").write_bytes(req)
        p = subprocess.run(
            ["NuSMV", "-int"],
            check=False,
            cwd=d,
            input=req,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=90,
        )
        (d / "answer.log").write_bytes(p.stdout)
        require(p.returncode == 0, "exit")
        meta["answers"] = {**facts, **decode(p.stdout, list(queries))}
        meta.update(log=sha(p.stdout), query=sha(smv.encode()), command=sha(req))
    except (subprocess.TimeoutExpired, ValueError) as e:
        meta["unknown"] = str(e)
    meta["missing"] = sorted(set(expected) - set(meta["answers"]))
    meta["diff"] = [k for k, v in meta["answers"].items() if expected[k] != v]
    meta["ok"] = not meta["diff"] and not meta["missing"]
    return label, meta


def run(binary, fixtures, out, method, placement=False):
    require(method in ("bdd", "sat"), "method")
    require(digest(fixtures / "index.json") == PIN, "cohort")
    index = load(fixtures / "index.json")
    out.mkdir()
    with ThreadPoolExecutor(4) as pool:
        data = dict(
            pool.map(lambda k: check(binary, fixtures, out, k, index[k], method, placement), index)
        )
    report = {
        "placement": placement,
        "binary": digest(binary),
        "nusmv": digest(Path(shutil.which("NuSMV"))),
        "method": method,
        "rows": data,
    }
    (out / "result.json").write_text(json.dumps(report, sort_keys=True, indent=2))
    print(
        Counter(
            (v.get("unknown", ""), tuple(v["missing"]), tuple(v["diff"])) for v in data.values()
        )
    )


if __name__ == "__main__":
    run(*(Path(x).resolve() for x in sys.argv[1:4]), sys.argv[4], sys.argv[5:] == ["placement"])
