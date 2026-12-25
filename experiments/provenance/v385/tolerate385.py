"""Keep raw failure distinct from tolerated conclusion, then check reception of the next upload."""

import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v382"))
from panel382 import base, dump, encode, need, read, sha

FORMS = ("plain", "direct", "nested", "snapshot")


def make(mode, result, allow):
    _, held, _ = next(base.cases())
    y = {n: held[n] for n in ("settings.json", "reader.yml")}
    path = "note.txt" if result == "found" else "absent.txt"
    policy = "error" if result == "error" else "warn"
    controls = "" if allow == "default" else f"        continue-on-error: {allow}\n"
    body = f"""      - shell: bash
        run: echo ok > note.txt
      - uses: actions/upload-artifact@v4
{controls}        with:
          name: helper
          path: {path}
          if-no-files-found: {policy}
      - uses: actions/upload-artifact@v4
        with:
          name: report
          path: note.txt
"""
    intro = """name: Notes
on: pull_request
permissions: {contents: read}
jobs:
  make:
    runs-on: ubuntu-latest
    steps:
"""
    if mode == "plain":
        y["source.yml"] = (intro + body).encode()
        return y
    child = "./.github/actions/memo" if mode == "snapshot" else "lab/memo@v1"
    caller = "lab/suite@v1" if mode != "direct" else child
    table = {}

    def pin(name, path, steps, local):
        y[path] = (
            "name: Step\ndescription: label\nruns:\n  using: composite\n  steps:\n"
            + steps
        ).encode()
        table[name] = {"path": path, "sha256": sha(y[path])}
        if local:
            table[name]["assume_workspace_snapshot"] = True

    pin(child, "memo.yml", body, mode == "snapshot")
    if caller != child:
        pin(caller, "suite.yml", f"      - uses: {child}\n", False)
    y["actions.json"] = encode(table)
    y["source.yml"] = (intro + f"      - uses: {caller}\n").encode()
    return y


def sample():
    return {
        "-".join(t): make(*t)
        for t in product(
            FORMS, ["found", "error", "warn"], ["default", "true", "false"]
        )
    }


def verdict(key):
    _, result, allow = key.split("-")
    failed = result == "error"
    blocked = failed and allow != "true"
    return {
        "failed": failed,
        "concluded_failed": blocked,
        "helper": result == "found",
        "next_skipped": blocked,
        "ended": True,
        "restored": not blocked,
        "write": not blocked,
        "finished_failure": blocked,
    }


def props():
    atom = lambda s: "v" + s.encode().hex()
    return {
        "failed": f"outcome_j0_s1 = {atom('failure')}",
        "concluded_failed": f"conclusion_j0_s1 = {atom('failure')}",
        "helper": "object_0",
        "next_skipped": f"outcome_j0_s2 = {atom('skipped')}",
        "ended": "pc_j0 in {done, failed, skipped, cancelled} & pc_j1 in {done, failed, skipped, cancelled}",
        "restored": "pr_object_restored",
        "write": "pr_artifact_boundary",
        "finished_failure": "pc_j0 = failed",
    }


def one(d, b, k, y, audit):
    row = base.trial(d, b, k, y, audit)
    if row.get("rejection"):
        return row
    need(row["jobs"] == 2 and row["sites"] == [2], "fixed sender and receiver")
    x = d / k
    core = (x / "pair.smv").read_bytes().split(b"CTLSPEC NAME ")[0]
    definitions = "DEFINE\n" + "".join(
        f"  obs385_{n} := {v};\n" for n, v in props().items()
    )
    q = {n: f"AG !obs385_{n}" for n in props()}
    model = (
        core
        + (
            definitions
            + "CTLSPEC FALSE;\n"
            + "".join(f"CTLSPEC {v};\n" for v in q.values())
        ).encode()
    )
    args = ["NuSMV", "-ctt", "-dcx", "status.smv"]
    if not audit:
        (x / "status.smv").write_bytes(model)
        dump(x / "status.json", base.run(args, x, "status"))
    s = read((x / "status.json").read_bytes())
    need(
        (x / "status.smv").read_bytes() == model
        and s["cmd"] == args
        and s["code"] == 0,
        "status call",
    )
    log = (x / "status.log").read_bytes()
    ans, _ = base.parse(log.decode(), {"properties": q})
    return {**row, "status_log": sha(log), "status": ans}


def pin(cases):
    return sha(
        encode(
            {
                k: [{n: sha(blob) for n, blob in y.items()}, verdict(k)]
                for k, y in cases.items()
            }
        )
    )


def check(out, after):
    rows = out["rows"]
    cases = sample()
    need(
        out["pin"] == pin(cases)
        and rows.keys() == cases.keys()
        and out["solver"] == base.SOLVER,
        "inputs",
    )
    good = missing = 0
    for k, v in rows.items():
        mode, res, flag = k.split("-")
        rejected = not after and mode != "plain" and flag != "default"
        if rejected:
            need("内部step" in v["rejection"], k)
            missing += 1
            continue
        want = verdict(k)
        need(
            v["status"] == want
            and v["receipt"] == [want["restored"]]
            and v["sites"] == [2],
            k,
        )
        need(
            v["diagnostics"].count("composite-workspace-snapshot")
            == int(mode == "snapshot"),
            "snapshot",
        )
        need(v["model"] == rows[f"plain-{res}-{flag}"]["model"], "model")
        good += 1
    print(
        out["bin"][:12],
        good,
        "adopted",
        missing,
        "rejected",
        good * 9,
        "questions",
        flush=True,
    )


def main(d, b, after, audit):
    if not audit:
        d.mkdir()

    def tools():
        return {
            "bin": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
        }

    result = tools()
    data = sample()
    with ThreadPoolExecutor(3) as pool:
        jobs = {k: pool.submit(one, d, b, k, y, audit) for k, y in data.items()}
        rows = {k: t.result() for k, t in jobs.items()}
    need(result == tools(), "binaries")
    result.update(rows=rows, pin=pin(data))
    if not audit:
        dump(d / "results.json", result)
    need(read((d / "results.json").read_bytes()) == result, "archive")
    check(result, after)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        before, after = [
            read((D / (name + ".json")).read_bytes()) for name in ("before", "after")
        ]
        need(
            before["bin"]
            == "4050f8e22c8b9333c9335644e8eeffe1574a05310ea807a24469921fb752e1f5"
            and after["bin"]
            == "70c1bbf28748468c72e29c23565b22e3d76560faed6df93a7052a45f666b947e",
            "builds",
        )
        check(before, False)
        check(after, True)
    else:
        main(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            sys.argv[3] == "after",
            "--audit" in sys.argv,
        )
