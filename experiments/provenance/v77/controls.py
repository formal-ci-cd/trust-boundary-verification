"""Controlled synthetic tests of absent vs explicit reads. No original OSS code is used."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import sys
from receipt77 import check_solver, V, solve, emit, require, digest, read, h
from sites import compile_model, links


def design():
    plan = {}
    for medium in ["artifact", "cache"]:
        source = "name-concrete" if medium == "artifact" else "cache-concrete"
        p = V / "v75/examples" / (source + ".yml")
        require(
            digest(p) == read(V / "v75/examples/index.json")[source]["source"],
            "template",
        )
        base = p.read_text().replace("other/blue", "store/blue")
        path = "result/item.txt" if medium == "artifact" else "store/blue/item.txt"
        for case in [
            "direct",
            "read_only",
            "replaced",
            "elsewhere",
            "skip",
            "opaque_only",
            "derived",
            "derived_off",
        ]:
            code = base
            step = 2
            if case == "read_only":
                code = base.replace("contents: write", "contents: read")
            if case == "replaced":
                code = base.replace("> other.txt", "> " + path)
            if case == "elsewhere":
                code = base.replace("cat " + path, "cat other.txt")
            if case == "skip":
                code = base.replace(
                    "      - run: |\n          cat",
                    "      - if: false\n        run: |\n          cat",
                )
            if case == "opaque_only":
                code = base.replace("run: |\n          cat " + path, "run: make")
            if case.startswith("derived"):
                step = 3
                code = base.replace(
                    "run: |\n          cat " + path,
                    "run: make\n      - run: cat derived.txt",
                )
            require(code != base or case == "direct", "edit")
            plan[medium + "-" + case] = dict(
                code=code,
                step=step,
                off=case == "derived_off",
                expected="unexpressible"
                if case == "opaque_only"
                else "reach"
                if case in ("direct", "derived")
                else "unreachable",
            )
    return plan


def main(b, d, audit):
    check_solver()
    require(digest(b) == read(V / "v76/summary.json")["compiler"], "version")
    plan = design()
    if not audit:
        d.mkdir()
    emit(d / "design.json", plan)

    def go(k):
        spec = plan[k]
        folder = d / k
        if not audit:
            folder.mkdir()
            (folder / "input.yml").write_text(spec["code"])
        require((folder / "input.yml").read_text() == spec["code"], "yaml")
        args = [
            "compile",
            "./input.yml",
            "--output",
            "model.smv",
            "--operation-outcome",
            "true",
            "--assume-upload-input",
            "--trace-object-receipts",
            "--trace-member-receipts",
            "--trace-write-scope",
            "contents",
            "--opaque-flow",
            "per-output",
            "--run",
            "run0",
            "--fork",
            "false",
            "--track-received-paths",
            "--observe-member",
            "object_0:item.txt",
            "--trace-lineage",
            "object_0:item.txt",
            "--lineage-receipt",
            "0:0",
        ]
        if spec["off"]:
            args += ["--no-opaque-reads"]
        emit(folder / "trial.json", dict(flags=args))
        base = compile_model(b, folder, folder / "baseline", [], audit)
        require(
            base is not None and base["ir"]["jobs"][0]["id"] == "consume", "structure"
        )
        count = links(base)["counts"]["links"]
        target = compile_model(
            b, folder, folder / "target", ["--l2-site", "0:" + str(spec["step"])], audit
        )
        if target is None:
            require(
                not count
                and "明示読取りが1か所必要"
                in (folder / "target/compile.log").read_text(),
                "unexpected refusal",
            )
            model = folder / "baseline/out.smv"
            m = base
        else:
            require(
                count == 1
                and target["primary_property"] == "no_l2_target"
                and target["l2_target"]["read_step"] == spec["step"],
                "target",
            )
            model = folder / "target/out.smv"
            m = target
        [r] = [
            r
            for r in m["member_receipts"]
            if r["object"] == "object_0"
            and r["job"] == 0
            and r["step"] == 0
            and r["relative_path"] == "item.txt"
        ]
        terms = {"initial": "TRUE", "receipt": r["received"]}
        if target is not None:
            terms["l2"] = "l2_target"
            [obs] = [
                s
                for s in m["received_reads"]["explicit"]
                if s["site"] == m["l2_target"]["site"]
            ]
            terms["broken"] = (
                f"(l2_target & (!{r['received']} | !{r['untrusted']} | !{obs['member_read']} | !{r['scoped_write']['contents']}))"
            )
        replies = [
            solve(folder / method, model, terms, method, 90, audit)["answer"]
            for method in ["sat", "backward"]
        ]
        require(
            replies[0] == replies[1]
            and replies[0]["receipt"] == "reach"
            and replies[0].get("broken", "unreachable") == "unreachable",
            "consensus",
        )
        return dict(
            model=digest(model),
            expected=spec["expected"],
            actual=replies[0].get("l2", "unexpressible"),
        )

    with ThreadPoolExecutor(8) as pool:
        rows = dict(zip(plan, pool.map(go, plan), strict=True))
    out = dict(plan=h(plan), rows=rows)
    emit(d / "results.json", out)
    print(Counter((r["expected"], r["actual"]) for r in rows.values()))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:] == ["--audit"])
