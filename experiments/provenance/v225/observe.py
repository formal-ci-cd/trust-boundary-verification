"""Observe successful retrieval from actual scheduler input, including failed or skipped controls."""

import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v211"))
from test211 import (
    PIN,
    decode,
    encode,
    formula,
    generate,
    parse,
    plan,
    read,
    require,
    run,
    save,
    sha,
    witness,
)

SEAL = "753de82960b45c0759fc38ad3491e4e769335303d3ad556dd9b239823c084138"


def cases():
    raw = (V / "v224/cases.json").read_bytes()
    require(sha(raw) == SEAL and sha(encode(plan())) == PIN, "seal")
    for r in read(raw)["cases"]:
        f = generate("N", "N", True, "all", True)
        f.update(
            {
                "source.yml": r["source_yaml"].encode(),
                "reader.yml": r["reader_yaml"].encode(),
            }
        )
        yield r["id"], f, r["expected"], "independent"
    for k, r in plan().items():
        e = r["expected"]["free"]
        for mode in ["default", "cancel", "optional"]:
            f = generate(*r["args"])
            require(r["sha"] == {n: sha(t) for n, t in f.items()}, "v211 identity")
            if mode == "optional":
                cfg = read(f["settings.json"])
                cfg["require_artifact_selection"] = False
                f["settings.json"] = encode(cfg)
            yield (
                k + "-" + mode,
                f,
                {"save": True, "restore": e["received"], "write": e["write"]},
                mode,
            )


def bind(m):
    objects = m["objects"]
    [(idx, o)] = [(i, o) for i, o in enumerate(objects, 1) if o["name"] == "bundle"]
    [r] = m["object_receipts"]
    [member] = [x for x in m["members"] if x["object"] == o["id"]]
    j, s = r["job"], r["step"]
    require(
        m["ir"]["jobs"][o["job"]]["run"] == 0
        and m["ir"]["jobs"][j]["run"] == 1
        and r["object"] == o["id"]
        and s == 0,
        "target",
    )
    require(len(objects) >= 2, "wrong index control")
    return idx, o, r, member, f"choice_j{j}_s{s}"


def probe(m, smv, mode):
    idx, o, r, member, choice = bind(m)
    j, s, oid = r["job"], r["step"], o["id"]
    require("obs225_" not in smv and choice in m["variables"], "capture input")
    if mode == "independent":
        core = smv.partition("CTLSPEC NAME ")[0] + "TRANS cancel_job = 0\n"
        specs = {}
    else:
        text, props = formula(m, smv, "free")
        core = text.partition("CTLSPEC FALSE;")[0]
        specs = {n: props[n] for n in ["ready", "later", "mixed", "decided"]}
    if mode == "cancel":
        require(core.count("TRANS cancel_job = 0\n") == 1, "constraint")
        core = core.replace(
            "TRANS cancel_job = 0\n", f"TRANS cancel_job in {{0, {j + 1}}}\n"
        )
    q = m["run_pair"]["artifact_queries"]
    t = r["received"]
    target = q["saves"][oid]
    pre = [
        oid,
        oid + "_untrusted",
        member["presence"],
        member["origin"],
        member["source_file"],
        member["source_file"] + "_untrusted",
    ]
    require(all(x in m["variables"] for x in pre), "missing membership")
    observed = f"(pc_j{j} = done & outcome_j{j}_s{s} = v73756363657373)"
    dest = [
        k
        for k, v in m["variables"].items()
        if v["source"] == r["destination"]
        and k.startswith(f"file_j{j}_")
        and not k.endswith(("_shared", "_untrusted"))
    ]
    core += f"""VAR
  obs225_id : {m["variables"][choice]["domain"]};
  obs225_real : boolean;
ASSIGN
  init(obs225_id) := 0;
  init(obs225_real) := FALSE;
  next(obs225_id) := case (actor = {j + 1} & pc_j{j} = s{s}) : {choice}; TRUE : obs225_id; esac;
  next(obs225_real) := case (actor = {j + 1} & pc_j{j} = s{s}) : ({" & ".join(pre)}); TRUE : obs225_real; esac;
DEFINE
  obs225_success := {observed};
  obs225_wrong := obs225_success & (obs225_id != {idx} | !obs225_real);
  obs225_shift := obs225_success & (obs225_id != {idx % len(m["objects"]) + 1} | !obs225_real);
  obs225_gap := !(obs225_success <-> pr_object_restored);
  obs225_gone := !{oid};
"""
    if mode != "independent":
        core += f"""  obs225_stop := aux_no & pc_j{j} = cancelled;
  obs225_failed := aux_no & pc_j{j} = failed;
"""
        specs.update(
            cancel_fork="AG !((aux_later & EF aux_yes) & EF obs225_stop)",
            failed_fork="AG !((aux_later & EF aux_yes) & EF obs225_failed)",
        )
    specs.update(
        save="AG !" + target,
        restore="AG !pr_object_restored",
        write="AG !pr_object_restored_contents_write",
        site="AG !" + q["restored"][t],
        priv_site="AG !" + q["writable"][t],
        success="AG !obs225_success",
        wrong="AG !obs225_wrong",
        shift="AG !obs225_shift",
        gap="AG !obs225_gap",
        loss=f"AG !({oid} & EF obs225_gone)",
    )
    return (
        core + "CTLSPEC FALSE;\n" + "".join(f"CTLSPEC {x};\n" for x in specs.values()),
        specs,
        dest,
    )


