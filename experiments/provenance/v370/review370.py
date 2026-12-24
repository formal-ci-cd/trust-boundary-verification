"""Run the small background/foreground review on generated text only."""

import json
import re
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v348"))
from review348 import SOLVER, check, digest, encode, one

BIN = "b1d9a25214054869274157f1d74c88dd7b7cda70c9ef266b852ad709b2a72281"
MODES = ("implicit", "all", "reverse")


def status(i, kind):
    return f"outcome_j0_s{i} = v{kind.encode().hex()}"


def upload(i, name, soft=False, bg=True, path="note0.txt", policy="warn"):
    lines = [f"      - id: sub{i}", "        uses: actions/upload-artifact@v4"]
    if bg:
        lines.append("        background: true")
    lines.extend(
        [
            f"        continue-on-error: {str(soft).lower()}",
            "        with:",
            f"          name: {name}",
            f"          path: {path}",
            f"          if-no-files-found: {policy}",
        ]
    )
    return "\n".join(lines) + "\n"


def wait(mode, n):
    if mode == "implicit":
        return ""
    if mode == "all":
        return "      - wait-all:\n"
    if mode == "reverse":
        ids = [f"sub{i}" for i in range(n, 0, -1) if i != 2]
        return "      - wait: [" + ", ".join(ids) + "]\n"
    raise ValueError(mode)


