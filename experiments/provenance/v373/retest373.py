"""Trace the old review panel and literal-character controls to the pinned bundles."""

import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v370"))
import check370 as old
import review370 as review
from names370 import names
from review370 import SOLVER, check, digest, encode, one


def extra():
    pins = json.loads((HERE / "contracts.json").read_bytes())
    data = {}
    for mode in ("serial", "mixed"):
        control = names()[f"names-{mode}-plain"]
        for version in range(4, 8):
            pin = pins[f"v{version}/upload"]
            for code in pin["name_extra"] + pin["path_codes"] + [45, 95, 65295]:
                key = f"char-{mode}-{version}-{code}"
                name = json.dumps("part" + chr(code) + "note", ensure_ascii=False)
                data[key] = {
                    k: (
                        v.replace("note-part", name).replace(
                            "upload-artifact@v4", f"upload-artifact@v{version}"
                        )
                        if k.endswith(".yml")
                        else v
                    )
                    for k, v in control.items()
                }
    return data


def controls():
    c = review.cases()
    n = names()
    check(digest(encode(c)) == old.PIN and digest(encode(n)) == old.NAME_PIN, "control")
    return c | n | extra()


def expected_names(k):
    if k.startswith("char-"):
        kind = "plain" if int(k.rsplit("-", 1)[1]) in (45, 95, 65295) else "target"
    else:
        kind = k.rsplit("-", 1)[1]
    if kind == "plain":
        return {
            "both_saved",
            "joint_write",
            "saved",
            "restored",
            "to_success",
            "writer",
            "done",
            "ended",
        }
    if kind == "target":
        return {"failed", "ended"}
    check(kind == "aux", "aux")
    return {"saved", "restored", "to_failure", "failed", "ended"}


def audit(result):
    prior = old.read("results.json", review.cases(), old.PIN) | old.read(
        "name-results.json", names(), old.NAME_PIN
    )
    jobs = controls()
    rows = result["rows"]
    check(
        rows.keys() == jobs.keys()
        and result["solver"] == SOLVER
        and result["bin"]
        == "c5b3cc8aeb607b3db7635234f71fe3f1e4ce9417f5409a89ea90c0b25b72a020",
        "provenance",
    )
    mismatches = []
    flips = []
    refused = 0
    answers = 0
    for k, t in jobs.items():
        r = rows[k]
        check(r["input"] == digest(encode(t)), k)
        if k in prior and prior[k]["code"]:
            check(
                r["code"] == 1
                and r["reason"] == prior[k]["reason"]
                and "answers" not in r,
                k,
            )
            refused += 1
            continue
        check(
            r["code"] == 0
            and all(
                len(bytes.fromhex(r[key])) == 32
                for key in ("log", "model", "map", "probe")
            ),
            k,
        )
        a = r["answers"]
        check(all(type(x) is int and x in (0, 1) for x in a.values()), "answer")
        answers += len(a)
        if k.startswith(("names-", "char-")):
            want = expected_names(k)
            check(
                len(a) == 10 and r["diagnostics"] == ["cache-inventory-closed"],
                (k, r["diagnostics"]),
            )
        else:
            old.check_group(k, r)
            if k.startswith("tail-"):
                want = {"saved", "at_tail"}
                if k == "tail-free":
                    want.update(("ended", "done", "restored", "to_success"))
            else:
                want, labels = old.oracle(k)
                check(a.keys() == labels, k)
        check(want <= a.keys(), k)
        mismatches.extend((k, n, v) for n, v in a.items() if v != int(n in want))
        if k in prior:
            previous = prior[k]["answers"]
            check(previous.keys() == a.keys(), k)
            flips.extend((k, n, v) for n, v in a.items() if v != previous[n])
    print(
        len(rows),
        "rows",
        refused,
        "refused",
        answers,
        "questions",
        len(mismatches),
        "differences",
        mismatches[:6],
        "flips",
        len(flips),
        flush=True,
    )
    check(not mismatches and refused == 11 and answers == 1702, "mismatch")
    check(sum(n == "reverse_skip" and not v for _, n, v in flips) == 5, "skips")
    check(
        all(n == "reverse_skip" or k.startswith("names-") for k, n, _ in flips),
        "unexpected flip",
    )


def run(d, b):
    s = Path(shutil.which("NuSMV"))

    def versions():
        return {"bin": digest(b.read_bytes()), "solver": digest(s.read_bytes())}

    result = versions()
    check(result["solver"] == SOLVER, "solver")
    d.mkdir()
    rows = {}
    for k, case in controls().items():
        path = d / k
        item = one(path, case, b, s)
        if not item["code"] and not k.startswith(("char-", "names-")):
            m = json.loads((path / "pair.smv.map.json").read_bytes())
            steps = m["ir"]["jobs"][0]["steps"]
            item["origin"] = [x["source"].split(".steps")[-1] for x in steps]
            item["group"] = steps[1].get("parallel")
        rows[k] = item
    check(result == versions(), "changed tools")
    result["rows"] = rows
    (d / "results.json").write_bytes(encode(result))
    audit(result)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        audit(json.loads((HERE / "results.json").read_bytes()))
    else:
        run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
