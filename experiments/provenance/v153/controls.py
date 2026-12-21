"""Prepare inert controls from v117. The two scanners receive YAML only."""

import hashlib
import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v117"))
from demo import digest, examples, require


def design():
    base = list(examples())
    for name, i, change, expected in [
        ("original", 5, None, "1111"),
        ("different-folder", 5, ("reader.yml", "path: inbox", "path: archive"), "1111"),
        ("read-only", 4, None, "1110"),
        ("skip-receive", 3, None, "1100"),
        ("skip-save", 1, None, "1000"),
        ("same-repository", 0, None, "0000"),
        ("cache", 2, None, "1100"),
        (
            "keep",
            5,
            ("reader.yml", "      - run: rm -f inbox/sample.txt\n", ""),
            "1111",
        ),
        (
            "no-receiver",
            5,
            ("settings.json", '"workflow_present":true', '"workflow_present":false'),
            "1100",
        ),
    ]:
        _, files, opts, _ = base[i]
        files = files.copy()
        if change:
            key, old, new = change
            require(files[key].count(old.encode()) == 1, name)
            files[key] = files[key].replace(old.encode(), new.encode())
        yield name, files, opts, expected


def guards():
    _, base, opts, _ = list(examples())[5]
    for upload, receive, bits in [
        (True, True, "1111"),
        (True, False, "1100"),
        (False, True, "1000"),
        (False, False, "1000"),
    ]:
        files = base.copy()
        for n, event in [
            ("source.yml", "pull_request" if upload else "push"),
            ("reader.yml", "workflow_run" if receive else "push"),
        ]:
            marker = b"if: true\n        uses:"
            require(files[n].count(marker) == 1, "single guard")
            expr = f"if: github.event_name == '{event}'\n        uses:"
            files[n] = files[n].replace(marker, expr.encode())
        yield f"guards-{int(upload)}{int(receive)}", files, opts, bits


def manifest(series=design):
    rows = {}
    for name, files, opts, expected in series():
        hashes = {n: hashlib.sha256(v).hexdigest() for n, v in files.items()}
        key = json.dumps(
            sorted((n, h) for n, h in hashes.items() if n.endswith(".yml"))
        )
        rows[name] = {
            "files": hashes,
            "opts": opts,
            "expected": expected,
            "scanner": hashlib.sha256(key.encode()).hexdigest()[:16],
        }
    return rows


def prepare(d, series):
    data = manifest(series)
    require(
        len(data) == (9 if series is design else 4)
        and len({r["scanner"] for r in data.values()})
        == (7 if series is design else 4),
        "controls",
    )
    d.mkdir()
    for sub in ["codeql", "zizmor"]:
        (d / sub).mkdir()
    for name, files, _, _ in series():
        p = d / "inputs/0" / data[name]["scanner"] / ".github/workflows"
        p.mkdir(parents=True, exist_ok=True)
        for n, blob in files.items():
            if n.endswith(".yml"):
                if not (p / n).exists():
                    (p / n).write_bytes(blob)
                require(digest(p / n) == data[name]["files"][n], n)
    (d / "design.json").write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
    print(digest(d / "design.json"))


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), guards if "--guards" in sys.argv else design)
