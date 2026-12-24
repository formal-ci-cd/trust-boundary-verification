"""Standalone, finite Artifact histories. No parser, compiler, or solver imports."""

import json
from dataclasses import dataclass
from hashlib import sha256
from itertools import permutations, product

SAME = "github.event.workflow_run.head_repository.full_name == github.repository"
GUARD = {
    "*": "true",
    "local": SAME,
    "foreign": SAME.replace("==", "!="),
    "red": "github.event.workflow_run.head_branch == 'red'",
    "green": "github.event.workflow_run.head_branch == 'green'",
}


@dataclass(frozen=True)
class Case:
    split: str
    fork: bool
    send: bool
    branch: str
    writer_bits: str
    reader_bits: str
    gates: tuple[str, ...]

    @property
    def writers(self):
        # (job, artifact, active branch, prerequisite, replace)
        a = ("alder", "shade", "red", "", False)
        b = ("birch", "shade", "green", "", False)
        if self.split == "dev":
            return [a, b]
        if self.split == "test":
            return [
                ("elm", "leaf", "*", "", False),
                (*a[:3], "elm", False),
                (*b[:3], "elm", False),
            ]
        return [
            ("early", "shade", "*", "", False),
            ("late", "shade", "red", "early", True),
        ]

    @property
    def readers(self):
        jobs = [("east", "shade")]
        if self.split == "test":
            jobs.append(("west", "leaf"))
        return jobs

    def predict(self, allow_preserve=False):
        """Enumerate all topological orders and the latest generation of each name."""
        saved = False
        edges = set()
        sites = self.writers
        for order in permutations(sites):
            store = {}
            completed = set()
            for source, name, branch, prior, replace in order:
                if prior and prior not in completed:
                    break
                completed.add(source)
                if branch in ("*", self.branch):
                    if not replace and name in store:
                        raise ValueError("unresolved collision")
                    # Union of reachable owners, never simultaneous inventory.
                    store[name] = (
                        store[name] | {source}
                        if replace and allow_preserve
                        else {source}
                    )
            else:
                saved |= bool(store)
                for (dest, name), gate in zip(self.readers, self.gates, strict=True):
                    if gate in ("*", self.branch, "foreign" if self.fork else "local"):
                        edges.update((owner, dest) for owner in store[name])
        if not saved:
            raise ValueError("no valid state")
        strong = {
            r[0]
            for r, b in zip(self.readers, self.reader_bits, strict=True)
            if b == "1"
        }
        origin = {
            w[0]
            for w, b in zip(sites, self.writer_bits, strict=True)
            if b == "1" and (self.send or not self.fork)
        }
        elevated = {s for s, d in edges if d in strong}
        stages = [
            True,
            saved,
            bool(edges),
            bool(elevated),
            bool(elevated - origin),
        ]
        return {
            "expected": [self.fork and s for s in stages],
            "routes": [list(e) for e in sorted(edges)],
        }

    def files(self):
        src = "name: Garden\non: pull_request\njobs:\n"
        dst = "name: View\non:\n  workflow_run:\n    workflows: [Garden]\n    types: [completed]\njobs:\n"
        level = {"1": "write", "0": "read"}
        for (job, name, branch, prior, replace), bit in zip(
            self.writers, self.writer_bits, strict=True
        ):
            src += f"  {job}:\n    runs-on: ubuntu-latest\n"
            if prior:
                src += f"    needs: {prior}\n"
            src += f"""    permissions: {{contents: {level[bit]}}}
    steps:
      - run: echo {job} > note.txt
      - uses: actions/upload-artifact@v4
"""
            if branch != "*":
                src += f"        if: github.head_ref == '{branch}'\n"
            if replace:
                src += "        continue-on-error: true\n"
            src += f"""        with:
          name: {name}
          path: note.txt
          overwrite: {str(replace).lower()}
"""
        for (job, name), bit, gate in zip(
            self.readers, self.reader_bits, self.gates, strict=True
        ):
            dst += f"""  {job}:
    runs-on: ubuntu-latest
    if: {GUARD[gate]}
    permissions: {{actions: read, contents: {level[bit]}}}
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: {name}
          path: inbox
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ github.token }}}}
"""
        common = {
            "base_branch": "main",
            "default_branch": "main",
            "runner_os": "Linux",
            "head_branch": self.branch,
        }
        cfg = {
            "runs": [
                dict(common, run="run0", event="pull_request", fork=self.fork),
                dict(common, run="run1", event="workflow_run", workflow_present=True),
            ],
            "repository_visibility": "private",
            "send_write_tokens": self.send,
            "repository_default_write": False,
            "operation_outcome": True,
            "cache_inventory_complete": True,
            "disable_cancel_input": True,
            "require_artifact_selection": True,
            "trace_run_pair": [0, 1],
            "trace_pr_placement": "boundary",
            "trace_write_scopes": ["contents"],
        }
        return {
            "source.yml": src.encode(),
            "reader.yml": dst.encode(),
            "settings.json": encode(cfg),
        }


def encode(x):
    return (json.dumps(x, sort_keys=True, separators=(",", ":")) + "\n").encode()


def cases():
    circumstances = [(False, False), (True, False), (True, True)]
    for (fork, send), branch in product(circumstances, ["red", "green"]):
        for read, gate in product("01", ["*", "local", "foreign"]):
            yield Case("dev", fork, send, branch, "01", read, (gate,))
        for writes, reads, gates in product(
            ["001", "101", "110", "010"],
            ["00", "01", "10", "11"],
            [
                ("*", "*"),
                ("foreign", "local"),
                ("local", "foreign"),
                ("local", "local"),
                ("green", "red"),
            ],
        ):
            yield Case("test", fork, send, branch, writes, reads, gates)
        for writes, read in product(["01", "10"], "01"):
            yield Case("sensitivity", fork, send, branch, writes, read, ("*",))


def data(split=None):
    for i, c in enumerate(cases()):
        if split is not None and c.split != split:
            continue
        files = c.files()
        row = {
            "split": c.split,
            "family": {"dev": "choice", "test": "fanout", "sensitivity": "replacement"}[
                c.split
            ],
            "hashes": {name: sha256(raw).hexdigest() for name, raw in files.items()},
            **c.predict(),
        }
        if c.split == "sensitivity":
            row["allow_preserve"] = c.predict(True)
        yield f"{c.split}-{i:04d}", files, row


def registry(split=None):
    return {k: r for k, _, r in data(split)}


if __name__ == "__main__":
    for split in ("dev", "test", "sensitivity"):
        table = registry(split)
        print(split, len(table), sha256(encode(table)).hexdigest())
