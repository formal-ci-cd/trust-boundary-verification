"""Additional bounded witnesses only. Preserve the original SMV and add restrictions."""

import argparse
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import availability
import named
from cohort import digest, read, require, write


def schedules(m, code, case):
    jobs = m["ir"]["jobs"]
    sizes = {
        int(j): len(values.split(",")) - 4
        for j, values in re.findall(r"^  pc_j(\d+) : \{([^}]+)\};", code, re.MULTILINE)
    }
    require(len(sizes) == len(jobs), "pc domain")
    objects = {o["id"]: o for o in m["objects"]}
    deps = [
        [
            i
            for i, p in enumerate(jobs)
            if p["run"] == job["run"] and p["id"] in job["needs"]
        ]
        for job in jobs
    ]
    choices = set()
    for r in m["member_receipts" if case else "object_receipts"]:
        if case and (r["object"], r["relative_path"]) != (case["obj"], case["member"]):
            continue
        o = objects[r["object"]]
        a, b = o["job"], r["job"]
        if a == b and (o["post"] or o["step"] >= r["step"]):
            continue
        choices.add((a, b))

    def sequence(a, b):
        seen = set()
        order = []

        def visit(i):
            if i in seen:
                return
            seen.add(i)
            for dep in deps[i]:
                visit(dep)
            order.append(i)

        visit(a)
        visit(b)
        return order

    orders = set()
    for a, b in choices:
        order = sequence(a, b)
        if order[-1] != b:
            continue
        orders.add((sum(sizes[j] for j in order), tuple(order)))
    return sorted(orders)


def compose(original, terms, order):
    require("v18_probe_" not in original, "name collision")
    if not order:
        return (
            original
            + "\nDEFINE\n"
            + "".join(f"  v18_probe_{name} := {v};\n" for name, v in terms.items())
        )
    guards = "".join(
        f" !(pc_j{j} in {{done, failed, skipped, cancelled}}) : {j + 1};" for j in order
    )
    return (
        original
        + "\nDEFINE\n"
        + "".join(f"  v18_probe_{name} := {v};\n" for name, v in terms.items())
        + "TRANS operation_success\nTRANS cancel_job = 0\nTRANS actor = case"
        + guards
        + " TRUE : 0; esac\n"
    )


def request(terms, k):
    cmds = ["read_model -i prefix.smv", "go_bmc"]
    for name in terms:
        cmds.extend(
            [
                f"echo FROM_{name}_18",
                f'check_ltlspec_bmc_onepb -p "G !v18_probe_{name}" -k {k} -l X',
                f"echo TO_{name}_18",
            ]
        )
    return "\n".join(cmds + ["quit", ""])


def decode(log, terms, k, ok):
    empty = dict.fromkeys(terms, None)
    if not ok or re.search(
        r"(?i)\b(error|aborting|undefined|not well typed|unknown command|syntax error)\b",
        log,
    ):
        return empty
    if re.findall(r"(FROM|TO)_(\w+?)_18\b", log) != [
        (side, name) for name in terms for side in ("FROM", "TO")
    ]:
        return empty
    answers = empty.copy()
    for name in terms:
        body = log.split(f"FROM_{name}_18")[1].split(f"TO_{name}_18")[0]
        sym = "v18_probe_" + name
        if (
            len(re.findall(r"-- specification\s+G !" + sym + r"\s+is false\b", body))
            != 1
            or body.count("-- specification") != 1
        ):
            continue
        ids = set(re.findall(r"-> State: (\d+)\.\d+ <-", body))
        if len(ids) != 1:
            continue
        parts = re.split(r"-> State: \d+\.(\d+) <-", body)
        if parts[1::2] != list(map(str, range(1, k + 2))):
            continue
        for i, state in enumerate(parts[2::2]):
            vals = re.findall(
                r"^ +" + sym + r" = (TRUE|FALSE)\s*$",
                state.split("-> Input:")[0],
                re.MULTILINE,
            )
            if len(vals) > 1 or (not i and vals != ["FALSE"]):
                answers[name] = None
                break
            if vals == ["TRUE"] and answers[name] is None:
                answers[name] = i
    return answers


