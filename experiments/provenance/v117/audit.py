"""Lint synthetic definitions and test only allow-listed file operations, with no Actions."""

from pathlib import Path
import os, json, subprocess, re, tempfile, sys, shutil
from collections import Counter, defaultdict
from functools import lru_cache
from corpus import cases, emit, require, sha, digest, PRESENT, ABSENT
import yaml

# Fixed primitives; no input strings are interpolated into commands or file paths.
BASIC = [
    "echo amber > container/sample.txt",
    "echo blue > container/sample.txt",
    "echo green > container/sibling.txt",
    "echo local > inbox/sample.txt",
    "echo local > container/sample.txt",
    "echo local > untouched.txt",
]
FIXED = [
    "mkdir -p "
    + line.split(" > ")[1].split("/")[0]
    + " && echo '"
    + line.split()[1]
    + "' > "
    + line.split(" > ")[1]
    for line in BASIC
    if "/" in line
]
CLOSED = {
    cmd: cmd
    for cmd in [
        *BASIC,
        *FIXED,
        "echo normal",
        "echo finished",
        "echo ready",
        "exit 1",
        "make example",
        PRESENT,
        ABSENT,
    ]
}
READS = {"cat inbox/sample.txt", "cat container/sample.txt"}
REMOVALS = {
    f"rm {flag}{dest}/sample.txt"
    for flag in ("", "-f ")
    for dest in ("inbox", "container")
}
CLEAN = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent"}


@lru_cache(None)
def parsed(raw):
    return yaml.load(raw.decode(), Loader=yaml.BaseLoader)


@lru_cache(None)
def run_primitive(cmd, form):
    require(form in ("empty", "directory", "restored"), "context")
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for root in ("inbox", "container"):
            if form != "empty":
                (t / root).mkdir()
            if form == "restored":
                (t / root / "sample.txt").write_text("amber\n")
        if cmd in REMOVALS or cmd in READS:
            # This is a file precondition, not execution of the deletion command.
            exists = form == "restored"
            code = 0 if exists or "-f " in cmd else 1
            return dict(code=code, inspection="precondition")
        require(cmd in CLOSED, "unexpected command")
        r = subprocess.run(
            ["/bin/bash", "-e", "-c", CLOSED[cmd]],
            cwd=t,
            capture_output=True,
            timeout=5,
            env=CLEAN,
        )
        return dict(
            code=r.returncode,
            inspection="primitive",
            stdout=r.stdout.decode(),
            stderr=r.stderr.decode(),
            files=sorted(str(p.relative_to(t)) for p in t.glob("*/*") if p.is_file()),
        )


def lint(raws, d):
    root = d / "definitions"
    root.mkdir()
    for name, data in raws.items():
        (root / (name + ".yml")).write_bytes(data)
    paths = sorted(p.name for p in root.glob("*.yml"))
    program = (
        Path("/src/actionlint").resolve()
        if Path("/src/actionlint").is_file()
        else Path(shutil.which("actionlint")).resolve()
    )
    result = subprocess.run(
        [str(program), "-shellcheck=", "-pyflakes=", "-format", "{{json .}}", *paths],
        cwd=root,
        env=CLEAN,
        capture_output=True,
        timeout=180,
    )
    require(result.returncode in (0, 1) and not result.stderr, "actionlint")
    messages = json.loads(result.stdout) or []
    for r in messages:
        require(Path(r["filepath"]).stem in raws, "lint document")
    emit(d / "lint.json", messages)
    return dict(
        binary=digest(program),
        diagnostics=len(messages),
        kinds=Counter(r["kind"] for r in messages),
        files=len({r["filepath"] for r in messages}),
        other=Counter(r["message"] for r in messages if r["kind"] != "if-cond"),
    )


def assess(f):
    a = parsed(f["source.yml"])
    b = parsed(f["reader.yml"])
    require(
        a["name"] in b["on"]["workflow_run"]["workflows"]
        and b["on"]["workflow_run"]["types"] == ["completed"],
        "event",
    )
    issues = set()
    for job in a["jobs"].values():
        available = True
        for step in job["steps"]:
            if not available or step.get("if") == "false" or "run" not in step:
                continue
            cmd = step["run"]
            result = run_primitive(cmd, "empty")
            if result["code"]:
                label = (
                    "injected_failure"
                    if cmd == "exit 1"
                    else "missing_makefile"
                    if cmd == "make example"
                    else "missing_parent"
                )
                issues.add(label)
                if step.get("continue-on-error") != "true":
                    available = False
            elif cmd in (PRESENT, ABSENT):
                require(
                    ("container/sample.txt" in result["files"]) == (cmd == PRESENT),
                    "make control",
                )
            if cmd in FIXED:
                require(
                    result["code"] == 0 and cmd.split(" > ")[1] in result["files"],
                    "directory control",
                )
    # Reader probes are conditional, with a separate empty/directory/file workspace.
    for job in b["jobs"].values():
        for step in job["steps"]:
            if "run" not in step:
                continue
            cmd = step["run"]
            if step.get("if") == "false":
                require(cmd in READS, "inert tail")
                continue
            if run_primitive(cmd, "empty")["code"]:
                issues.add(
                    "tail_requires_member"
                    if cmd in REMOVALS
                    else "tail_requires_directory"
                )
            require(not run_primitive(cmd, "restored")["code"], "restored")
    return sorted(issues)


def run(mode, d, original_root):
    d.mkdir()
    definitions = {}
    unique = set()
    rows = {}
    groups = defaultdict(Counter)
    for k, f, r in cases(mode):
        if mode == "original" and original_root:
            source = original_root / r["section"] / k
            require(
                all((source / n).read_bytes() == v for n, v in f.items()), "archive"
            )
        for n in ("source.yml", "reader.yml"):
            definitions[r["files"][n]] = f[n]
        key = tuple(sorted(r["files"].items()))
        issues = assess(f)
        places = r["expected"][2] == "reach"
        for tag in [
            "targets",
            *(["file_sets"] if key not in unique else []),
            *(["original_positive"] if places else []),
        ]:
            g = groups[tag]
            g["n"] += 1
            g.update(issues)
            g["source_setup_failure"] += bool(
                {"missing_parent", "missing_makefile"} & set(issues)
            )
        unique.add(key)
        rows[k] = dict(**r, issues=issues)
    emit(d / "cases.json", rows)
    logs = lint(definitions, d)
    code = sorted(
        {
            s["run"]
            for raw in definitions.values()
            for job in parsed(raw)["jobs"].values()
            for s in job["steps"]
            if "run" in s
        }
    )
    probes = {
        cmd: {
            form: run_primitive(cmd, form)
            for form in ["empty", "directory", "restored"]
        }
        for cmd in code
    }
    emit(d / "primitives.json", probes)
    result = dict(
        cases=digest(d / "cases.json"),
        definitions=len(definitions),
        groups=groups,
        lint=logs,
        primitives=digest(d / "primitives.json"),
    )
    emit(d / "audit.json", result)
    print(
        mode, groups["targets"], groups["original_positive"], logs["kinds"], flush=True
    )
    return result


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir()
    old = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    tables = {
        m: run(m, out / m, old)
        for m in ("original", "prepared", "present", "absent", "literal", "no_literal")
    }
    emit(out / "summary.json", tables)
