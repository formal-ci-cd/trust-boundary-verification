import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from audit import keys, operation, scores, write, group
from run import definitions


class PositionTests(unittest.TestCase):
    def test_operation_requires_the_matching_medium(self):
        self.assertFalse(operation("upload-artifact", [dict(kind="Upload")], [True]))
        self.assertFalse(
            operation("cache/save", [dict(kind="Cache", save=True, restore=False)], [])
        )
        self.assertFalse(
            operation("cache", [dict(kind="Cache", save=True, restore=False)], [True])
        )
        self.assertTrue(
            operation(
                "cache/restore", [dict(kind="Cache", save=False, restore=True)], []
            )
        )

    def test_sites_and_callers(self):
        root = dict(repo="a/b", commit="0" * 40, kind="workflow", path="main.yml")
        node = dict(kind="action", sha="4" * 64)
        ref = dict(
            kind="action",
            mode="external",
            status="ok",
            ref="a/c@v1",
            src=0,
            dst=1,
            site="jobs.a.steps[0]",
        )
        inner = dict(
            kind="action", ref="actions/upload-artifact@v4", site="runs.steps[3]", src=1
        )
        case = dict(nodes=[root, node], edges=[ref, inner])
        addr = keys(case, inner)[0]
        self.assertEqual(
            addr, "input.yml:jobs.a.steps[0] -> a/c@v1#" + "4" * 64 + ".runs.steps[3]"
        )
        self.assertEqual(definitions(case), {"a/c@v1": "4" * 64})

        def count(source, job=0):
            step = dict(source=source, operations=[dict(kind="Upload")])
            obj = dict(job=job, step=0, cache=False)
            with TemporaryDirectory() as tmp:
                write(
                    Path(tmp) / "model.smv.map.json",
                    dict(ir=dict(jobs=[dict(steps=[step])]), objects=[obj]),
                )
                return scores(case, [inner], Path(tmp), True)

        self.assertEqual(count(addr), ["all"])
        self.assertEqual(count(addr, 1), ["missing"])
        self.assertEqual(count(addr.replace("[3]", "[1]")), ["missing"])
        self.assertEqual(count(addr.replace("4" * 64, "1" * 64)), ["missing"])
        case["edges"].append(dict(ref, site="jobs.a.steps[2]"))
        self.assertEqual(count(addr), ["partial"])

    def test_group_rejection_is_not_missing(self):
        for flags, out in [
            ([], "absent"),
            (["rejected"], "rejected"),
            (["missing"], "missing"),
            (["all", "partial"], "partial"),
            (["all", "missing"], "partial"),
            (["all"], "complete"),
        ]:
            self.assertEqual(group(flags), out)
