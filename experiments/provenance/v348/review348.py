"""Compile only locally generated workflow pairs. No Action or workflow execution."""

import json
import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

BIN = "00c5e86460ad649a30771ee4b901859670103d38a1dfcfdb9f262c9b85ea450a"
SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"


def check(ok, key):
    if not ok:
        raise ValueError(key)


def digest(blob):
    return sha256(blob).hexdigest()


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def setup():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v347"))
    from reference347 import inputs

    a = inputs("RR-00-01")
    collision = a["source.yml"].decode()
    distinct = collision.replace("name: report", "name: helper", 1)
    before, children = collision.split("      - parallel:\n")
    seq = before + "".join(line[4:] for line in children.splitlines(keepends=True))
    absent = """      - uses: actions/upload-artifact@v4
        with: {name: absent, path: missing.txt, if-no-files-found: error}
"""
    result = {}

    def add(key, source, extra=None, config=None, rights="01"):
        cfg = json.loads(a["settings.json"])
        cfg.update(config or {})
        result[key] = {
            "source.yml": source,
            "reader.yml": inputs(f"RR-00-{rights}")["reader.yml"].decode(),
            "settings.json": encode(cfg).decode(),
            "questions": extra or {},
        }

    for label, src in (
        ("parallel", collision),
        ("sequential", seq),
        ("tail", distinct + absent),
        ("plain", seq.replace("name: report", "name: helper", 1) + absent),
    ):
        for soft in ("absent", "false", "true"):
            s = (
                src
                if soft == "absent"
                else src.replace(
                    "  publish:\n", f"  publish:\n    continue-on-error: {soft}\n"
                )
            )
            for r in ("01", "10"):
                add(f"{label}-{soft}-{r}", s, rights=r)
    add(
        "step-true",
        collision.replace("continue-on-error: false", "continue-on-error: true"),
    )
    add("no-conflict", distinct)
    # Child id used only after the join, with both child failures tolerated.
    named = collision.replace("continue-on-error: false", "continue-on-error: true")
    named = named.replace(
        "            continue-on-error",
        "            id: first\n            continue-on-error",
        1,
    )
    failed = "outcome_j0_s1 = v6661696c757265"
    for attr in ("outcome", "conclusion"):
        guard = absent.replace(
            "- uses:", f"- if: steps.first.{attr} == 'failure'\n        uses:"
        )
        add(
            "after-" + attr,
            named + guard,
            {
                "lost_and_failed": f"pc_j0 = failed & {failed}",
                "won_and_failed": f"pc_j0 = failed & !({failed})",
            },
        )
    add(
        "after-id",
        named
        + """      - uses: actions/download-artifact@v4
        with:
          artifact-ids: ${{ steps.first.outputs.artifact-id }}
          path: back
""",
    )
    add(
        "after-id-v8",
        result["after-id"]["source.yml"].replace(
            "actions/download-artifact@v4", "actions/download-artifact@v8"
        ),
        {
            "issued_winner": "pc_j0 = done & object_0 & artifact_id_issued_j0_s1",
            "unissued_loser": "pc_j0 = done & object_1 & !artifact_id_issued_j0_s1",
            "wrong_issue": "(object_1 & artifact_id_issued_j0_s1) | (object_0 & !artifact_id_issued_j0_s1)",
        },
    )
    add(
        "after-id-v8-warn",
        result["after-id-v8"]["source.yml"].replace(
            "          path: back",
            "          path: back\n          digest-mismatch: warn",
        ),
        result["after-id-v8"]["questions"],
    )
    add(
        "before-id",
        named.replace(
            "name: report\n              path: note1.txt",
            "name: ${{ steps.first.outputs.artifact-id }}\n              path: note1.txt",
        ),
    )
    dup = named.replace("path: note1.txt", "path: note1.txt\n            id: first")
    add("duplicate-id", dup)
    add(
        "duplicate-read",
        dup
        + absent.replace(
            "- uses:", "- if: steps.first.outcome == 'failure'\n        uses:"
        ),
    )
    more = (
        distinct.split("      - parallel:\n")[1]
        .replace("name: helper", "name: extra")
        .replace("name: report", "name: next")
    )
    add(
        "two-groups",
        distinct + "      - parallel:\n" + more,
        {
            "out_of_order": "(object_2 | object_3) & !(object_0 & object_1)",
            "all_saved": "object_0 & object_1 & object_2 & object_3",
        },
    )
    add(
        "two-groups-skipped",
        collision + "      - parallel:\n" + more,
        {"late": "object_2 | object_3"},
    )
    add(
        "sequential-prefix",
        distinct.replace(
            "      - parallel:\n",
            """      - uses: actions/upload-artifact@v4
        with: {name: report, path: note0.txt}
      - parallel:
""",
        ),
        {"wrong_winner": "object_2", "joined": "object_0 & object_1 & pc_j0 = failed"},
    )
    add(
        "cache-post",
        distinct.replace(
            "      - parallel:\n",
            """      - uses: actions/cache@v4
        with: {key: trial, path: note0.txt}
      - parallel:
""",
        ),
        {"at_post": "pc_j0 = post0", "cache_saved": "pc_j0 = done & object_0"},
    )
    add(
        "redeploy",
        distinct
        + """      - uses: actions/upload-artifact@v4
        with: {name: report, path: note0.txt, overwrite: true}
""",
        {
            "both": "object_1 & object_2",
            "new": "object_2",
            "old": "object_1 & pc_j0 = done",
        },
        {"split_artifact_overwrite": True, "assume_overwrite_delete": True},
    )
    add(
        "single-child",
        before + "      - parallel:\n" + children.rsplit("          - uses: ", 1)[0],
    )
    # Missing sibling. Its pending contract constrains the selected child,
    # not the independent child. Without progress the reader cannot run.
    missing = collision.replace(
        "name: report\n              path: note1.txt",
        "name: helper\n              path: missing.txt",
    )
    for key, opts in (
        ("none", {}),
        ("present", {"assume_upload_present": True}),
        (
            "child",
            {
                "assume_upload_input_at": [
                    "source.yml:jobs.publish.steps[1].parallel[1]"
                ]
            },
        ),
        ("wrong", {"assume_upload_input_at": ["source.yml:jobs.publish.steps[2]"]}),
    ):
        add(
            f"assume-{key}",
            missing,
            {
                "half": "object_0 & outcome_j0_s2 = v70656e64696e67",
                "other_saved": "object_1",
            },
            opts,
        )
    for key, s, opts in (
        ("unknown-action", distinct.replace("@v4", "@unknown", 1), {}),
        (
            "overwrite",
            distinct.replace(
                "name: helper", "name: helper\n              overwrite: true"
            ),
            {},
        ),
        (
            "child-if",
            distinct.replace(
                "continue-on-error:", "if: always()\n            continue-on-error:", 1
            ),
            {},
        ),
        (
            "wrapper-if",
            distinct.replace("- parallel:", "- if: true\n        parallel:"),
            {},
        ),
        (
            "background",
            distinct + "      - run: echo ok\n        background: true\n",
            {},
        ),
        ("cancel", distinct, {"disable_cancel_input": False}),
        ("generations", distinct, {"trace_pr_placement": "generations"}),
        (
            "matrix",
            distinct.replace(
                "  publish:\n",
                "  publish:\n    strategy:\n      fail-fast: true\n      matrix:\n        x: [one, two]\n",
            ),
            {},
        ),
    ):
        add("reject-" + key, s, config=opts)
    for kind, source in (("parallel", collision), ("sequential", seq)):
        padding = "              " if kind == "parallel" else "          "
        base = source.replace(
            "continue-on-error: false", "continue-on-error: true"
        ).replace(
            "name: report\n" + padding + "path: note1.txt",
            "name: helper\n"
            + padding
            + "path: missing.txt\n"
            + padding
            + "if-no-files-found: error",
        )
        for name in ("marker", "index2"):
            mid = f"""      - id: {name}
        run: echo sample > tail.txt
"""
            for status in ("failure", "success"):
                tail = absent.replace(
                    "- uses:",
                    f"- if: steps.{name}.outcome == '{status}'\n        uses:",
                )
                add(
                    f"alias-{kind}-{name}-{status}",
                    base + mid + tail,
                    {
                        "same_prefix": "pc_j0 = s4 & outcome_j0_s2 = v6661696c757265 & outcome_j0_s3 = v73756363657373"
                    },
                )
            emit = f"""      - id: {name}
        run: echo 'chosen=report' >> "$GITHUB_OUTPUT"
"""
            guard = absent.replace(
                "- uses:",
                f"- if: steps.{name}.outputs.chosen == 'report'\n        uses:",
            )
            add(f"out-{kind}-{name}-guard", base + emit + guard)
            selector = f"""      - uses: actions/upload-artifact@v4
        with:
          name: ${{{{ steps.{name}.outputs.chosen }}}}
          path: note0.txt
"""
            add(
                f"out-{kind}-{name}-selector",
                base.replace("name: report", "name: aux") + emit + selector,
            )
            add(
                f"out-{kind}-{name}-cache",
                base
                + f"""      - id: {name}
        uses: actions/cache@v4
        with: {{key: trial, path: note0.txt}}
"""
                + absent.replace(
                    "- uses:",
                    f"- if: steps.{name}.outputs.cache-hit == 'true'\n        uses:",
                ),
            )
    return result


