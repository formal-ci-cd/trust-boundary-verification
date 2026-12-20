"""Check the unit of analysis in the archived experiment. No target selection or new reachability tests."""

from collections import Counter
from pathlib import Path
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v77"))
from receipt77 import digest, read, emit, require, cases
from supplement import merge


def main(root, previous, output):
    frozen = read(V / "v77/summary.json")
    stages = ["sat", "backward", "induction", "short", "free", "retry"]
    for name in stages + ["cohort"]:
        require(digest(previous / (name + ".json")) == frozen["evidence"][name], name)
    groups, work = cases(root)
    require(groups == read(previous / "cohort.json"), "cohort")
    ans = merge(previous, work, stages)
    totals = {}
    for mode, cohort in groups.items():
        runs = Counter()
        receipts = Counter(
            dict.fromkeys(
                ["same_job", "same_run_other_job", "other_run", "inventory"], 0
            )
        )
        shapes = Counter()
        questions = Counter()
        data = read(root / mode / "results.json")
        for key, arms in data["rows"].items():
            arm = (
                "composite"
                if arms.get("composite", {}).get("status") == "flat"
                else "plain"
            )
            trial = arms[arm]
            if trial["status"] != "flat":
                continue
            path = root / mode / key / arm / "model.smv.map.json"
            require(digest(path) == trial["mapping"], "archive")
            m = read(path)
            jobs = m["ir"]["jobs"]
            flows = m["ir"]["workflows"]
            runs[str(len(flows))] += 1
            binding = {job: i for i, w in enumerate(flows) for job in w["jobs"]}
            require(
                len(binding) == len(jobs)
                and all(binding[i] == j["run"] for i, j in enumerate(jobs)),
                "job owner",
            )
            refs = m.get("object_receipts", [])
            require(bool(refs) == (key in cohort), "membership")
            if not refs:
                continue
            owners = {obj["id"]: obj.get("job") for obj in m["objects"]}
            shape = set()
            for r in refs:
                a, b = owners[r["object"]], r["job"]
                if a is None:
                    label = "inventory"
                elif a == b:
                    label = "same_job"
                elif binding[a] == binding[b]:
                    label = "same_run_other_job"
                else:
                    label = "other_run"
                receipts[label] += 1
                shape.add(label)
            typ = "+".join(sorted(shape))
            shapes[typ] += 1
            # The old answer is existential over a whole input, never a per-receipt label.
            questions[typ + "/" + ans[cohort[key]["alias"]]["receipt"]] += 1
        ref = frozen["modes"][mode]
        require(
            sum(runs.values()) == 971
            and sum(shapes.values()) == ref["inputs"]
            and sum(receipts.values()) == ref["objects"],
            "counts",
        )
        for status in ("reach", "unreachable", "unknown"):
            require(
                sum(v for k, v in questions.items() if k.endswith("/" + status))
                == ref["final"].get("receipt/" + status, 0),
                "answers",
            )
        totals[mode] = dict(
            runs_per_input=dict(runs),
            candidates=dict(receipts),
            shapes=dict(shapes),
            input_answers=dict(questions),
        )
        print(mode, totals[mode])
    emit(output, totals)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
