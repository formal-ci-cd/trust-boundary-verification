"""A reduced-model result is only a candidate. Validate full finite runs in NuSMV."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

import availability
import named
import prefix
from cohort import digest, require, write


def evaluate(m, case, terms, values):
    def hit(name):
        require(values[name] in ("TRUE", "FALSE"), name)
        return values[name] == "TRUE"

    if case:
        receipts = [
            r
            for r in m["member_receipts"]
            if (r["object"], r["relative_path"]) == (case["obj"], case["member"])
            and hit(r["received"])
        ]
        sites = {r["symbol"]: r for r in m["use_sites"]}
        relevant = [
            s
            for s in m["received_reads"]["opaque"]
            if any(
                r["job"] == sites[s["site"]]["job"]
                and r["step"] < sites[s["site"]]["step"]
                for r in receipts
            )
        ]
        obs = {
            "receipt": bool(receipts),
            "choice": any(hit(s["member_read"]) for s in relevant),
            "decline": any(hit(s["member_not_read"]) for s in relevant),
        }
    else:
        obs = {"receipt": any(hit(r["received"]) for r in m["object_receipts"])}
        for key, group, kind in [
            ("choice", "opaque", "shared_read"),
            ("decline", "opaque", "shared_not_read"),
            ("explicit", "explicit", "shared_read"),
        ]:
            obs[key] = any(hit(s[kind]) for s in m["received_reads"][group])
    return sorted(k for k in terms if obs[k])


def frame(code, log, goal, k, m, case, terms, path):
    names = {"state": set(), "input": set()}
    section = None
    for line in code.splitlines():
        if line and not line.startswith(" "):
            section = {"FROZENVAR": "state", "VAR": "state", "IVAR": "input"}.get(line)
        elif section and line.strip():
            match = re.fullmatch(r"  (\w+) : (.+);", line)
            require(match, "unknown declaration")
            if not (
                re.fullmatch(r"\{\w+\}", match[2])
                or re.fullmatch(r"(\d+)\.\.\1", match[2])
            ):
                names[section].add(match[1])
    require("actor" in names["input"] and names["state"], "empty domains")
    body = (
        log.split("FROM_" + goal + "_18")[1]
        .split("TO_" + goal + "_18")[0]
        .replace("NuSMV > ", "")
    )
    blocks = re.split(
        r"^ *-> (State|Input): (\d+)\.(\d+) <- *$", body, flags=re.MULTILINE
    )
    require(
        len(blocks) >= 1 + 4 * (2 * k + 1) and len(set(blocks[2::4])) == 1, "truncated"
    )
    state = {"state": {}, "input": {}}
    with path.open("x") as f:
        f.write(
            '<?xml version="1.0" encoding="UTF-8"?>\n<counter-example type="0" id="1" desc="receipt">\n'
        )
        for i in range(2 * k + 1):
            what, _, n, part = blocks[4 * i + 1 : 4 * i + 5]
            t = what.lower()
            require(
                (t, int(n)) == (("state", "input")[i % 2], (i + 1) // 2 + 1),
                "misalignment",
            )
            pairs = re.findall(r"^ +(\w+) = ([\w-]+) *$", part, re.MULTILINE)
            require(len(pairs) == len(dict(pairs)), "duplicate assignment")
            x = state[t]
            x.update((key, v) for key, v in pairs if key in names[t])
            require(names[t] == x.keys(), "missing value")
            if t == "state":
                f.write("<node>\n")
            f.write(f'<{t} id="{n}">\n')
            f.writelines(
                f'<value variable="{key}">{v}</value>\n' for key, v in x.items()
            )
            f.write(f"</{t}>\n")
            if t == "input" or i == 2 * k:
                f.write("</node>\n")
        f.write("<loops></loops></counter-example>\n")
    chosen = evaluate(m, case, terms, state["state"])
    require(goal in chosen, "query and final state differ")
    return chosen


def accepts(text, r, k):
    if (
        r["exit"]
        or r["timeout"]
        or re.search(
            r"(?i)error|undefined|incomplete|aborting|unknown command|not well typed|missing value|failed",
            text,
        )
    ):
        return False
    body = text.replace("NuSMV > ", "")
    return bool(
        re.findall(r"^(BEGIN|COMPLETE) *$", body, re.MULTILINE) == ["BEGIN", "COMPLETE"]
        and body.count("Trace is stored at 1 index") == 1
        and body.count("Trace 1 execution completed successfully.") == 1
        and re.findall(r"^(\d+) steps? performed\.", body, re.MULTILINE) == [str(k)]
        and re.findall(r"^-- executing step (\d+) \.\.\. ok *$", body, re.MULTILINE)
        == list(map(str, range(1, k + 1)))
    )


def stop(cmd, fast):
    require(cmd.endswith("quit\n"), "unexpected termination")
    return cmd[:-5] + "quit -x\n" if fast else cmd


def replay(src, d, path, a, k):
    model = d / "model.smv"
    model.symlink_to((src / "model.smv").resolve())
    cmd = d / "replay.in"
    cmd.write_text(
        stop(
            "read_model -i model.smv\ngo_bmc\necho BEGIN\nread_trace "
            + path.name
            + "\nexecute_traces -v -e sat\necho COMPLETE\nquit\n",
            a.fast_exit,
        )
    )
    log = d / "replay.log"
    info = named.run_process(["NuSMV", "-int"], d, log, cmd, a.replay_timeout)
    ok = accepts(log.read_text(errors="replace"), info, k)
    info.update(
        xml=digest(path),
        steps=k,
        model=digest(model),
        accepted=ok,
        commands=digest(cmd),
    )
    write(d / "replay.json", info)
    return info


def one(a, key, d):
    src, m, case, terms = prefix.base_data(a, key)
    terms.pop("initial", None)
    code = (src / "model.smv").read_text()
    orders = prefix.schedules(m, code, case)
    d.mkdir(parents=True)
    record = {
        "key": key,
        "model": digest(src / "model.smv"),
        "accepted": [],
        "trials": [],
    }
    for rank, (k, order) in enumerate(orders[: a.limit]):
        trial = d / str(rank)
        trial.mkdir()
        write(trial / "terms.json", {"order": order, "terms": terms})
        subprocess.run(
            [sys.executable, Path(__file__).with_name("reduce18.py"), src, trial],
            check=True,
        )
        for goal in a.goals:
            if goal not in terms or goal in record["accepted"]:
                continue
            q = trial / goal
            q.mkdir()
            model = q / "prefix.smv"
            model.symlink_to((trial / "prefix.smv").resolve())
            cmd = q / "commands"
            cmd.write_text(stop(prefix.request([goal], k), a.fast_exit))
            log = q / "search.log"
            info = named.run_process(["NuSMV", "-int"], q, log, cmd, a.timeout)
            text = log.read_text(errors="replace")
            depth = prefix.decode(
                text, [goal], k, not info["exit"] and not info["timeout"]
            )[goal]
            info.update(
                depth=depth,
                rank=rank,
                goal=goal,
                model=digest(model),
                commands=digest(cmd),
            )
            if depth:
                path = q / "trace.xml"
                found = frame(code, text, goal, depth, m, case, terms, path)
                info["hits"] = found
                info["replay"] = replay(src, q, path, a, depth)
                if info["replay"]["accepted"]:
                    require(info["replay"]["model"] == record["model"], "wrong replay")
                    record["accepted"] = sorted(set(record["accepted"]) | set(found))
            write(q / "attempt.json", info)
            record["trials"].append(info)
            print(key, rank, goal, depth, record["accepted"], flush=True)
        if set(a.goals).intersection(terms) <= set(record["accepted"]):
            break
    write(d / "record.json", record)
    return record


def main(a):
    if not a.named:
        a.index = {mode + "/" + r["key"]: r for mode, r in availability.tasks(a.root)}
    a.output.mkdir()
    rows = [one(a, key, a.output / key) for key in a.only]
    write(a.output / "records.json", rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--fast-exit", action="store_true")
    p.add_argument("--named", action="store_true")
    p.add_argument("--only", nargs="+", required=True)
    p.add_argument("--goals", nargs="+", default=["choice", "decline", "receipt"])
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--replay-timeout", type=int, default=600)
    p.add_argument("--limit", type=int, default=1)
    main(p.parse_args())
