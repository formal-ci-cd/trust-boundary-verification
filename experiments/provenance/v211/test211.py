"""One target with two unrelated uploads, fixed offline synthetic registry."""

import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from design211 import V, encode, generate, plan, require, save, sha

sys.path.insert(0, str(V / "v187"))
from evaluate import decode, parse, read, run, witness

PIN = "1d571f72bf424b6724a2933453bf3bd4618e9fad8008dd63d010202d92be8c3a"


def formula(m, smv, order):
    n = len(m["ir"]["jobs"]) - 1
    require(n in {1, 3} and (n != 1 or order == "free"), "jobs")
    require(
        [j["id"] for j in m["ir"]["jobs"]]
        == ["author" + str(i) for i in range(n)] + ["receive"],
        "jobs",
    )
    require(
        [r["code"] for r in m["ir"]["diagnostics"]] == ["cache-inventory-closed"]
        and "artifact_delete_" not in smv,
        "extra assumption",
    )
    [obj] = [o for o in m["objects"] if o["name"] == "bundle"]
    [rec] = m["object_receipts"]
    oid = obj["id"]
    require(
        obj["job"] == 0
        and obj["step"] == 1
        and rec["object"] == oid
        and rec["job"] == n
        and rec["step"] == 0,
        "identity",
    )
    q = m["run_pair"]["artifact_queries"]
    saved = q["saves"][oid]
    flag = q["restored"][rec["received"]]
    core, sep, tail = smv.partition("CTLSPEC NAME ")
    require(
        sep and all(x.startswith(sep) for x in (sep + tail).splitlines()), "query tail"
    )
    core += "TRANS cancel_job = 0\n"
    if order != "free":
        i, j = (1, 2) if order == "ab" else (2, 1)
        core += (
            f"TRANS (actor = {j + 1} & pc_j{j} = s1) -> (pc_j{i} in {{done,failed}})\n"
        )
    finish = " & ".join(
        f"(pc_j{i} in {{done,failed,skipped,cancelled}})" for i in range(n + 1)
    )
    success = " & ".join(f"pc_j{i} = done" for i in range(n))
    fail = " | ".join(f"pc_j{i} = failed" for i in range(n))
    defs = {
        "end": finish,
        "yes": "aux_end & pr_object_restored",
        "no": "aux_end & !pr_object_restored",
        "skipped": f"aux_end & pc_j{n} = skipped",
        "passes": f"aux_end & ({success})",
        "fails": f"aux_end & ({fail})",
        "wrong_origin": f"pr_object_restored & !{flag}",
    }
    specs = {
        "stored": "AG !" + saved,
        "received": "AG !pr_object_restored",
        "write": "AG !pr_object_restored_contents_write",
        **{k: "AG !aux_" + k for k in ("skipped", "passes", "fails", "wrong_origin")},
    }
    if n == 3:
        defs.update(
            ready=f"{saved} & pc_j0 = done & pc_j1 = s1 & pc_j2 = s1 & pc_j3 = waiting",
            later=f"{saved} & pc_j0 = done & ((pc_j1 = done & pc_j2 = s1) | (pc_j1 = s1 & pc_j2 = done)) & pc_j3 = waiting",
            kept=f"aux_end & {saved}",
            lost=f"!{saved}",
        )
        specs.update(
            ready="AG !aux_ready",
            later="AG !aux_later",
            retained="AG !(aux_ready & EF aux_kept)",
            loss="AG !(aux_ready & EF aux_lost)",
            through="AG !(aux_ready & EF aux_yes)",
            without="AG !(aux_ready & EF aux_no)",
            mixed="AG !((aux_ready & EF aux_yes) & EF aux_no)",
            decided="AG !((aux_later & EF aux_yes) & EF aux_no)",
        )
    core += "DEFINE\n" + "".join(f"  aux_{k} := ({v});\n" for k, v in defs.items())
    return core + "CTLSPEC FALSE;\n" + "".join(
        "CTLSPEC " + v + ";\n" for v in specs.values()
    ), specs


def reduced(body, spec):
    # Nonvacuity and totality are checked on the unreduced system.
    require(
        not re.search(
            r"\b(error|aborting|fatal|undefined|unknown command)\b", body, re.IGNORECASE
        ),
        "COI",
    )
    pairs = re.findall(
        r"^-- specification (.+?)\s+is (true|false)\s*$", body, re.MULTILINE
    )
    ans = dict(pairs)
    require(
        len(pairs) == len(spec) + 1 == len(ans)
        and ans.keys() == set(spec.values()) | {"FALSE"}
        and ans["FALSE"] == "false",
        "COI names",
    )
    return {k: ans[p] == "false" for k, p in spec.items()}


