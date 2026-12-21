"""Standalone demonstration on one fixed, inert pair. Requires only the CLI and NuSMV."""

import shutil
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v173"), str(V / "v172"), str(V / "v165")]
from assess import bind
from branch import files
from history import audit_hit, instrument
from panel import commands, dump, need, read, run, sha
from score import answer_logs
from trace165 import decode

RAW = "394c855d6916d839f7fed42e61c90bddec27cb62f59a0cacbff22a06a88f55f5"
MAPPING = "ac3aee7c9c759aab93d7e15549ea67a950ce6e0484a62594de5c2d42ea3bd27a"
COMBINED = "50f83d51b9151be1a6d7779856c4d366a13ae3405a5f168b203bc5ffdb40c65c"


def main(d):
    b = V.parents[1] / "target/release/workflow-smv"
    need(
        b.exists() and shutil.which("NuSMV"),
        "cargo build --release and put NuSMV on PATH",
    )
    d.mkdir()
    params = (2, 1, "global", "free")
    for name, data in files(*params).items():
        (d / name).write_bytes(data)
    runinfo = {}
    runinfo["convert"] = run(
        [
            b,
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--trace-run-pair",
            "0:1",
            "--trace-pr-placement",
            "objects",
            "--output",
            "pair.smv",
        ],
        d,
        "build",
    )
    need(runinfo["convert"]["code"] == 0, "see build.log")
    raw = (d / "pair.smv").read_bytes()
    meta = (d / "pair.smv.map.json").read_bytes()
    need(
        sha(raw) == RAW and sha(meta) == MAPPING,
        "different model or mapping, review before reuse",
    )
    m = read(meta)
    specs = bind(m, {"params": params})
    names = [
        u["input_empty"] for u in sorted(m["upload_presence"], key=lambda x: x["step"])
    ]
    rules = [f"TRANS actor = 1 -> !{name}" for name in names]
    text, queries = instrument(
        raw.decode().splitlines(keepends=True), names, rules, specs
    )
    need(sha(text.encode()) == COMBINED, "not the validated synthetic probe")
    (d / "query.smv").write_text(text)
    control = commands(queries)
    (d / "commands").write_bytes(control)
    runinfo["ctl"] = run(["NuSMV", "-dynamic", "-ctt", "query.smv"], d, "ctl")
    runinfo["bdd"] = run(["NuSMV", "-dynamic", "-int"], d, "bdd", control)
    dump(d / "log.json", runinfo)
    need(all(o["code"] == 0 for o in runinfo.values()), "check logs")
    a, blocks = answer_logs(
        (d / "ctl.log").read_text(), (d / "bdd.log").read_text(), queries
    )
    trace = audit_hit("via_cut", blocks["via_cut"], m)
    states, actions = decode(blocks["via_cut"])
    need(
        states[0]["head_branch_r0"] == "v746f706963" and trace[1] == "object_1",
        "identity",
    )
    events = []
    for i, action in enumerate(actions):
        s = states[i]
        t = states[i + 1]
        actor = int(action["actor"]) - 1
        if actor < 0:
            continue
        events.append(
            {
                "state": i + 2,
                "job": m["ir"]["jobs"][actor]["id"],
                "pc": s[f"pc_j{actor}"],
                "after": t[f"pc_j{actor}"],
                "prior_empty": t["dropped_0"],
                "saved": t["object_1"],
                "restored": t["pr_object_restored"],
            }
        )
    print("前提              上流の終了  対象の保存  対象の復元  書込み権限付き復元")
    for mode, label in [
        ("none", "なし            "),
        ("target", "対象だけ        "),
        ("global", "両方のupload    "),
    ]:
        print(
            label
            + "  "
            + "        ".join(
                "可" if a[mode + "_" + x] else "不可"
                for x in ["finish", "save", "p2", "write"]
            )
        )
    print(
        f"先行入力がない経路の例（topic）  状態{trace[2]}で保存 → 状態{trace[3]}で復元"
    )
    print("権限行使，内容利用，運用上の違反の有無は判定していません．")
    dump(
        d / "evidence.json",
        {
            "answers": a,
            "example": trace,
            "events": events,
            "model": RAW,
            "combined": COMBINED,
        },
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