def base_data(a, key):
    d = a.root / key
    require((d / "model.smv").exists(), key)
    m = read(d / "model.smv.map.json")
    if a.named:
        meta = read(d / "row.json")
        case = meta["case"]
        terms = named.questions(case, m)
        require(terms == meta["terms"], "query drift")
        del terms["initial"]
    else:
        mode, ident = key.split("/")
        meta = a.index[key]
        case = None
        terms = availability.questions(m, mode)
        require(ident == meta["key"], key)
    require(
        digest(d / "model.smv") == meta["base" if case else "model"]
        and digest(d / "model.smv.map.json") == meta["mapping"],
        "hash",
    )
    return d, m, case, terms


def trial(a, key):
    src, m, case, terms = base_data(a, key)
    dest = a.output / key
    dest.mkdir(parents=True)
    code = (src / "model.smv").read_text()
    options = [(a.horizon, ())] if a.horizon else schedules(m, code, case)
    row = {
        "key": key,
        "base": digest(src / "model.smv"),
        "schedules": len(options),
        "horizon": a.horizon,
        "results": dict.fromkeys(terms, None),
        "attempts": [],
    }
    for i, (k, order) in enumerate(options[: a.limit]):
        q = dest / str(i)
        q.mkdir()
        need = {name: v for name, v in terms.items() if row["results"][name] is None}
        if not need:
            break
        model = q / "prefix.smv"
        model.write_text(compose(code, need, order))
        require(
            model.read_bytes().startswith((src / "model.smv").read_bytes()), "prefix"
        )
        cmd = q / "commands"
        cmd.write_text(request(need, k))
        log = q / "result.log"
        info = named.run_process(["NuSMV", "-int"], q, log, cmd, a.timeout)
        depths = decode(
            log.read_text(errors="replace"),
            need,
            k,
            not info["exit"] and not info["timeout"],
        )
        info.update(
            depths=depths,
            bound=k,
            order=order,
            model=digest(model),
            commands=digest(cmd),
        )
        row["results"].update(depths)
        row["attempts"].append(info)
        write(q / "result.json", info)
    write(dest / "record.json", row)
    print(key, row["results"], flush=True)
    return row


def main(a):
    if a.named:
        items = read(a.root / "plan.json")
        keys = []
        for key in items:
            f = a.root / key / "row.json"
            if f.exists():
                r = read(f)
                if r["status"] == "run" and "unknown" in r["answers"].values():
                    keys.append(key)
    else:
        a.index = {mode + "/" + r["key"]: r for mode, r in availability.tasks(a.root)}
        keys = [
            k
            for k, v in availability.merge(a.root, a.prior).items()
            if "unknown" in v.values()
        ]
    if a.only:
        require(set(a.only) <= set(keys), "not pending")
        keys = a.only
    if a.exclude:
        keys = [
            k
            for k in keys
            if not any((p / k / "record.json").exists() for p in a.exclude)
        ]
    require(keys and len(keys) == len(set(keys)), "selection")
    a.output.mkdir()
    write(
        a.output / "plan.json",
        {
            "keys": keys,
            "limit": a.limit,
            "timeout": a.timeout,
            "solver": digest(Path(shutil.which("NuSMV"))),
        },
    )
    with ThreadPoolExecutor(a.workers) as pool:
        rows = list(pool.map(lambda k: trial(a, k), keys))
    write(a.output / "records.json", rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--named", action="store_true")
    p.add_argument("--prior", nargs="+", type=Path, default=[])
    p.add_argument("--only", nargs="+")
    p.add_argument("--exclude", nargs="+", type=Path)
    p.add_argument("--limit", type=int, default=1)
    p.add_argument("--horizon", type=int)
    p.add_argument("--timeout", type=int, default=90)
    p.add_argument("--workers", type=int, default=2)
    main(p.parse_args())
