"""Synthetic controls for the collector. No public endpoints are contacted."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from graph import collect
from roots import hashdata
from support import location
from sources import Store, split_target, ref_target
from workspaces import resolve_workspace

SHA = "a" * 40
OTHER = "b" * 40
R = ("sample/main", SHA)
T = ("sample/tools", OTHER)


class Fake(Store):
    def __init__(self, folder, records):
        super().__init__(folder)
        self.records = records

    def file(self, repo, rev, path):
        raw = self.records.get((repo, rev, path))
        if raw is None:
            return dict(status="http-404")
        h = hashdata(raw)
        (self.root / "blobs" / h).write_bytes(raw)
        return dict(sha=h, status="ok")


class TestDataset(unittest.TestCase):
    def test_tag_precedence_and_no_default(self):
        self.assertEqual(
            ref_target(
                "release",
                {
                    "refs/heads/release": OTHER,
                    "refs/tags/release": SHA,
                    "refs/tags/release^{}": "c" * 40,
                },
            ),
            ("tag", "c" * 40),
        )
        self.assertEqual(
            ref_target("moved", {"refs/heads/main": SHA}), ("no-ref", None)
        )
        self.assertEqual(ref_target(OTHER, {}), ("commit", OTHER))

    def test_same_commit_and_workspace_are_distinct(self):
        self.assertEqual(
            split_target("workflow", "./.github/workflows/b.yml", T, R)[:2], T
        )
        self.assertEqual(split_target("action", "./tools", T, R)[:2], R)
        self.assertEqual(split_target("action", "$/tools", T, R)[:2], T)
        self.assertEqual(
            split_target("action", "sample/tools/sub@release/1", T, R),
            ("sample/tools", "release/1", "sub", "external"),
        )

    def test_invalid_paths_and_dynamic_references(self):
        for expr in (
            "../x",
            "./../escape",
            "./.git/config",
            "./a//b",
            "https://example.org/x@main",
            "repo/setup@../bad",
            "${{ inputs.foo }}",
            "$/a@main",
        ):
            self.assertIsNone(split_target("action", expr, T, R), expr)

    def test_indirect_call_cycle_and_missing_source(self):
        with TemporaryDirectory() as td:
            d = Path(td)
            path = d / "base" / "dev-000"
            path.mkdir(parents=True)
            src = b"\xef\xbb\xbfjobs:\n  one:\n    uses: ./.github/workflows/sub.yml\n  again:\n    uses: ./.github/workflows/sub.yml\n"
            (path / "input.yml").write_bytes(src)
            root = dict(
                repo=R[0],
                commit=SHA,
                path=".github/workflows/main.yml",
                sha=hashdata(src),
            )
            aux = b"jobs:\n  loop:\n    uses: ./.github/workflows/main.yml\n  gap:\n    uses: ./.github/workflows/unknown.yml\n"
            st = Fake(
                d, {(*R, root["path"]): src, (*R, ".github/workflows/sub.yml"): aux}
            )
            data = collect(st, {"dev-000": root}, d, True, 1)
            self.assertEqual(len(data), 1)
            g = data["dev-000"]
            self.assertEqual(len(g["nodes"]), 2)
            self.assertEqual([r.get("dst") for r in g["edges"]], [1, 1, 0, None])
            self.assertEqual(g["edges"][-1]["status"], "http-404")
            (path / "input.yml").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                collect(st, {"dev-000": root}, d, True, 1)

    def test_auxiliary_and_checkout(self):
        root = dict(repo=R[0], commit=R[1])
        n = dict(kind="action", path="foo/action.yml", repo=T[0], commit=T[1])
        self.assertIsNone(location("../outside.py", "", n, root))
        self.assertEqual(
            location("$GITHUB_ACTION_PATH/run.py", "", n, root)[0], (*T, "foo/run.py")
        )
        doc = {
            "jobs": {
                "build": {
                    "steps": [
                        {
                            "uses": "actions/checkout@v4",
                            "with": {"path": "dep", "repository": T[0], "ref": "v1"},
                        }
                    ]
                }
            }
        }
        resolved = resolve_workspace(
            None, doc, "jobs.build.steps[1]", root, (*R, "dep/a", "workspace-candidate")
        )
        self.assertEqual(resolved, ("sample/tools", "v1", "a", "checkout-candidate"))

    def test_offline_has_no_fallback(self):
        with TemporaryDirectory() as d:
            store = Store(Path(d), True)
            with self.assertRaises(ValueError):
                store.freeze("sample/repo", "tag")
            with self.assertRaises(ValueError):
                store.file("sample/repo", SHA, "file.yml")


if __name__ == "__main__":
    unittest.main()
