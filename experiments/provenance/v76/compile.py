#!/usr/bin/env python3
"""Adapter for the unmodified v75 harness. Record the exact augmented arguments."""

import json
import os
import sys

cmd = sys.argv[1:]
if cmd[:2] != ["compile", "input.yml"]:
    raise ValueError("synthetic corpus only")
out = cmd[cmd.index("--output") + 1]
if out not in ("coverage.smv", "target.smv"):
    raise ValueError(out)
mode = os.environ["TBV_MODE"]
if mode not in ("open", "finite"):
    raise ValueError(mode)
if out == "coverage.smv":
    cmd += ["--observe-member", "object_0:item.txt"]
# The target build must work with --trace-lineage and --l2-site alone.
if mode == "finite" and "--path-model" in cmd:
    cmd += ["--path-value", "blue", "--path-value", "red"]
with open(out + ".args.json", "x") as f:
    json.dump(cmd, f)
binary = os.environ["TBV_BINARY"]
os.execv(binary, [binary, *cmd])
