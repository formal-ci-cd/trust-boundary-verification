"""Offline checks for the three controlled cohorts. No GitHub API access."""

import argparse
import re
import sys
from pathlib import Path

from check531 import D, V, ands, cases, files, settings, specs, validate_record
from observe531 import digest, need, read_file

sys.path[:0] = [str(V / "v535"), str(V / "v537")]
import composite537 as selector
import dispatch535 as failure

ORDER = ("jobs", "steps", "inventory", "permission", "selection", "contents")


def check_row(r, tag, forced, fork, cohort):
    paired = tag != "absent"
    cfg = settings(tag, forced, paired, fork)
    if cohort == 535:
        cfg.pop("trace_pr_placement")
        cfg["runs"][0].update(event="workflow_dispatch", head_branch="main")
        cfg["runs"][1]["head_branch"] = "main"
        need(
            r["policies"] == {"check[0]": False, "check[1]": True, "collect": False},
            tag,
        )
    if cohort == 537:
        cfg = read_file(selector.D / "settings.json")
    need(r["settings"] == cfg and r["receipt_candidate"] is paired, tag)
    need(r["status"] == "completed-with-unknown-coverage" and r["diagnostics"], tag)
    need(all(re.fullmatch("[0-9a-f]{64}", r[n]) for n in ("probe", "smv")), tag)
    need(r["probe"] != r["smv"], tag)
    q = r["definitions"]
    parts = [s for s in ORDER if s != "selection" or paired]
    if tag in ("absent", "guard"):
        parts.remove("contents")
    expected = {k: True for k in parts + ["joint", "terminal"]}
    expected["other"] = tag == "parallel" or (tag == "overwrite" and not forced)
    if cohort == 531 and paired:
        need(q["fork_boundary"] == "pr_artifact_boundary", tag)
        expected["fork_boundary"] = fork and tag in ("base", "failure")
    if cohort == 537:
        expected.update(wrong_row=False, incorrect_skip=False)
    need(
        q.keys() == expected.keys()
        and all(q[k].startswith("(" + q["terminal"] + " & ") for k in parts),
        tag,
    )
    need(
        q["joint"] == ands([q[k] for k in parts])
        and q["other"] == f"({q['terminal']} & !{q['joint']})",
        tag,
    )
    v = r["verification"]
    need(
        all(
            v[k] is True
            for k in ("nonempty", "ctl_nonempty", "answers_only", "deadlock_free")
        )
        and type(v["exit_code"]) is int
        and v["exit_code"] == 0,
        tag,
    )
    need(
        r["positive"].keys() == expected.keys()
        and set(v["invariants"]) == {"AG !observed_" + k for k in expected},
        tag,
    )
    for k, value in expected.items():
        need(
            r["positive"][k] is value
            and v["invariants"]["AG !observed_" + k] is (not value),
            (tag, k),
        )
    return len(q)


def evaluate(folder=None):
    lines = [
        "series\tinput\tsender\treceiver\tdownloads\tjoint\tother\tfork_boundary_model\tcodeql_default\tcodeql_extended\tzizmor"
    ]
    alerts = read_file(V / "v533/fixed-records.json")["records"]
    tools = set()
    total = 0
    count = 0
    for cohort, module in [(531, None), (535, failure), (537, selector)]:
        d = V / f"v{cohort}"
        fixed = read_file(d / "records.json")
        raw = (d / "observed.json").read_bytes()
        obs = read_file(d / "observed.json")
        need(digest(raw) == fixed["observations_sha"], cohort)
        if folder:
            replay = read_file(folder / str(cohort) / "records.json")
            for k in ("compiler", "solver"):
                if replay[k] != fixed[k]:
                    print("Different executable", k, replay[k])
            need(
                {k: v for k, v in replay.items() if k not in ("compiler", "solver")}
                == {k: v for k, v in fixed.items() if k not in ("compiler", "solver")},
                cohort,
            )
        tools.add((fixed["compiler"], fixed["solver"]))
        rows = fixed["rows"]
        if cohort == 531:
            need(
                obs["same_repository"] is True
                and files()
                == {p.name: p.read_bytes() for p in (d / "workflows").glob("*.yml")},
                cohort,
            )
            need(
                obs["definitions"] == {k: digest(v) for k, v in files().items()}, cohort
            )
            obs = obs["pairs"]
            need(set(obs) == set(alerts) == {k for k, *_ in cases()}, cohort)
            checks = {f"{k}-{int(f)}-{int(e)}": (k, f, e) for k, f, e in specs()}
            for tag, o in obs.items():
                validate_record(tag, o)
        else:
            need(
                fixed["definitions"]
                == {k: digest(v) for k, v in module.inputs().items()},
                cohort,
            )
            need(set(obs) == set(module.TAGS), cohort)
            checks = {k: (k, False, False) for k in obs}
            if cohort == 535:
                failure.validate(obs)
            else:
                for tag, name in zip(module.TAGS, ["chosen", "default"], strict=True):
                    o = obs[tag]
                    need(
                        o["source"] == o["receiver"] == "success"
                        and o["linked_by_run_id"]
                        and o["markers"]
                        == {"extra": "NOTE-Z", "note-" + name: "NOTE-Y"}
                        and o["downloads"]
                        == {
                            "extra": f"build_{name}@1",
                            "note-" + name: f"build_{name}@3",
                        },
                        tag,
                    )
        need(rows.keys() == checks.keys(), cohort)
        for k, (tag, forced, fork) in checks.items():
            total += check_row(rows[k], tag, forced, fork, cohort)
        for tag, o in sorted(obs.items()):
            count += len(o["downloads"])
            b = rows[tag + "-0-0" if cohort == 531 else tag]["positive"]
            ext = (
                rows.get(tag + "-0-1", {})
                .get("positive", {})
                .get("fork_boundary", "no-candidate" if cohort == 531 else "n/a")
            )
            static = (
                [len(alerts[tag]["alerts"][k]) for k in ["default", "broad", "zizmor"]]
                if cohort == 531
                else ["n/a"] * 3
            )
            lines.append(
                "\t".join(
                    map(
                        str,
                        [
                            cohort,
                            tag,
                            o["source"],
                            o["receiver"],
                            len(o["downloads"]),
                            b["joint"],
                            b["other"],
                            ext,
                            *static,
                        ],
                    )
                )
            )
    need((len(tools), len(lines), count, total) == (1, 16, 20, 305), "population")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--table", action="store_true")
    args = parser.parse_args()
    t = evaluate(args.compare)
    if args.table:
        print(t, end="")
    else:
        need(t == (D / "pairs.tsv").read_text(), "table")
        print(
            "15 same-repository observations, 20 downloads, 31 settings / 305 properties. Fork: model only."
        )
