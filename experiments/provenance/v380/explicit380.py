"""Four ways to express the dependency controls. Compare actual SMV decisions."""

import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path[:0] = [
    str(Path(__file__).resolve().parents[1] / v) for v in ("v375", "v376", "v364")
]
import run375 as check
from ancestor380 import (
    HERE,
    MODE,
    TOOLS,
    classify,
    files,
    need,
    orders,
    panel,
)
from check364 import digest, dump, original, read
from reference376 import expected

FORMS = ("direct", "scoped", "extra")


def complete(k):
    mask = int(k.split("-")[0], 16)
    y = panel.inputs(k)
    lines = []
    for line in y["source.yml"].decode().splitlines(keepends=True):
        if line.startswith("    needs:"):
            continue
        lines.append(line)
        if line.startswith("  ") and not line.startswith("   "):
            dest = panel.LABELS.index(line.strip()[:-1])
            earlier = [
                n for i, n in enumerate(panel.LABELS) if mask & orders.bit(i, dest)
            ]
            if earlier:
                lines.append("    needs: [" + ", ".join(earlier) + "]\n")
    y["source.yml"] = "".join(lines).encode()
    return y


def stimuli():
    s = read((HERE / "expected.json").read_bytes())
    keys = sorted(set(s["pilot"]) | {"0004014-e-" + m for m in panel.MODES})
    need(len(keys) == 108, "trials")
    return keys


def compile_option(path, b, k, y, reference, audit):
    if not audit:
        path.mkdir()
        for n, v in y.items():
            (path / n).write_bytes(v)
        cmd = [
            b,
            "compile",
            "source.yml",
            "reader.yml",
            "--require-successful-ancestors",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ]
        subprocess.run(cmd, cwd=path, check=True, stdout=subprocess.DEVNULL, timeout=60)
    need(all((path / n).read_bytes() == v for n, v in y.items()), k)
    need(
        all(
            (path / n).read_bytes() == v
            for n, v in zip(("pair.smv", "pair.smv.map.json"), reference, strict=True)
        ),
        (k, "CLI equivalence"),
    )


def one(d, b, k, audit):
    if not audit:
        d.mkdir()
    rows = {}
    for form, y in [
        ("direct", panel.inputs(k)),
        ("scoped", files(k)),
        ("extra", complete(k)),
    ]:
        raw, mapping = original(d / form, b, y, audit)
        if form == "scoped":
            compile_option(d / "option", b, k, panel.inputs(k), (raw, mapping), audit)
        m = read(mapping)
        want = expected(k) if form == "direct" else classify(k, True)
        need(m.get(MODE, False) == (form == "scoped"), "scope recorded")
        mask = int(k.split("-")[0], 16)
        deps = (
            orders.covers(mask)
            if form != "extra"
            else [(i, j) for i in range(5) for j in range(5) if mask & orders.bit(i, j)]
        )
        for job in m["ir"]["jobs"]:
            if job["run"] == 0:
                n = panel.LABELS.index(job["id"])
                need(
                    sorted(job["needs"])
                    == sorted(panel.LABELS[i] for i, j in deps if j == n),
                    "needs",
                )
        smv, q = check.questions(k, m, raw, want, edges=deps)
        ans = check.run(d / (form + "-check"), smv, q, want, m, 43200, audit)
        need("unknown" not in ans and ans["exit"] == 0 and not ans["timeout"], k)
        rows[form] = [
            "".join(str(ans["answers"][n]) for n in sorted(want)),
            digest(raw),
            digest(mapping),
            digest(smv),
            ans["log"],
        ]
    return rows


def compare(data):
    keys = stimuli()
    need(data["tools"] == TOOLS and set(keys) == data["rows"].keys(), "trial")
    changed = 0
    boundary = []
    for k, row in data["rows"].items():
        need(set(row) == set(FORMS), "forms")
        for form, (bits, *hashes) in row.items():
            want = expected(k) if form == "direct" else classify(k, True)
            need(
                bits == "".join(str(int(want[n])) for n in sorted(want))
                and len(hashes) == 4
                and all(len(bytes.fromhex(h)) == 32 for h in hashes),
                (k, form),
            )
        direct, scope, extra = [row[t][0] for t in FORMS]
        need(scope == extra, (k, "expanded needs"))
        changed += int(direct != scope)
        idx = sorted(want).index("no_pr_artifact_boundary")
        if direct[idx] != scope[idx]:
            boundary.append(k)
    need("0004014-e-AAAAD" in boundary, "target")
    print(
        len(keys),
        "inputs",
        len(keys) * 3 * 48,
        "questions",
        changed,
        "affected",
        len(boundary),
        "boundary differences",
        boundary[:6],
        flush=True,
    )


def main(d, b, audit):
    def toolset():
        return [digest(t.read_bytes()) for t in [b, Path(shutil.which("NuSMV"))]]

    need(toolset() == TOOLS, "tools")
    if not audit:
        d.mkdir()
    keys = stimuli()
    with ThreadPoolExecutor(3) as pool:
        rows = dict(
            zip(keys, pool.map(lambda k: one(d / k, b, k, audit), keys), strict=True)
        )
    need(toolset() == TOOLS, "version")
    data = {"tools": TOOLS, "rows": rows}
    if not audit:
        dump(d / "explicit.json", data)
    need(read((d / "explicit.json").read_bytes()) == data, "storage")
    compare(data)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        compare(read((HERE / "explicit.json").read_bytes()))
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--audit" in sys.argv,
        )