def inspect(m, body, spec, order):
    ans, blocks = parse(body, {"properties": spec})
    obs = {}
    if ans["received"]:
        [hit] = witness(blocks["received"], m, "p2")
        require(hit[1] == "object_0", "matching target")
        obs["hit"] = hit
        if ans["write"]:
            require(witness(blocks["write"], m, "write")[0][1] == hit[1], "write")
    if "through" in spec:
        for k in ["through", "without"]:
            if not ans[k]:
                continue
            states, u = decode(blocks[k])
            c = next(i for i, s in enumerate(states) if s["aux_ready"] == "TRUE")
            d = next(i for i, s in enumerate(states) if s["aux_later"] == "TRUE")
            require(c < d and states[-1]["aux_end"] == "TRUE", "terminal")
            require(
                all(
                    s["object_0"] == s["object_0_untrusted"] == "TRUE"
                    for s in states[c:]
                ),
                "persistent",
            )
            actors = "".join(
                "ab"[j - 1]
                for i, t in enumerate(u)
                for j in (1, 2)
                if t["actor"] == str(j + 1) and states[i][f"pc_j{j}"] == "s1"
            )
            require(actors in {"ab", "ba"} and order in {"free", actors}, "order")
            obs[k] = actors
            if k == "through":
                require(witness(blocks[k], m, "p2")[0][1] == "object_0", "source")
            else:
                require(states[-1]["pc_j3"] == "skipped", "no receiver")
    return ans, obs


def trial(root, b, k, r, audit):
    d = root / k
    strip = k.startswith("base")
    files = generate(*r["args"], strip=strip)
    require(
        {n: sha(f) for n, f in files.items()} == r["baseline" if strip else "sha"],
        "files",
    )
    if not audit:
        d.mkdir()
        for name, blob in files.items():
            (d / name).write_bytes(blob)
    require(
        all((d / name).read_bytes() == blob for name, blob in files.items()), "input"
    )

    def do(cmd, tag):
        p = d / (tag + ".json")
        if not audit:
            rec = run(cmd, d, tag)
            save(p, {**rec, "hash": sha((d / (tag + ".log")).read_bytes())})
        rec = read(p.read_bytes())
        raw = (d / (tag + ".log")).read_bytes()
        require(
            rec["hash"] == sha(raw)
            and rec["cmd"] == list(map(str, cmd))
            and rec["code"] == 0,
            tag,
        )
        return raw.decode()

    out = {}
    try:
        do(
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
            "compile",
        )
        m = read((d / "pair.smv.map.json").read_bytes())
        for order in ["free"] if strip else ["free", "ab", "ba"]:
            text, spec = formula(m, (d / "pair.smv").read_text(), order)
            model = d / (order + ".smv")
            if not audit:
                model.write_text(text)
            require(model.read_text() == text, "expression")
            full = do(["NuSMV", "-dynamic", "-ctt", model.name], order)
            ans, obs = inspect(m, full, spec, order)
            short = do(
                ["NuSMV", "-dynamic", "-df", "-coi", "-dcx", model.name], order + "-coi"
            )
            out[order] = {
                "answers": ans,
                "coi": reduced(short, spec),
                "paths": obs,
                "probe": sha(text.encode()),
            }
    except (KeyError, ValueError, StopIteration, OSError) as e:
        out["unknown"] = repr(e)
    return out


def main(d, b, audit, pilot):
    ref = plan()
    require(sha(encode(ref)) == PIN, "registry")
    population = ref.copy()
    for k, r in ref.items():
        population.setdefault("base-" + k[5:], r)
    require(len(population) == 54, "population")
    if pilot:
        population = {
            k: r
            for k, r in population.items()
            if k in ["NC-1-success-1", "NN-0-failure-0", "base-all-0"]
        }
    if not audit:
        d.mkdir()
    with ThreadPoolExecutor(3) as pool:
        data = dict(
            zip(
                population,
                pool.map(lambda kv: trial(d, b, *kv, audit), population.items()),
                strict=True,
            )
        )
    if not audit:
        save(d / "rows.json", data)
    require(data == read((d / "rows.json").read_bytes()), "audit")
    unknown = [(k, r["unknown"]) for k, r in data.items() if "unknown" in r]
    diff = [
        (k, o)
        for k, r in data.items()
        for o, t in r.items()
        if o != "unknown"
        and (
            t["answers"] != t["coi"]
            or (k in ref and t["answers"] != ref[k]["expected"][o])
        )
    ]
    print(len(data), len(unknown), unknown[:4], len(diff), diff[:4])


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
