"""Self-contained offline example. Compile the same YAML twice, changing only overwrite timing."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

D = Path(__file__).resolve().parent
Q = "no_delivery_object_0_saved_entry_exact_gain"


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def check(summaries):
    base, split = summaries
    need(base["legacy"] == split["legacy"] and len(base["legacy"]) == 43, "baseline")
    need(base["primary_reachable"] is split["primary_reachable"] is True, "boundary")
    need(
        base["saved"] == [["gain", "missing"]]
        and split["saved"] == [["gain"], ["gain", "missing"]],
        "sets at save",
    )
    need(base["sent"] == split["sent"] == [["gain"]], "sent")
    need(not base["exact_gain"] and split["exact_gain"], "the new formula")
    return summaries


def measure(b, d, split):
    d.mkdir()

    def invoke(args, name):
        with (
            (d / (name + ".stdout")).open("xb") as out,
            (d / (name + ".stderr")).open("xb") as err,
        ):
            subprocess.run([b, *args], cwd=d, stdout=out, stderr=err, check=True)

    invoke(
        [
            "compile",
            D / "source.yml",
            D / "reader.yml",
            "--scenario",
            D / "settings.json",
            "--exact-receipt-outcomes",
            "--compare-initial-outcomes",
            *(["--split-artifact-overwrite"] if split else []),
            "--output",
            "pair.smv",
        ],
        "build",
    )
    m = json.loads((d / "pair.smv.map.json").read_bytes())
    need(
        [(o["name"], o["job"], o["step"]) for o in m["objects"]]
        == [("report", 0, 1), ("report", 1, 1)],
        "generations",
    )
    props = m["properties"]
    for run, flags in [("all", ["--answers-only"]), ("selected", ["--property", Q])]:
        invoke(
            [
                "verify",
                "pair.smv",
                "--job-order",
                "--monolithic",
                "--timeout",
                "180",
                "--log",
                run + ".log",
                *flags,
            ],
            run,
        )

    def load(name):
        r = json.loads((d / (name + ".stdout")).read_bytes())
        need(
            r["status"]
            in ("completed-within-finite-model", "completed-with-unknown-coverage")
            and r["ctl_initial_states_nonempty"]
            is r["initial_states_nonempty"]
            is True,
            name,
        )
        return r

    report = load("all")
    selected = load("selected")
    raw = {v["expression"]: v["value"] for v in report["properties"]}
    need(
        len(raw) == len(report["properties"]) == len(props)
        and report["answers_only"]
        and not report["witnesses"],
        "answers",
    )
    reached = {name: not raw[expr] for name, expr in props.items()}
    need(
        selected["selected_properties"] == {Q: props[Q]}
        and selected["properties"]
        == [{"expression": props[Q], "value": not reached[Q]}]
        and len(selected["witnesses"]) == int(reached[Q]),
        "traced",
    )
    legacy = {
        k: v
        for k, v in reached.items()
        if (k.startswith("no_delivery_") and "_entry_exact_" not in k)
        or k
        in (
            "no_pr_artifact_boundary",
            "no_pr_object_restored",
            "no_pr_object_restored_contents_write",
        )
    }
    data = report["deliveries"]["object_0"]
    return {
        "split": split,
        "status": report["status"],
        "model": hashlib.sha256((d / "pair.smv").read_bytes()).hexdigest(),
        "legacy": legacy,
        "primary_reachable": reached["no_pr_artifact_boundary"],
        "exact_gain": reached[Q],
        **{p: data[p]["from_entry"]["exact_endings"] for p in ("saved", "sent")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    data = check(
        [
            measure(args.binary.resolve(), args.output / mode, mode == "split")
            for mode in ("atomic", "split")
        ]
    )
    with (args.output / "summary.json").open("x") as out:
        json.dump(data, out, indent=2, sort_keys=True)
    for row in data:
        print(
            "分離" if row["split"] else "一括",
            row["status"],
            "保存直後",
            row["saved"],
            "送信終了直後",
            row["sent"],
        )
    print(
        "従来43問は全て一致．権限差ありの復元だけが残る保存直後の状態は分離でのみ到達．"
    )


if __name__ == "__main__":
    main()
