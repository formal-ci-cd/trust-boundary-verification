"""Check separate denominators for changed models, mapping-only changes and newly accepted sites."""

import json
from pathlib import Path

D = Path(__file__).resolve().parent


def main():
    for i in (403, 404):
        base = json.loads((D.parent / f"v{i}/totals.json").read_bytes())
        report = json.loads((D / f"{i}.json").read_bytes())
        s = report["totals"]
        n = s["same model changed map"]
        if not (
            report["previous"] == base["previous"]
            and report["current"] == base["current"]
            and report["version"] == i
            and n
            == s["map equal after root normalization"]
            == s["map properties unchanged"]
            == 38
            and s["additional composite"]
            == 1
            == s["additional ref-context"]
            == base["details"]["arm-composite"]["rejected-flat"]
            and s["additional composite-unobserved-id"] == int(i == 403)
            and s["unchanged plain"] + s.get("changed plain", 0) == 971
            and s["unchanged composite"] + s.get("changed composite", 0)
            == base["details"]["arm-composite"]["flat-flat"]
            and s["distinct roots with changed models"] == (0 if i == 403 else 13)
            and all(
                s.get(name, 0) == (0 if i == 403 else 14)
                for name in (
                    "branch expression",
                    "ref diagnostic",
                    "same IR",
                    "same property expressions",
                    "same variable names",
                    "same object descriptors",
                    "only branch domain or no variable changes",
                    "variable changes",
                )
            )
        ):
            raise ValueError(i)
    print("Both compiler changes reconciled.")


if __name__ == "__main__":
    main()