def cases():
    sys.path.insert(0, str(HERE.parent / "v347"))
    from reference347 import inputs

    base = inputs("RR-00-01")
    start = base["source.yml"].decode().split("      - parallel:\n")[0]
    data = {}

    def add(k, steps, qs, opts=None):
        cfg = json.loads(base["settings.json"])
        cfg["trace_upload_presence"] = True
        cfg.update(opts or {})
        obs = {"no_restore": "boundary_outcome_end & !pr_object_restored", **qs}
        check(k not in data, k)
        data[k] = {
            "source.yml": start + steps,
            "reader.yml": base["reader.yml"].decode(),
            "settings.json": encode(cfg).decode(),
            "questions": obs,
        }

    for old, front, mode in product((False, True), (False, True), MODES):
        steps = (
            upload(1, "helper", old)
            + upload(2, "helper", front, False)
            + upload(3, "report")
            + wait(mode, 3)
        )
        q = {
            "old_then_skip": f"object_0 & {status(3, 'skipped')} & boundary_outcome_end & !pr_object_restored",
            "old_then_save": "object_0 & object_2 & pr_object_restored",
            "front_then_save": "object_1 & object_2 & pr_object_restored",
            "early_effect": f"{status(2, 'pending')} & (object_2 | upload_j0_s3_available)",
            "raw_failure_before_late": f"{status(2, 'failure')} & {status(3, 'pending')} & !had_failure_j0",
            "writer_without_report": "pr_artifact_boundary & !object_2",
            "sender_failure_without_report": "pc_j0 = failed & !object_2 & boundary_outcome_end",
            "both_helpers": "object_0 & object_1",
        }
        add(f"race-{int(old)}{int(front)}-{mode}", steps, q)

    def block(soft, missing=False):
        return (
            upload(1, "report")
            + upload(2, "block", soft, False, "missing.txt", "error")
            + upload(3, "later", path="missing.txt" if missing else "note0.txt")
            + upload(4, "last")
        )

    def site(i):
        return {"assume_upload_input_at": [f"source.yml:jobs.publish.steps[{i}]"]}

    for soft in (False, True):
        label = "soft" if soft else "hard"
        q = {
            "pending_first": f"{status(1, 'pending')} & {status(2, 'failure')} & upload_j0_s1_available",
            "unpropagated_failure": f"{status(2, 'failure')} & !had_failure_j0",
            "preempt": f"{status(2, 'pending')} & (upload_j0_s3_available | upload_j0_s4_available | object_2 | object_3)",
            "late_ready": "upload_j0_s4_available",
            "late_attempted": "upload_j0_s3_attempted | upload_j0_s4_attempted",
            "late_saved": "object_2 | object_3",
            "both_skipped": f"{status(3, 'skipped')} & {status(4, 'skipped')} & object_0 & boundary_outcome_end",
            "reverse_skip": f"{status(3, 'pending')} & {status(4, 'skipped')}",
            "forward_skip": f"{status(4, 'pending')} & {status(3, 'skipped')}",
        }
        for mode in MODES:
            add(f"late-{label}-{mode}", block(soft) + wait(mode, 4), q)
        for flag in ("free", "late", "front"):
            opts = {"free": {}, "late": site(3), "front": site(2)}[flag]
            add(
                f"assume-{label}-{flag}",
                block(soft, True) + wait("all", 4),
                {
                    **q,
                    "late_empty": "upload_j0_s3_empty",
                    "missing_late_attempted": "upload_j0_s3_attempted",
                    "last_saved": "object_3",
                },
                opts,
            )

        # Output visibility is tested after synchronization. The latch inside
        # the group is not evidence that another action already read it.
        suffix = """      - if: always()
        uses: actions/download-artifact@v8
        with:
          artifact-ids: ${{ steps.sub1.outputs.artifact-id }},${{ steps.sub3.outputs.artifact-id }}
          path: local
          digest-mismatch: warn
      - if: always() && steps.sub3.outcome == 'skipped'
        run: echo ok
"""
        idq = {
            "issued_before_join": "pc_j0 = s1 & artifact_id_issued_j0_s1",
            "not_issued_after_join": "pc_j0 = s5 & !artifact_id_issued_j0_s1",
            "late_id": "artifact_id_issued_j0_s3",
            "wrong_late_id": "artifact_id_issued_j0_s3 & !object_2",
            "read_after_wait": status(5, "success"),
            "skipped_seen": status(6, "success"),
            "skipped_not_seen": status(6, "skipped"),
        }
        for mode in ("all", "reverse"):
            add(f"ids-{label}-{mode}", block(soft) + wait(mode, 4) + suffix, idq)
    # After wait, the fifth IR operation is at source position six.
    tail = (
        block(True) + wait("all", 4) + upload(5, "tail", bg=False, path="missing.txt")
    )
    for mode, opts in (("actual", site(6)), ("compressed", site(5)), ("free", {})):
        add("tail-" + mode, tail, {"at_tail": "pc_j0 = s5 & upload_j0_s5_empty"}, opts)

    base_group = block(False) + wait("reverse", 4)
    ids = "[sub4, sub3, sub1]"
    invalid = {
        "partial": base_group.replace(ids, "[sub1, sub3]"),
        "with-foreground": base_group.replace(ids, "[sub4, sub3, sub2, sub1]"),
        "repeated": base_group.replace(ids, "[sub4, sub4, sub1]"),
        "wrong-case": base_group.replace(ids, "[sub4, sub3, SUB1]"),
        "dynamic": base_group.replace(
            "name: block", "name: ${{ steps.sub1.outputs.artifact-id }}"
        ),
        "condition": base_group.replace(
            "      - id: sub2", "      - id: sub2\n        if: always()"
        ),
        "overwrite": base_group.replace(
            "name: block", "name: block\n          overwrite: true"
        ),
        "unresolved": base_group.replace("artifact@v4", "artifact@unknown", 1),
        "other": base_group.replace(
            "      - id: sub2", "      - run: echo ok\n      - id: sub2"
        ),
        "repeat-id-after": base_group + "      - id: SUB1\n        run: echo ok\n",
    }
    for name, steps in invalid.items():
        add("reject-" + name, steps, {})
    return data


def main():
    if len(sys.argv) == 1:
        sys.stdout.buffer.write(encode(cases()))
        return
    b, solver, root = (Path(p).resolve() for p in sys.argv[1:])
    inp = json.load(sys.stdin)
    check(
        digest(b.read_bytes()) == BIN and digest(solver.read_bytes()) == SOLVER, "tools"
    )
    root.mkdir()
    rows = {}
    for k, case in sorted(inp.items()):
        check(re.fullmatch("[a-z0-9-]+", k), k)
        path = root / k
        rec = one(path, case, b, solver)
        if not rec["code"]:
            m = json.loads((path / "pair.smv.map.json").read_bytes())
            job = m["ir"]["jobs"][0]
            rec["origin"] = [x["source"].split(".steps")[-1] for x in job["steps"]]
            rec["group"] = job["steps"][1].get("parallel")
        rows[k] = rec
        print(
            k, rec["code"], rec.get("diagnostics", rec.get("reason")), file=sys.stderr
        )
    check(
        digest(b.read_bytes()) == BIN and digest(solver.read_bytes()) == SOLVER, "tools"
    )
    print(
        json.dumps(
            {"bin": BIN, "solver": SOLVER, "rows": rows}, sort_keys=True, indent=2
        )
    )


if __name__ == "__main__":
    main()