def evidence(m, blocks, dest, key):
    idx, o, r, member, choice = bind(m)
    [hit] = witness(blocks[key], m, "p2")
    receiver = m["ir"]["jobs"][r["job"]]
    policy = receiver["permissions"]
    inherited = policy is None
    if inherited:
        policy = m["ir"]["workflows"][receiver["run"]]["permissions"]
    require(
        not receiver.get("permission_ceilings")
        and isinstance(policy, dict)
        and policy.get("contents") in ("read", "write"),
        "fixed scope",
    )
    if key == "write":
        require(policy["contents"] == "write", "effective contents")
    xs, us = decode(blocks[key])
    save_at, receipt = hit[2] - 1, hit[3] - 1
    pre = xs[receipt - 1]
    post = xs[receipt]
    require(
        o["id"] == hit[1] and us[receipt - 1][choice] == str(idx) == post["obs225_id"],
        "different selected slot",
    )
    require(
        all(
            pre[k] == "TRUE"
            for k in [
                member["presence"],
                member["origin"],
                member["source_file"],
                member["source_file"] + "_untrusted",
            ]
        ),
        "file",
    )
    require(all(x[o["id"]] == "TRUE" for x in xs[save_at:]), "persistence")
    return {
        "selected": idx,
        "inherited": inherited,
        "contents": policy["contents"],
        "member": member["relative_path"],
        "before": save_at + 1,
        "receipt": receipt + 1,
        "destination_flags": {n: post[n] for n in dest},
    }


def one(d, b, item, audit):
    key, inputs, expected, mode = item
    wd = d / key
    if not audit:
        wd.mkdir()
        for f, blob in inputs.items():
            (wd / f).write_bytes(blob)
    require(all((wd / f).read_bytes() == v for f, v in inputs.items()), "fixture")
    result = {
        "mode": mode,
        "expected": expected,
        "inputs": {n: sha(v) for n, v in inputs.items()},
    }

    def call(args, tag):
        p = wd / (tag + ".json")
        if not audit:
            meta = run(args, wd, tag)
            save(p, {**meta, "hash": sha((wd / (tag + ".log")).read_bytes())})
        x = read(p.read_bytes())
        data = (wd / (tag + ".log")).read_bytes()
        require(x["hash"] == sha(data) and x["cmd"] == list(map(str, args)), "log")
        result[tag] = x["hash"]
        require(
            x["code"] == 0,
            tag + " " + str(x["code"]) + ": " + data.decode(errors="replace")[-260:],
        )
        return data.decode()

    try:
        call(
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
                "generations",
                "--output",
                "pair.smv",
            ],
            "build",
        )
        m = read((wd / "pair.smv.map.json").read_bytes())
        result["diagnostics"] = [v["code"] for v in m["ir"]["diagnostics"]]
        model = (wd / "pair.smv").read_text()
        result["model"] = sha(model.encode())
        text, spec, dest = probe(m, model, mode)
        if not audit:
            (wd / "probe.smv").write_text(text)
        require((wd / "probe.smv").read_text() == text, "probe")
        result["probe"] = sha(text.encode())
        body = call(["NuSMV", "-ctt", "-dynamic", "probe.smv"], "ctl")
        answers, blocks = parse(body, {"properties": spec})
        result["answers"] = answers
        result["witnesses"] = {
            k: evidence(m, blocks, dest, k) for k in ("restore", "write") if answers[k]
        }
    except (OSError, ValueError, KeyError, IndexError, StopIteration) as err:
        result["unknown"] = repr(err)
    return result


def count(rows):
    ref = {k: (e, m) for k, _, e, m in cases()}
    require(len(rows) == len(ref) == 164 and rows.keys() == ref.keys(), "inputs")
    out = {}
    for key, r in rows.items():
        exp, mode = ref[key]
        require(exp == r["expected"] and mode == r["mode"], "registry")
        data = out.setdefault(
            mode,
            {"counts": Counter(), "unknown": {}, "diff": {}, "diagnostics": Counter()},
        )
        c = data["counts"]
        c["n"] += 1
        data["diagnostics"].update(r.get("diagnostics", []))
        if "unknown" in r:
            data["unknown"][key] = r["unknown"]
            continue
        a = r["answers"]
        c.update({k: int(x) for k, x in a.items()})
        predictions = {
            **exp,
            "site": exp["restore"],
            "priv_site": exp["write"],
            "success": exp["restore"],
            "shift": exp["restore"],
            "gap": False,
            "loss": False,
            "wrong": False,
        }
        if mode != "independent":
            predictions.update(
                ready=True,
                later=True,
                decided=mode != "default" and exp["restore"],
                cancel_fork=mode == "cancel" and exp["restore"],
                failed_fork=mode == "optional" and exp["restore"],
            )
        differences = [k for k, v in predictions.items() if a[k] != v]
        if differences:
            data["diff"][key] = differences
        c["complete"] += 1
        c["matched"] += not differences
    return out


def main(d, b, audit):
    if not audit:
        d.mkdir()
    data = list(cases())
    with ThreadPoolExecutor(6) as pool:
        rows = dict(
            zip(
                [x[0] for x in data],
                pool.map(lambda x: one(d, b, x, audit), data),
                strict=True,
            )
        )
    result = count(rows)
    for key, val in [
        ("rows", rows),
        ("results", result),
        (
            "tools",
            {
                "binary": sha(b.read_bytes()),
                "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            },
        ),
    ]:
        if not audit:
            save(d / (key + ".json"), val)
        require(val == read((d / (key + ".json")).read_bytes()), "repeat")
    for k, v in result.items():
        print(
            k, v["counts"], list(v["unknown"].items())[:1], list(v["diff"].items())[:2]
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--audit" in sys.argv)