def queries(m, extra):
    jobs = m["ir"]["jobs"]
    check(jobs[0]["id"] == "publish", "job")
    q = {
        "writer": "pr_artifact_boundary",
        "saved": "pr_object_available",
        "restored": "pr_object_restored",
        "done": "pc_j0 = done",
        "failed": "pc_j0 = failed",
        "ended": "boundary_outcome_end",
        **extra,
    }
    for name in ("success", "failure"):
        rs = [
            t["received"] + "_pr_restored"
            for t in m["object_receipts"]
            if jobs[t["job"]]["id"] == "on" + name
        ]
        check(rs, "missing reader")
        q["to_" + name] = " | ".join(rs)
    return q


def extract(out, names):
    check(
        "No deadlock state exists" in out
        and not re.search(r"\b(error|undefined|aborting|fatal)\b", out, re.IGNORECASE),
        out[-500:],
    )
    got = {}
    labels = {"FALSE": "initial", **{f"AG !v348_{k}": k for k in names}}
    for line in out.splitlines():
        if line.startswith("-- specification "):
            spec, _, truth = line[17:].strip().rpartition(" is ")
            key = labels[spec.strip()]
            check(key not in got and truth in ("true", "false"), line)
            got[key] = int(truth == "false")
    check(got.keys() == set(labels.values()) and got.pop("initial"), str(got))
    return got


