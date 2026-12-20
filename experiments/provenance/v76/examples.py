"""Replay the archived examples. Observe an equal-name joint witness and its controls."""

import sys, re
from pathlib import Path
from recheck import V, check, read, require, sha, store
from evaluate import emit


def examples(d):
    out = {}
    for name, old in read(V / "v75/examples/index.json").items():
        group = (
            "disjoint"
            if name.startswith("cache-")
            else "extended"
            if name in ("read-extra", "read-off")
            else "grid75"
        )
        table = read(d / "eval/valuation" / (group + ".json"))
        key = old["key"]
        trial = read(d / "eval/finite" / group / "results.json")
        owner = trial["owners"][key]
        require(
            sha(d / "eval/finite" / group / owner / "input.yml") == old["source"],
            "source",
        )
        row = table[key]
        new = row["answers"]
        require(not row["mismatch"], "unexpected")
        out[name] = dict(
            key=key,
            source=old["source"],
            old=[old["transfer"], old["l2"]],
            selector=row["selector"],
            now=[new["transfer"], new.get("l2", "unexpressible")],
        )
    return out


def witness(d):
    key = "artifact-step-independent-pr-contents-keep-direct-ok-blue-blue-sym"
    model = d / "eval/finite/grid75" / key / "target.smv"
    names = [
        "pc_j1",
        "pc_j0",
        "path_class_0",
        "path_class_1",
        "object_0",
        "member_receipt_0",
        "member_receipt_0_untrusted",
        "received_member_explicit_privileged_2",
        "observed_use_2_write_contents",
        "l2_target",
    ]
    terms = {
        "initial": "TRUE",
        "joint": "(" + " & ".join(names[4:] + ["path_class_0 = path_class_1"]) + ")",
        "split": "(object_0 & path_class_0 != path_class_1)",
        "excluded": "(transfer & path_class_0 != path_class_1)",
    }
    for method in ["backward", "sat"]:
        folder = d / ("witness-" + method)
        if not folder.exists():
            folder.mkdir()
            store(
                folder / "row.json",
                check.named.check(folder, model, terms, method, 32, 90, True),
            )
        check.recipes.parse(
            (folder / "commands").read_text(),
            terms.keys(),
            32 if method == "sat" else 0,
            True,
        )
        reply = check.assess.verify_direct(folder, model, terms, True)
        require(
            reply
            == dict(
                initial="reach", joint="reach", split="reach", excluded="unreachable"
            ),
            "joint",
        )
    log = d / "witness-backward/result.log"
    w = log.read_text().split("BEGIN_joint_V16")[1].split("END_joint_V16")[0]
    states = []
    last = {}
    for text in re.split(r"-> State: [0-9.]+ <-", w)[1:]:
        delta = {
            k: v for k, v in re.findall(r"^\s*(\w+) = (\S+)", text, re.M) if k in names
        }
        states.append(delta)
        last.update(delta)
    require(
        all(last[k] == "TRUE" for k in names[4:]) and last[names[2]] == last[names[3]],
        "trace",
    )
    return dict(
        key=key,
        model=sha(model),
        terms=terms,
        replies=reply,
        log=sha(log),
        deltas=states,
    )


def full(d):
    out = {}
    for name in ("read-base", "two-sym"):
        key = read(V / "v75/examples/index.json")[name]["key"]
        log = d / "full" / (key + ".log")
        data = read(d / "full" / (key + ".json"))
        require(
            log.read_text().startswith("command: NuSMV -dynamic -ctt ")
            and "No deadlock state exists" in log.read_text(),
            "totality",
        )
        require(
            data["exit_code"] == 0
            and data["initial_states_nonempty"]
            and data["ctl_initial_states_nonempty"]
            and [
                p["value"]
                for p in data["properties"]
                if p["expression"] == "AG !l2_target"
            ]
            == [False],
            "CTL",
        )
        out[name] = dict(
            total=True,
            reach=True,
            coverage=data["status"],
            seconds=data["seconds"],
            log=sha(log),
        )
    return out


if __name__ == "__main__":
    d = Path(sys.argv[1])
    emit(d / "examples.json", dict(pairs=examples(d), joint=witness(d), ctl=full(d)))
