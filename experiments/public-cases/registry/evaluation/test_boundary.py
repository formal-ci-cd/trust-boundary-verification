"""Negative controls for the offline sensitivity study."""
from pathlib import Path
import tempfile
import unittest

from boundary import decode, request, scenarios
from boundary_audit import verify_log, witness
from test_induction import solve
from xeon import save, sha


class BoundaryTests(unittest.TestCase):
    def test_bad_keys(self):
        for keys in ([], ["x", "x"], ["x & y"]):
            with self.assertRaises(ValueError):
                request(keys)

    def test_scenario_grid(self):
        for name, size in [("rsshub",4), ("spire",2), ("attest",2), ("cilium",1), ("rust-gcc",1)]:
            cases = dict(scenarios(name))
            self.assertEqual(len(cases), size)
            self.assertEqual(cases["base"], [])
        grid = dict(scenarios("rsshub"))
        self.assertEqual(grid["both"], grid["read"] + grid["extra"])

    def test_inconclusive_never_counts_as_unreachable(self):
        keys = ["becomes_on", "always_off"]
        self.assertEqual(decode(solve(request(keys,0), "TRUE"),keys,0),dict.fromkeys(keys))
        body = solve(request(keys), "TRUE")
        self.assertEqual(decode(body,keys),dict(zip(keys,[True,False])))
        for token in ("COMPLETE", "LEFT_becomes_on", "becomes_on = TRUE", "-> State: 1.1 <-"):
            self.assertIsNone(decode(body.replace(token,"missing"),keys))
        self.assertIsNone(decode(body+"\nTYPE ERROR",keys))

    def test_reject_changed_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            keys = ["always_off"]
            text = request(keys)
            inp, log = d / "a.in", d / "a.log"
            inp.write_text(text)
            log.write_text(solve(text,"TRUE"))
            save(d / "a.json",dict(sha=sha(log),request=sha(inp),status=0,answers={"always_off":False}))
            verify_log(d,"a",text,lambda raw: decode(raw,keys))
            log.write_text(log.read_text()+"\n")
            with self.assertRaises(ValueError):
                verify_log(d,"a",text,lambda raw: decode(raw,keys))

    def test_only_same_trace_can_establish_direct_origin(self):
        site = dict(job=1,step=1,symbol="observed_use_5",file="/workspace/x",privileged_symbol="used",
                    direct_artifact=dict(privileged_symbol="direct",tag="source_tag",members={"1":"item"}))
        manifest = dict(objects=[dict(id="object_0",step=2)],
                        members=[dict(presence="item",origin="origin",relative_path="x",object="object_0")],
                        ir=dict(jobs=[{},dict(steps=[dict(operations=[dict(kind="Download",path="/workspace")])])]))
        file = "file_j1_v" + b"/workspace/x".hex()
        body = "LEFT_direct \n"
        for n,(kind,fields) in enumerate([
                ("State", "direct=FALSE source_tag=0 item=FALSE pc_j0=s2"),
                ("Input", "actor=1"),
                ("State", "item=TRUE origin=TRUE object_0=TRUE untrusted_saved=TRUE pc_j1=s0"),
                ("Input", "actor=2 choice_j1_s0=1"),
                ("State", f"pc_j1=s1 privileged_untrusted_download=TRUE source_tag=1 {file}=TRUE {file}_untrusted=TRUE {file}_shared=TRUE"),
                ("Input", "candidate_read_j1_s1_5=TRUE may_read_j1=TRUE"),
                ("State", "direct=TRUE used=TRUE source_tag=0")]):
            body += f"  -> {kind}: 2.{(n+1)//2+1} <-\n"
            body += "".join("    " + s.replace("=", " = ") + "\n" for s in fields.split())
        body += "RIGHT_direct "
        self.assertEqual(witness(body,site,manifest),(2,3,4))
        for old,new in [("2.4","3.4"), ("actor = 2","actor = 1"), ("choice_j1_s0 = 1","choice_j1_s0 = 0"),
                        ("may_read_j1 = TRUE","may_read_j1 = FALSE"), ("origin = TRUE","origin = FALSE")]:
            with self.assertRaises(ValueError):
                witness(body.replace(old,new),site,manifest)


if __name__ == "__main__":
    unittest.main()
