"""Anonymous structural comparisons only. Do not run properties or commands in the corpus."""

import re
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v563"), str(V / "v541")]
from audit541 import diff
from match563 import encode, label, load_units, need, read, score
from measure541 import roles


def cause(p, row, selectors, unit):
    if row["status"] == "rejected":
        text = (p / "compile.log").read_text(errors="replace")
        # Prefer actual error text to keywords that may occur in a filename.
        for k, v in [
            ("動的inputの型を確認できません", "dynamic_input"),
            ("No such file", "dependency_file"),
            ("外部再利用", "external_call"),
            ("matrixを生成するrun step", "matrix_no_run"),
            ("matrix生成Shell", "matrix_script"),
            ("matrixの呼出しinput", "matrix_runtime"),
            ("Shell変数の値が未定義です: GITHUB_RUN_ID", "run_id"),
            ("Shell変数の値が未定義です: GITHUB_REPOSITORY", "repository"),
            ("Shell変数の値が未定義", "shell_variable"),
        ]:
            if k in text:
                return v
        raise ValueError("new rejection type")
    m = read(p / "model.smv.map.json")
    need(all(row[k] == v for k, v in roles(m).items()), "role extraction")
    codes = set()
    for side in (0, 1):
        for jid, i, _ in selectors[side]:
            wanted = ["Upload", "Download"][side]
            fname = Path(unit["names"][side]).name
            ops = [
                (s["source"], op)
                for j in m["ir"]["jobs"]
                if j["run"] == side
                for s in j["steps"]
                if s["source"].endswith(fname + f":jobs.{jid}.steps[{i}]")
                for op in s["operations"]
            ]
            if any(o["kind"] == wanted for _, o in ops):
                continue
            unmet = [(s, o) for s, o in ops if o["kind"] == "Unsupported"]
            need(unmet, "unbound site")
            for s, op in unmet:
                action = op["action"]
                rev = action.split("@")[-1]
                diag = {x["code"] for x in m["ir"]["diagnostics"] if x["source"] == s}
                if "workspace-path" in diag:
                    codes.add("path")
                elif re.match(r"v[1-3](?:$|[.-])", rev):
                    codes.add("legacy")
                elif rev == "v4.0.0":
                    codes.add("initial_v4")
                elif (
                    action
                    == "actions/download-artifact@b4b15b8c7c6ac21ea08fcf65892d2ee8f75cf882"
                ):
                    codes.add("other_action_pin")
                else:
                    raise ValueError("unclassified site")
    return "+".join(sorted(codes)) or "represented"


def compare(source, index, w0, w1):
    corpus = read(source / "private.json")
    units = load_units(index)
    data = {}
    for arm, table in [
        ("fixed", "aggregate"),
        ("supplement", "supplement"),
        ("assumptions", "assumptions"),
    ]:
        before = read(V / f"v563/{table}.json")
        need(
            encode(before) == encode(score(source, index, w0 / "trials", arm)),
            "old records",
        )
        after = score(source, index, w1 / "trials", arm)
        x, y = [read(w / f"trials/{arm}-private.json") for w in [w0, w1]]
        data[arm] = {
            "after": after,
            "role_change": {
                k: diff(x[s], y[s])
                for k, s in [
                    ("development", slice(None, 100)),
                    ("evaluation", slice(100, None)),
                ]
            },
        }
    rows = read(w0 / "trials/fixed-private.json")
    by = {}
    for arm in ("fixed", "supplement", "assumptions"):
        compare_to = read(w1 / f"trials/{arm}-private.json")
        changes = Counter()
        for i, s in enumerate(corpus):
            if i < 100 or label(s) not in ("overlap", "disjoint"):
                continue
            prev = w0 / f"trials/fixed-{i:03d}"
            reason = cause(prev, rows[i], s, units[i])
            if reason == "represented":
                continue
            after = w1 / f"trials/{arm}-{i:03d}"
            if not after.exists() and arm == "supplement":
                after = w1 / f"trials/fixed-{i:03d}"
            now = cause(after, compare_to[i], s, units[i])
            changes["/".join([label(s), reason, now])] += 1
        need(sum(changes.values()) == 47, "47 pairs")
        by[arm] = dict(changes)
    data["remaining"] = by
    a, b = [read(w / "roots/results.json") for w in [w0, w1]]
    need(
        len(a) == 1000
        and a.keys() == b.keys()
        and all(a[n].keys() == b[n].keys() for n in a),
        "root cohort",
    )
    data["roots"] = read(w1 / "roots-result.json")
    data["root_status_changes"] = sum(
        a[n][k]["status"] != b[n][k]["status"] for n in a for k in a[n]
    )
    data["root_model_changes"] = sum(
        a[n][k].get("model") != b[n][k].get("model") for n in a for k in a[n]
    )
    return data


if __name__ == "__main__":
    data = compare(*map(Path, sys.argv[1:]))
    if (D / "comparison.json").exists():
        need((D / "comparison.json").read_bytes() == encode(data), "comparison")
    sys.stdout.buffer.write(encode(data))
