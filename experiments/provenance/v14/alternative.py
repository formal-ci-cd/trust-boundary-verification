"""Cross-check negative outcomes with BDD + COI. Keep every inconclusive run."""

import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

from resolve import V8, V11, check, data, read, sha

# isort: split
from long_order import pack

REQUEST = b"""set cone_of_influence
read_model -i model.smv
go
echo START
check_invar -p "FALSE"
echo CORE
check_invar -p "!v3_received"
echo END
quit
"""


SIFT = REQUEST.replace(b"go\n", b"go\ndynamic_var_ordering -e sift\ndynamic_var_ordering\n")


def verdict(raw, rc):
    text = raw.decode(errors="replace").replace("NuSMV > ", "")
    if (
        b"dynamic_var_ordering" in REQUEST
        and 'Dynamic variable ordering is enabled with method: "sift".' not in text
    ):
        return "unknown"
    if rc or re.search(
        "error|aborting|memory exhausted|out of memory|lack of memory|malloc failed|undefined|not well typed|unknown command|cannot assign",
        text,
        re.IGNORECASE,
    ):
        return "unknown"
    if re.findall(r"^(START|CORE|END) *$", text, re.MULTILINE) != ["START", "CORE", "END"]:
        return "unknown"
    a, b = text.split("CORE")

    def answers(part):
        return re.findall(r"^-- invariant (\S+) +is (true|false) *$", part, re.MULTILINE)

    if answers(a) != [("FALSE", "false")] or "-> State: 1.1 <-" not in a:
        return "unknown"
    if answers(b) == [("!v3_received", "true")]:
        return "absent"
    if (
        answers(b) == [("!v3_received", "false")]
        and "-> State: 2.1 <-" in b
        and "v3_received = TRUE" in b
    ):
        return "present"
    return "unknown"


def control(dest):
    dest.mkdir()
    base = Path("outputs/provenance-v5/clean-v4/controls")
    for k in ["object", "member"]:
        for variant in ["normal", "skip"]:
            d = dest / (k + "-" + variant)
            d.mkdir()
            shutil.copyfile(base / variant / (k + ".smv"), d / "model.smv")
            p = subprocess.run(
                ["NuSMV", "-int"],
                cwd=d,
                input=REQUEST,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=60,
                check=False,
            )
            (d / "log").write_bytes(p.stdout)
            obs = verdict(p.stdout, p.returncode)
            check(
                obs == ("present" if variant == "normal" else "absent"), (d, obs, p.stdout[-160:])
            )
            check(
                verdict(p.stdout, 124) == "unknown"
                and verdict(p.stdout.replace(b"END", b"OTHER"), 0) == "unknown",
                "gate",
            )
            print(k, variant, obs)


def candidates(rows):
    files = {}
    for x in rows:
        if x["kind"] == "object":
            path = V8 / "both" / "bench" / x["group"] / "object" / (str(x["id"]) + ".smv")
        elif x["kind"] == "member":
            p = V11 / "main"
            [index] = [
                n
                for n, z in enumerate(read(p / "index.json"))
                if (z["group"], z["id"]) == (x["group"], x["id"])
            ]
            path = p / f"{index}.smv"
        else:
            continue
        check(sha(path) == x["model"], "changed")
        files[x["group"], x["kind"], x["id"]] = path
    positive = {
        (r["group"], r["kind"], r["id"])
        for r in rows
        if r["result"] == "present" and r["kind"] != "save"
    }
    negative = {
        ("dev", "object", 252),
        ("dev", "object", 294),
        ("dev", "member", 352),
        ("confirm", "object", 95),
        ("confirm", "object", 173),
    }
    check(not positive.intersection(negative), "disagreement")
    extras = set()
    for t in negative:
        pool = {y for y in positive if y[:2] == t[:2]}
        extras.add(
            min(pool, key=lambda y: (abs(files[y].stat().st_size - files[t].stat().st_size), y))
        )
    for g, k, i in sorted(negative | extras):
        yield (
            {
                "group": g,
                "kind": k,
                "id": i,
                "expected": "absent" if (g, k, i) in negative else "present",
            },
            files[g, k, i],
        )


def run(source, d, mode):
    rows = list(candidates(read(source / "internal.json")))
    if mode == "prepare":
        d.mkdir()
    paths = [d / "order", d / "commands"]
    info = []
    for n, (z, f) in enumerate(rows):
        model = d / f"{n}.smv"
        if mode == "prepare":
            shutil.copyfile(f, model)
        check(sha(f) == sha(model), "wrong model")
        paths.append(model)
        info.append(dict(**z, model=sha(f)))
    ids = (
        [2, 4, 5, 9, 3, 0, 1, 6, 7, 8]
        if b"dynamic_var_ordering" in REQUEST or b"backward" in REQUEST
        else list(range(len(rows)))
    )
    order = "".join(str(i) + "\n" for i in ids)
    if mode == "prepare":
        (d / "order").write_text(order)
        (d / "commands").write_bytes(REQUEST)
        (d / "index.json").write_text(json.dumps(info, indent=2))
        pack(d, paths)
        return
    check(
        read(d / "index.json") == info
        and (d / "order").read_text() == order
        and (d / "commands").read_bytes() == REQUEST,
        "batch",
    )
    check(
        (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in paths),
        "digest",
    )
    for n, raw, item in data(d, ids):
        obs = verdict(raw, item["exit"])
        info[n].update(**item, observed=obs)
    (d / "answers.json").write_text(json.dumps(info, indent=2))
    result = {
        k: {
            "observed": Counter(x["observed"] for x in info if x["expected"] == k),
            "exit": Counter(x["exit"] for x in info if x["expected"] == k),
        }
        for k in ("present", "absent")
    }
    (d / "summary.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print(result)


if __name__ == "__main__":
    if sys.argv[-1] in ("sift", "backward-sift"):
        REQUEST = SIFT
    if sys.argv[-1] in ("backward", "backward-sift"):
        REQUEST = REQUEST.replace(
            b'check_invar -p "!v3_received"', b'check_invar -s backward -p "!v3_received"'
        )
    if sys.argv[1] == "control":
        control(Path(sys.argv[2]))
    else:
        run(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[1])
