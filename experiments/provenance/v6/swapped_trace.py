"""Check full shared state and order from a two-copy counterexample, not just test flags."""

import re
import sys
from pathlib import Path

from study import check, decode, read, request, sha
from swap import PIN, SUCCESS


def replay(text, info, log, prop):
    data = log.decode().replace("NuSMV > ", "")
    answer = re.split(
        r"^-- (?:invariant|specification) +(?:G +)?!" + prop + r" +is false *$",
        data,
        flags=re.MULTILINE,
    )
    check(len(answer) == 2, "absent or repeated result")
    block = re.split(r"^-- (?:invariant|specification) ", answer[1], flags=re.MULTILINE)[0]
    pieces = re.split(r"^ *-> State: (\d+\.\d+) <- *$", block, flags=re.MULTILINE)
    code = text.split("MODULE system_a(")[1]
    names = set(re.findall(r"^  next\((\w+)\)", code, re.MULTILINE))
    check(
        names and names == set(re.findall(r"^  init\((\w+)\)", code, re.MULTILINE)),
        "incomplete state",
    )
    position = len(info["prefix"])
    check(len(pieces) == 1 + 2 * (position + 3), "length")
    source = info["source"]
    receipt = info["receipt"]
    flags = {}
    for counter in range(position + 3):
        check(pieces[2 * counter + 1].endswith("." + str(counter + 1)), "gap")
        updates = re.findall(r"^ +([\w.]+) = (\S+) *$", pieces[2 * counter + 2], re.MULTILINE)
        check(len(dict(updates)) == len(updates), "duplicate")
        flags.update(updates)
        check(int(flags["mark"]) == counter, "clock")
        if counter <= position:
            check(all(flags["a." + k] == flags["b." + k] for k in names), "diverged before swap")
            if counter == position:
                check(
                    flags["a." + source] == "FALSE"
                    and flags["a.pc_j" + str(info["owner"])] == info["commit"]
                    and flags["a.pc_j" + str(info["reader"])] == info["restore"],
                    "pre-state",
                )
                if receipt != "FALSE":
                    check(flags["a." + receipt] == "FALSE", "already received")
        if counter < position + 2:
            joint = [info["owner"], info["reader"]]
            for w, suffix in [("a.", joint), ("b.", joint[::-1])]:
                check(int(flags[w + "actor"]) == (info["prefix"] + suffix)[counter] + 1, "actor")
        if counter == position + 1:
            check(
                flags["a." + source] == "TRUE" and flags["b." + source] == "FALSE", "creation point"
            )
            check(flags["b." + info["observed"]] == SUCCESS, "early lookup")
            if receipt != "FALSE":
                check(flags["b." + receipt] == "FALSE", "earlier transfer")
    for w in ["a.", "b."]:
        check(
            flags[w + source] == "TRUE"
            and flags[w + info["saved"]] == flags[w + info["observed"]] == SUCCESS,
            "operations",
        )
    check(flags[prop] == "TRUE", "target")
    if prop != "test_both":
        check(
            flags["a." + receipt] == "TRUE"
            and flags["b." + receipt] == "FALSE"
            and flags["a." + source + "_untrusted"] == flags["a." + receipt + "_untrusted"],
            "difference",
        )
    return {
        "shared_states": position + 1,
        "variables": len(names),
        "early": flags["b." + info["hit"]],
        "late": flags["a." + info["hit"]],
    }


def main(design, d):
    check(sha(design) == PIN, "input")
    src = read(design)
    stats = []
    for key, c in src.items():
        root = d / key
        m = read(root / "summary.json")
        check(
            (root / "input.yml").read_text() == c["yaml"] and sha(root / "test.smv") == m["model"],
            "case",
        )
        keys = list(c["expect"])
        for method in ["bdd", "sat"]:
            req = root / (method + ".in")
            props = re.findall(r'-p "!test_(\w+)"', req.read_text())
            check(set(props) == set(keys) and req.read_bytes() == request(method, props), "formula")
            log = root / (method + ".log")
            check(sha(log) == m[method]["log"] and m[method]["exit"] == 0, "run")
            obs = decode(log.read_bytes(), props)
            check(obs == m[method]["answers"] == c["expect"], "answer")
            for prop, hit in obs.items():
                if hit:
                    stats.append(
                        replay(
                            (root / "test.smv").read_text(),
                            m["info"],
                            log.read_bytes(),
                            "test_" + prop,
                        )
                    )
    print(len(src), len(stats), sum(x["variables"] * x["shared_states"] for x in stats))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
