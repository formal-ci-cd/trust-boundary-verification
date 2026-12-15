"""Additional operation contrasts. Generate inert YAML, run the model and offline analyzers."""

import json
import shutil
import sys
from collections import Counter
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stage4" / "holdout"))
from compare import locations
from levels import MEDIA, RIGHTS, VALUES, execute, save, sha
from relay import compile_pair, decode, queries
from relay_inputs import create
from tools_comparison import checked_run, zizmor

MODES = ("flat", "inverse", "clear")


def prepare(root):
    root.mkdir()
    for d in ("cases", "tools/codeql", "tools/zizmor", "tools/inputs"):
        (root / d).mkdir(parents=True)
    records = {}
    unique = {}
    for medium, mode, value, right in product(MEDIA, MODES, VALUES, RIGHTS):
        name = "-".join((medium, mode, value, right))
        d = root / "cases" / name
        create(d, medium, "recreate" if mode == "clear" else "direct", "argument", value, right)
        file = d / ("1.yml" if medium == "artifact" else "0.yml")
        text = file.read_text()
        key = '          echo "$v" > operation.txt\n'
        if text.count(key) != 1:
            raise ValueError("source drift")
        if mode != "clear":
            result = "blue" if mode == "inverse" else "amber"
            text = text.replace(
                key,
                f'''          if [ "$v" = "amber" ]; then
            echo "{result}" > operation.txt
          else
            echo "amber" > operation.txt
          fi
''',
            )
            file.write_text(text)
        files = sorted(d.glob("*.yml"))
        item = dict(
            params=[medium, mode, value, right],
            inputs={f.name: sha(f) for f in sorted(d.iterdir())},
        )
        if right == "write":
            key = tuple((f.name, sha(f)) for f in files)
            item["static"] = unique.setdefault(key, name)
            if item["static"] == name:
                dest = root / "tools/inputs" / name / ".github/workflows"
                dest.mkdir(parents=True)
                for f in files:
                    shutil.copyfile(f, dest / f.name)
        records[name] = item
    save(root / "index.json", records)
    print(len(records), len(unique), sha(root / "index.json"))


def measure(root, binary, out):
    out.mkdir()
    rows = {}
    for name, row in json.loads((root / "index.json").read_text()).items():
        d = out / name
        d.mkdir()
        for f, h in row["inputs"].items():
            source = root / "cases" / name / f
            if sha(source) != h:
                raise ValueError("input drift")
            shutil.copyfile(source, d / f)
        m = compile_pair(d, binary, binary)
        q = queries(m)
        save(d / "queries.json", q)
        a = execute(d, q, shutil.which("NuSMV"))
        obs = decode(a)
        _, mode, value, right = row["params"]
        expected = {
            "value": "amber" if mode == "clear" else value,
            "arg": "blue" if mode == "inverse" and value == "amber" else "amber",
            "trace": mode != "clear",
            "snapshot": mode != "clear",
            "affected": mode != "clear",
            "called": True,
            "permitted": right == "write",
            "use": right == "write" and mode != "clear",
        }
        errors = [k for k, x in expected.items() if obs[k] != x]
        rows[name] = dict(
            answers=a,
            observed=obs,
            differences=errors,
            smv=sha(d / "model.smv"),
            query=sha(d / "queries.json"),
            log=sha(d / "probe.out"),
        )
    save(out / "results.json", rows)
    print("differences", Counter(k for row in rows.values() for k in row["differences"]))


def compare(root):
    t = root / "tools"
    rows = {}
    for name, row in json.loads((root / "index.json").read_text()).items():
        if not row.get("static"):
            continue
        case = row["static"]
        files = sorted((t / "inputs" / case / ".github/workflows").glob("*.yml"))
        if {f.name: sha(f) for f in files} != {
            k: h for k, h in row["inputs"].items() if k.endswith(".yml")
        }:
            raise ValueError("wrong YAML")
        rows[name] = {}
        for suite in ("default", "broad", "zizmor"):
            result = checked_run(t, case, files, suite)
            alerts = []
            for x in result["results"]:
                spans = sorted(locations(x, result.get("artifacts", [])))
                if not spans or x.get("kind", "fail") != "fail":
                    raise ValueError("wrong alert type")
                alerts.append([x["ruleId"], spans])
            rows[name][suite] = sorted(alerts)
    if len(rows) != 12:
        raise ValueError("missing analyzer samples")
    return rows


if __name__ == "__main__":
    mode = sys.argv[1]
    root = Path(sys.argv[2]).resolve()
    if mode == "prepare":
        prepare(root)
    elif mode == "zizmor":
        zizmor(root / "tools")
    elif mode == "measure":
        measure(root, *[Path(x).resolve() for x in sys.argv[3:]])
    elif mode == "compare":
        save(root / "comparison.json", compare(root))
    else:
        raise ValueError("unknown option")
