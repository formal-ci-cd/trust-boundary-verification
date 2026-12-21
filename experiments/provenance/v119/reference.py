"""Independent local execution of closed test primitives and local transfer semantics.
No CI process, credentials, arbitrary commands or external code.
"""

from pathlib import Path
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from io import BytesIO
from zipfile import ZipFile
import json, yaml, sys, hashlib, tempfile, subprocess, itertools


def require(value, label):
    if not value:
        raise ValueError(label)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def dump(path, x):
    data = (json.dumps(x, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
    if not path.exists():
        with path.open("xb") as f:
            f.write(data)
    require(path.read_bytes() == data, "readback")


def flag(s):
    return {"true": True, "false": False}[s]


def gate(step, end):
    expression = step.get("if", "true")
    return {
        "true": True,
        "false": False,
        "github.event.workflow_run.conclusion == 'success'": end == "success",
        "github.event.workflow_run.conclusion == 'failure'": end == "failure",
    }[expression]


@lru_cache(None)
def load_yaml(blob):
    return yaml.load(blob.decode(), Loader=yaml.BaseLoader)


# Entire command is selected here. No string from the corpus is evaluated as code.
def generate(t, text):
    allowed = [
        "exit 1",
        "echo normal",
        "echo ready",
        "make example",
        "make -f /dev/null --eval='example:;mkdir -p container; echo amber > container/sample.txt' example",
        "make -f /dev/null --eval='example:;echo ready' example",
    ]
    for value, name in [
        ("amber", "sample.txt"),
        ("blue", "sample.txt"),
        ("green", "sibling.txt"),
    ]:
        allowed.extend(
            [
                f"echo {value} > container/{name}",
                f"mkdir -p container && echo '{value}' > container/{name}",
            ]
        )
    [cmd] = [s for s in allowed if s == text]
    r = subprocess.run(
        ["/bin/bash", "-e", "-c", cmd],
        cwd=t,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent"},
        capture_output=True,
        timeout=5,
    )
    return r.returncode == 0


def snapshot(t):
    data = BytesIO()
    names = []
    with ZipFile(data, "w") as z:
        for p in sorted((t / "container").glob("*.txt")):
            require(
                p.name in ["sample.txt", "sibling.txt"]
                and p.is_file()
                and not p.is_symlink(),
                "file",
            )
            names.append(p.name)
            z.writestr(p.name, p.read_bytes())
    return (tuple(names), data.getvalue()) if names else None


def key(step):
    spec = step["with"]
    if "name" in spec:
        return ("artifact", spec["name"])
    return ("cache", spec["key"], spec["path"])


@lru_cache(None)
def produce(y, drop):
    jobs = load_yaml(y)["jobs"]
    records = []
    objects = {}
    index = 0
    failed = False
    for name, job in jobs.items():
        with tempfile.TemporaryDirectory() as workspace:
            t = Path(workspace)
            ok = True
            pending = []
            for step in job["steps"]:
                source = "uses" in step
                if source:
                    number = index
                    index += 1
                if not ok or not gate(step, None):
                    continue
                if not source:
                    valid = generate(t, step["run"])
                else:
                    op = step["uses"]
                    require(
                        op
                        in [
                            "actions/upload-artifact@v4",
                            "actions/cache/save@v4",
                            "actions/cache@v4",
                        ]
                        and step["with"]["path"] == "container/",
                        "save",
                    )
                    k = key(step)
                    valid = True
                    if op == "actions/cache@v4":
                        pending.append((k, number))
                    else:
                        content = snapshot(t)
                        if content:
                            if k in objects and not (
                                flag(step["with"].get("overwrite", "false")) and drop
                            ):
                                valid = False
                            else:
                                records.append((number, content[0]))
                                objects[k] = (number, content)
                if not valid and not flag(step.get("continue-on-error", "false")):
                    ok = False
            if ok:
                for k, number in pending:
                    content = snapshot(t)
                    if content:
                        require(k not in objects, "initial hit")
                        records.append((number, content[0]))
                        objects[k] = (number, content)
            failed |= not ok
    return records, objects, "failure" if failed else "success", len(jobs)


@lru_cache(None)
def transfer(src, receiver, settings, drop):
    producer = load_yaml(src)
    consumer = load_yaml(receiver)
    a, b = json.loads(settings)["runs"]
    require(
        producer["on"] == a["event"]
        and b["event"] == "workflow_run"
        and consumer["on"]["workflow_run"]
        == dict(workflows=[producer["name"]], types=["completed"]),
        "trigger",
    )
    fork = a["event"] == "pull_request" and a["fork"]
    saved, objects, end, start = produce(src, drop)
    observations = []
    if b["workflow_present"]:
        for j, job in enumerate(consumer["jobs"].values(), start):
            perm = job.get("permissions", consumer["permissions"])
            if not gate(job, end):
                continue
            with tempfile.TemporaryDirectory() as temp:
                dest = Path(temp)
                for step_id, step in enumerate(job["steps"]):
                    if "uses" not in step:
                        continue
                    require(step_id == 0, "only receipt before tail")
                    if not gate(step, end):
                        continue
                    k = key(step)
                    spec = step["with"]
                    if step["uses"] == "actions/cache/restore@v4":
                        require(
                            a["default_branch"] == b["default_branch"] == "main",
                            "scope",
                        )
                        if a["event"] == "pull_request":
                            continue
                        root = "container"
                    else:
                        require(
                            step["uses"] == "actions/download-artifact@v4"
                            and perm["actions"] == "read",
                            "reader",
                        )
                        require(
                            spec["run-id"] == "${{ github.event.workflow_run.id }}"
                            and spec["github-token"] == "${{ github.token }}",
                            "authorization",
                        )
                        root = "inbox"
                    require(spec["path"].rstrip("/") == root, "path")
                    if k not in objects:
                        continue
                    object_id, (names, data) = objects[k]
                    target = dest / root
                    target.mkdir()
                    with ZipFile(BytesIO(data)) as z:
                        for member in z.namelist():
                            require(member in ("sample.txt", "sibling.txt"), "member")
                            x = target / member
                            require(not x.exists(), "unique destination")
                            x.write_bytes(z.read(member))
                            require(
                                x.is_file() and x.read_bytes() == z.read(member),
                                "bytes",
                            )
                            observations.append(
                                (
                                    object_id,
                                    member,
                                    j,
                                    step_id,
                                    perm["contents"] == "write",
                                )
                            )
    return fork, saved, observations, end


def run_case(data, opts):
    wanted = 0
    place = None
    if "--trace-lineage" in opts:
        name = opts[opts.index("--trace-lineage") + 1]
        require(name in ("object_0:sample.txt", "object_1:sample.txt"), "target")
        wanted = int(name[7])
        place = tuple(map(int, opts[opts.index("--lineage-receipt") + 1].split(":")))
    results = []
    for drop in (False, True) if b"overwrite: true" in data[0] else (False,):
        origin, saved, received, end = transfer(*data, drop)
        stored = any(
            number == wanted and "sample.txt" in members for number, members in saved
        )
        targets = [
            v
            for number, member, j, s, v in received
            if number == wanted
            and member == "sample.txt"
            and (place is None or place == (j, s))
        ]
        stages = [
            origin,
            origin and stored,
            origin and bool(targets),
            origin and any(targets),
        ]
        require(stages == sorted(stages, reverse=True), "chain")
        results.append(
            dict(
                drop=drop,
                conclusion=end,
                stored=stored,
                received=bool(targets),
                stages=stages,
            )
        )
    return dict(
        executions=results,
        stages=[
            "reach" if any(r["stages"][i] for r in results) else "unreachable"
            for i in range(4)
        ],
    )


def independent(src, dest, mode):
    s = src / mode
    inventory = json.loads((s / "cases.json").read_bytes())
    # Recreate only the settings combinations published in the frozen input table.
    settings = {}
    for event, fork, present in itertools.product(
        ["pull_request", "push"], [False, True], [False, True]
    ):
        if event == "push" and fork:
            continue
        env = dict(
            operation_outcome=True,
            cache_inventory_complete=True,
            repository_visibility="public",
            trace_write_scopes=["contents"],
            runs=[
                dict(
                    run="run0",
                    event=event,
                    fork=fork,
                    base_branch="main",
                    default_branch="main",
                    runner_os="Linux",
                ),
                dict(
                    run="run1",
                    event="workflow_run",
                    workflow_present=present,
                    base_branch="main",
                    default_branch="main",
                    runner_os="Linux",
                ),
            ],
        )
        material = json.dumps(env, sort_keys=True, separators=(",", ":")).encode()
        settings[digest(material)] = material
    documents = {p.stem: p.read_bytes() for p in (s / "definitions").glob("*.yml")}
    require(all(digest(v) == key for key, v in documents.items()), "definition bytes")

    def work(k):
        r = inventory[k]
        f = r["files"]
        raw = (
            documents[f["source.yml"]],
            documents[f["reader.yml"]],
            settings[f["settings.json"]],
        )
        return run_case(raw, r["opts"])

    with ThreadPoolExecutor(8) as pool:
        rows = dict(zip(inventory, pool.map(work, inventory), strict=True))
    dump(dest / (mode + ".json"), rows)
    print(
        mode,
        len(rows),
        Counter(
            "".join("1" if h == "reach" else "0" for h in v["stages"])
            for v in rows.values()
        ),
        flush=True,
    )


if __name__ == "__main__":
    src, dest = map(Path, sys.argv[1:3])
    dest.mkdir(exist_ok=True)
    for m in ["original", "present", "absent", "literal", "no_literal"]:
        independent(src, dest, m)
