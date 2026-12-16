"""Explore witnesses only. Eliminate a case arm only with a false guard.
No source or workflow changes. A non-witness here proves nothing.
"""

import hashlib
import json
import re
import subprocess
import sys
import tarfile
from pathlib import Path

from restrict_actor import (
    commands,
    digest,
    load,
    logs,
    require,
    review,
    specialized,
    validate,
)

PAREN = re.compile(r"\(([^()]*)\)")
TERM = re.compile(r"^([A-Za-z0-9_]+)\s*(?:&\s*[^|<>:;?]+)?$")
SPECIAL = re.compile(r"\b(?:xor|xnor|union|mod|case|esac|in)\b")
DEF = re.compile(r"^  (cache_(?:save_)?guard_\d+) := (.*);$")
OWNER = re.compile(r"\((object_\d+) & !\(outcome_j(\d+)_s\d+ = v73756363657373\)\)")


def impossible(s, dead):
    # Replace nested parentheses with a neutral token or a proven FALSE.
    # Only the leftmost conjunct may give a proof. Do not rewrite the RHS.
    def simple(x):
        m = TERM.fullmatch(x.strip())
        return bool(m and m[1] in dead and not SPECIAL.search(x))

    while "(" in s:
        s, n = PAREN.subn(lambda m: "FALSE" if simple(m[1]) else "Wrapped", s)
        if not n:
            return False
    return ")" not in s and simple(s)


def reduce_model(src, order):
    base = specialized(src, order)
    links = OWNER.findall(base.split("  v3_inconsistent := ")[1].split(";")[0])
    require(
        len(links) == len(dict(links))
        and set(dict(links)) == set(re.findall(r"^  (object_\d+) : boolean;", src, re.MULTILINE)),
        "origins",
    )
    excluded = {o for o, j in links if int(j) not in order}
    dead = {"FALSE", *excluded}
    defs = dict(m.groups() for line in base.splitlines() if (m := DEF.match(line)))
    for k in sorted(defs, key=lambda x: int(x.rsplit("_", 1)[-1])):
        if impossible(defs[k], dead):
            dead.add(k)
    removed = 0
    output = []
    for line in base.splitlines():
        m = DEF.match(line)
        if m and m[1] in dead:
            line = "  " + m[1] + " := FALSE;"
        elif line.startswith("    ") and line.endswith(";") and " : " in line:
            left, sep, _ = line.strip().partition(" : ")
            if sep and "case " not in line and impossible(left, dead):
                removed += 1
                continue
        elif line.startswith("TRANS ") and line.count(" -> ") == 1:
            left = line[6:].split(" -> ")[0]
            if impossible(left, dead):
                removed += 1
                continue
        output.append(line)
    # These are explicit restrictions, never lemmas about the unrestricted machine.
    output.extend("INVAR !" + name for name in sorted(excluded))
    return (
        "\n".join(output) + "\n",
        excluded,
        {"dropped": removed, "defs": len(dead) - len(excluded) - 1, "excluded": len(excluded)},
    )


def verify(log, k, kind, order, excluded):
    review(log, order, k, kind)
    parts = log.decode().split("-> State: ")[1:]
    require(len(parts) == k + 1, "frames")
    flags = {}
    created = None
    for n, part in enumerate(parts):
        flags.update(re.findall(r"^ +(object_\d+) = (TRUE|FALSE) *$", part, re.MULTILINE))
        require(all(flags[name] == "FALSE" for name in excluded), "excluded origin")
        if kind == "save" and created is None and "TRUE" in flags.values():
            created = n
    if kind == "save":
        require(created and created <= k, "empty or initially present")
    return created


