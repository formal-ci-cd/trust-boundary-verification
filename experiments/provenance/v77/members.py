"""Exploratory single-marker experiment on each input with a named receipt."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import sys
from receipt77 import V, require, read, digest, emit, check_solver, solve, either
from sites import compile_model, key


def main(b, root, d, audit):
    check_solver()
    require(digest(b) == read(V / "v76/summary.json")["compiler"], "version")
    co = read(d / "cohort.json")["external"]
    ids = sorted(k for k, r in co.items() if r["members"])
    require(len(ids) == 10, "cohort")

    def go(k):
        folder = d / "members" / k
        src = root / "external" / k / co[k]["arm"]
        r = min(read(src / "model.smv.map.json")["member_receipts"], key=key)
        source = r["object"] + ":" + (r["relative_path"] or ".")
        extra = [
            "--track-received-paths",
            "--opaque-flow",
            "per-output",
            "--trace-lineage",
            source,
            "--lineage-receipt",
            str(r["job"]) + ":" + str(r["step"]),
            "--lineage-destination",
            r["destination"],
        ]
        m = compile_model(b, src, folder, extra, audit)
        if m is None:
            return {"status": "rejected"}
        require(
            key(m["lineage"]["via_receipt"]) == key(r)
            and not m["received_reads"]["missing"],
            "identity",
        )
        [member] = [t for t in m["member_receipts"] if key(t) == key(r)]
        uses = {u["symbol"]: u for u in m["use_sites"]}
        sites = [
            s
            for s in m["received_reads"]["opaque"]
            if uses[s["site"]]["job"] == r["job"]
            and uses[s["site"]]["step"] > r["step"]
        ]
        require(sites, "no later site")
        terms = {"initial": "TRUE", "member": member["received"]}
        for label, field in [("choice", "member_read"), ("decline", "member_not_read")]:
            terms[label] = f"({member['received']} & {either(s[field] for s in sites)})"
        ans = {}
        for method in ["sat", "backward"]:
            row = solve(folder / method, folder / "out.smv", terms, method, 50, audit)
            for name, v in row["answer"].items():
                if v != "unknown":
                    require(ans.setdefault(name, v) == v, "conflict")
            if ans.keys() == terms.keys():
                break
        return dict(
            status="ok",
            answer={q: ans.get(q, "unknown") for q in terms},
            model=digest(folder / "out.smv"),
        )

    with ThreadPoolExecutor(10) as pool:
        rows = dict(zip(ids, pool.map(go, ids), strict=True))
    emit(d / "members.json", rows)
    print(
        Counter(
            tuple(
                v.get("answer", {}).get(q, "rejected")
                for q in ("member", "choice", "decline")
            )
            for v in rows.values()
        )
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), sys.argv[4:] == ["--audit"])