def execute(d, cmd, name):
    p = subprocess.run(
        cmd,
        check=False,
        cwd=d,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=100,
    )
    (d / name).write_bytes(p.stdout)
    return p.returncode, p.stdout


def guard_sources(core):
    # A job-wide scheduler predicate mentions all positions on one line.
    # Only record tests bound to transitions initiated by the last step.
    guards = [
        line for line in core.decode().splitlines() if "actor = 1 & pc_j0 = s4" in line
    ]
    return sorted(set(re.findall(r"outcome_j0_s[23]\b", "\n".join(guards))))


def one(path, case, b, s):
    path.mkdir()
    for key in ("source.yml", "reader.yml", "settings.json"):
        (path / key).write_text(case[key])
    code, out = execute(
        path,
        [
            b,
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        "compile.log",
    )
    result = {"input": digest(encode(case)), "code": code}
    if code:
        result["reason"] = out.decode().strip()[:480]
        return result
    raw = (path / "pair.smv").read_bytes()
    meta = (path / "pair.smv.map.json").read_bytes()
    m = json.loads(meta)
    q = queries(m, case["questions"])
    core, sep, tail = raw.partition(b"CTLSPEC NAME ")
    check(sep and all(a.startswith(sep) for a in (sep + tail).splitlines()), path.name)
    if path.name.startswith("alias-"):
        result["s4_guard_sources"] = guard_sources(core)
    body = (
        "DEFINE\n"
        + "".join(f"  v348_{k} := ({v});\n" for k, v in q.items())
        + "CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC AG !v348_{k};\n" for k in q)
    )
    probe = core + body.encode()
    (path / "probe.smv").write_bytes(probe)
    status, log = execute(path, [s, "-ctt", "-dcx", "probe.smv"], "solver.log")
    check(status == 0, (path.name, status))
    result.update(
        {
            "model": digest(raw),
            "map": digest(meta),
            "probe": digest(probe),
            "log": digest(log),
            "diagnostics": [r["code"] for r in m["ir"]["diagnostics"]],
            "answers": extract(log.decode(), q),
        }
    )
    return result


def main():
    if len(sys.argv) == 1:
        print(encode(setup()).decode(), end="")
        return
    b, s, root = (Path(p).resolve() for p in sys.argv[1:])
    cases = json.load(sys.stdin)
    check(digest(b.read_bytes()) == BIN and digest(s.read_bytes()) == SOLVER, "tools")
    root.mkdir()
    rows = {}
    for key, case in sorted(cases.items()):
        check(re.fullmatch("[a-z0-9-]+", key), key)
        rows[key] = one(root / key, case, b, s)
        r = rows[key]
        print(key, r.get("answers", r.get("reason")), file=sys.stderr, flush=True)
    check(digest(b.read_bytes()) == BIN and digest(s.read_bytes()) == SOLVER, "tools")
    print(
        json.dumps(
            {"bin": BIN, "solver": SOLVER, "rows": rows}, sort_keys=True, indent=2
        )
    )


if __name__ == "__main__":
    main()