def test(root, d):
    d.mkdir()
    dead = {"FALSE", "object_0"}
    for s in ["(FALSE & x)", "(((object_0 & y) & (a | b)) & z)", "(FALSE & (x -> y))"]:
        require(impossible(s, dead), s)
    for s in [
        "!(FALSE & x)",
        "(FALSE | x)",
        "(FALSE & x) | y",
        "((FALSE & x) -> a)",
        "(object_01 & y)",
        "(object_0 = FALSE)",
        "(object_0 & a xor b)",
        "(FALSE & x <-> FALSE)",
        "(TRUE & !object_0)",
        "(object_0 & x) = FALSE",
    ]:
        require(not impossible(s, dead), s)
    for tag, want in [("normal", "present"), ("skip", "unconfirmed"), ("inactive", "unconfirmed")]:
        src = (
            root / "clean-v4/controls" / ("normal" if tag == "inactive" else tag) / "object.smv"
        ).read_text()
        from schedule import order_for

        order = order_for(
            load(
                root
                / "clean-v4/controls"
                / ("normal" if tag == "inactive" else tag)
                / "objects.smv.map.json"
            ),
            "object",
        )
        if tag == "inactive":
            order = order[:1]
        reduced, excluded, stats = reduce_model(src, order)
        for name, text in [("original", specialized(src, order)), ("folded", reduced)]:
            wd = d / (tag + name)
            wd.mkdir()
            model = wd / "model.smv"
            model.write_text(text)
            p = subprocess.run(
                ["NuSMV", "-int"],
                cwd=wd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                input=commands("object", 26),
                timeout=90,
                check=False,
            )
            (wd / "solver.log").write_bytes(p.stdout)
            status, _ = validate(p.stdout, p.returncode, 26, "object", model)
            require(status == want, "control " + tag)
            if status == "present":
                verify(p.stdout, 26, "object", order, excluded)
        print(tag, stats)
    require(stats["dropped"] > 0 and excluded, "unchanged")


def run(root, mode, d):
    if mode == "control":
        return test(root, d)
    result = {}
    for label, kind, i, order, k in [
        ("small", "object", 328, [0, 1], 26),
        ("save", "save", 238, [9], 12),
        ("object", "object", 238, [25, 26], 26),
    ]:
        path = root / "c5" / kind / f"{i}.smv"
        require(digest(path) == load(root / "c5/initial.json")[kind][str(i)]["model"], "source")
        src = path.read_text()
        require(
            specialized(src, order) == (root / "focus" / kind / f"{i}.smv").read_text(), "origin"
        )
        reduced, excluded, stats = reduce_model(src, order)
        wd = d / label
        f = wd / f"{i}.smv"
        req = commands(kind, k)
        if mode == "prepare":
            wd.mkdir()
            f.write_text(reduced)
            (wd / "commands").write_bytes(req)
            (wd / "order").write_text(str(i) + "\n")
            files = [wd / "commands", wd / "order", f]
            pin = wd / "SHA256SUMS"
            pin.write_text("".join(digest(g) + "  " + g.name + "\n" for g in files))
            with tarfile.open(wd / "input.tar.gz", "x:gz") as t:
                for g in [*files, pin]:
                    t.add(g, arcname=g.name)
            print(label, stats, len(src), len(reduced), digest(pin), flush=True)
        else:
            require(
                f.read_text() == reduced
                and (wd / "commands").read_bytes() == req
                and (wd / "order").read_text() == str(i) + "\n",
                "drift",
            )
            require(
                (wd / "SHA256SUMS").read_text()
                == "".join(
                    digest(g) + "  " + g.name + "\n" for g in (wd / "commands", wd / "order", f)
                ),
                "manifest",
            )
            raw = logs(wd / "traces.tgz", [{"id": i}])
            log = raw[f"{i}/solver.log"]
            code, seconds, h, name = raw[f"{i}/status"].decode().split()
            require(hashlib.sha256(log).hexdigest() == h and name == "solver.log", "solver")
            status, first = validate(log, int(code), k, kind, f)
            if status == "present":
                created = verify(log, k, kind, order, excluded)
                if kind == "save":
                    first = created
            print(label, status, first, code, seconds)
            result[label] = {
                "status": status,
                "first": first,
                "base": digest(path),
                "model": digest(f),
                "stats": stats,
                "exit": int(code),
                "sha": h,
                "seconds": int(seconds),
            }
            if label == "small":
                require(status == "present", "positive check")
                if mode == "calibrate":
                    return
    if mode == "finish":
        (d / "answers.json").write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
